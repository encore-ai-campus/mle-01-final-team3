"""운영과 같은 조건의 평가 스크립트(src/model/runpod/eval_judge_vllm.py)가 운영 판정과 같은지.

운영 호출(fixed_review.judge_with_http)과 응답 검사(_report)를 httpx.MockTransport로 실제로 돌려,
같은 모델 응답에 대해 평가 스크립트가 같은 요청을 보내고 같은 결과(받아들임/거절)를 내는지 비교한다.
"""

import ast
import json
import sys
from pathlib import Path

import httpx
import jsonschema
import pytest

from src.model.runpod import eval_judge_vllm as V
from src.supervisor.fixed_review import (
    FixedSearchResult, InvalidModelOutput, Prediction, _report, judge_with_http, model_messages, response_schema,
)
from src.supervisor.review_jobs import ReviewJob

LAW = "law:426e03491e10c123:B001:R005"
LAW_NO_CITATION = "law:426e03491e10c123:B001:R099"
CASE = "case:5b2f0c1d9e8a7f60:C001"
JOB = ReviewJob.model_validate({
    "schemaVersion": "1.0", "runId": "run_eval", "reviewId": "revw_eval", "stage": "AI_SCREENING",
    "title": "보리차", "productCategory": "GENERAL_FOOD", "channel": "DETAIL_PAGE", "text": "기관지 염증을 싹 없애 줍니다",
})


def evidence(result_id, evidence_type="LEGAL_PROVISION", citation="별표 1 제1호 다목", codes=("1-다",)):
    return {"resultId": result_id, "evidenceType": evidence_type, "documentId": result_id.split(":")[1],
            "chunkId": result_id.split(":", 1)[1], "documentTitle": "식품 등의 표시ㆍ광고에 관한 법률 시행령",
            "citation": citation, "quote": "원문", "source": {"url": None}, "allowedCodes": list(codes)}


SEARCH = FixedSearchResult.model_validate({
    "schemaVersion": "1.0", "request": {"title": JOB.title, "productCategory": JOB.product_category, "text": JOB.text},
    "asOfDate": "2026-12-03", "productFacts": [], "status": "FOUND",
    "targetStatuses": {"LEGAL_PROVISION": "FOUND", "REFERENCE_CASE": "FOUND"},
    "results": [evidence(LAW), evidence(LAW_NO_CITATION, citation=None),
                evidence(CASE, evidence_type="REFERENCE_CASE", citation=None, codes=())],
})
MESSAGES = model_messages(JOB.text, JOB.product_category, SEARCH)
SUPPLIED = json.loads(MESSAGES[-1]["content"])


def answer(**overrides):
    base = {"sentenceId": "s1", "decision": "UNSUITABLE", "violationCode": "1-다",
            "rationale": "증상 치료 효과를 주장했다", "evidenceIds": [LAW], "caseIds": [CASE]}
    return json.dumps({**base, **overrides}, ensure_ascii=False)


def suitable(**overrides):
    return answer(**{"decision": "SUITABLE", "violationCode": None, "evidenceIds": [], "caseIds": [], **overrides})


def completion(content, finish_reason="stop"):
    return {"choices": [{"finish_reason": finish_reason, "message": {"content": content}}]}


def production(content, finish_reason="stop"):
    """운영 코드로 판정했을 때 (받아들였는지, 보낸 요청 본문)."""
    sent = {}

    def handler(request):
        sent.update(json.loads(request.content))
        return httpx.Response(200, json=completion(content, finish_reason))

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        try:
            _report(JOB, judge_with_http(client, "http://vllm/v1", "qwen25-base", JOB, SEARCH), SEARCH.results)
        except InvalidModelOutput:
            return False, sent
    return True, sent


CASES = {
    "부적합 정상": (answer(), "stop", True),
    "적합 정상": (suitable(), "stop", True),
    "적합이면서 법령 인용": (suitable(evidenceIds=[LAW]), "stop", True),
    "같은 근거 두 번": (answer(evidenceIds=[LAW, LAW]), "stop", True),
    "판정 이유 앞뒤 공백": (answer(rationale="  이유 "), "stop", True),
    "필드 빠짐(Baseline 실패 형태)": (json.dumps({"violationCode": "1-다", "evidenceIds": [LAW], "caseIds": []}), "stop", False),
    "추가 필드": (json.dumps({**json.loads(answer()), "confidence": 0.9}), "stop", False),
    "snake_case 키": (json.dumps({"sentence_id": "s1", "decision": "SUITABLE", "violation_code": None,
                                 "rationale": "이유", "evidence_ids": [], "case_ids": []}), "stop", False),
    "문장 ID 다름": (answer(sentenceId="s2"), "stop", False),
    "판정 소문자": (answer(decision="unsuitable"), "stop", False),
    "판정 이유 공백만": (answer(rationale="   "), "stop", False),
    "코드 빈 문자열": (suitable(violationCode=""), "stop", False),
    "코드 숫자": (answer(violationCode=3), "stop", False),
    "근거 ID가 문자열": (answer(evidenceIds=LAW), "stop", False),
    "근거 ID 공백": (answer(evidenceIds=[" "]), "stop", False),
    "사례를 법령 칸에": (answer(evidenceIds=[LAW, CASE]), "stop", False),
    "법령을 사례 칸에": (answer(caseIds=[LAW]), "stop", False),
    "없는 근거 ID": (answer(evidenceIds=["law:none"]), "stop", False),
    "조문 위치 없는 법령 인용": (answer(evidenceIds=[LAW_NO_CITATION]), "stop", False),
    "허용 코드 밖": (answer(violationCode="3"), "stop", False),
    "부적합인데 법령 없음": (answer(evidenceIds=[]), "stop", False),
    "부적합인데 코드 null": (answer(violationCode=None), "stop", False),
    "적합인데 코드 있음": (suitable(violationCode="1-다"), "stop", False),
    "JSON 아님": ("판정: 부적합", "stop", False),
    "JSON 배열": ("[]", "stop", False),
    "내용 없음": (None, "stop", False),
    "길이 초과로 끊김": (answer(), "length", False),
    "한 글자 출력(RunPod 실측)": (answer(violationCode="3", rationale="광", evidenceIds=["4"], caseIds=["f"]), "stop", False),
}


@pytest.mark.parametrize("name", CASES)
def test_acceptance_matches_production(name):
    content, finish_reason, expected = CASES[name]
    accepted, _ = production(content, finish_reason)
    prediction, reason = V.accept(completion(content, finish_reason), SUPPLIED)
    assert accepted is expected
    assert (prediction is not None) is expected
    assert (reason is None) is expected


def test_request_body_matches_production_call():
    _, sent = production(answer())
    assert sent == V.chat_request("qwen25-base", MESSAGES, V.narrow_schema(response_schema(), SUPPLIED["evidence"]))
    assert sent["response_format"]["json_schema"]["schema"] == response_schema(SUPPLIED["evidence"])


def valid(schema, content) -> bool:
    try:
        return jsonschema.Draft202012Validator(schema).is_valid(json.loads(content))
    except (TypeError, ValueError):
        return False  # JSON이 아니면 디코딩 단계에서 나올 수 없다


def test_request_schema_ties_decision_code_and_evidence_together():
    schema = response_schema(SUPPLIED["evidence"])
    suitable, unsuitable = schema["anyOf"]  # 허용 코드가 1-다 하나라 부적합 갈래도 하나다
    assert suitable["properties"]["decision"]["const"] == "SUITABLE"
    assert suitable["properties"]["violationCode"] == {"type": "null"}
    assert suitable["properties"]["evidenceIds"]["items"]["enum"] == [LAW]  # 조문 위치 없는 법령·사례는 후보가 아니다
    props = unsuitable["properties"]
    assert props["decision"]["const"] == "UNSUITABLE" and props["violationCode"]["const"] == "1-다"
    assert props["evidenceIds"]["prefixItems"] == [{"type": "string", "enum": [LAW]}]
    assert props["evidenceIds"]["minItems"] == 1 and props["evidenceIds"]["maxItems"] == 2
    assert props["caseIds"]["items"]["enum"] == [CASE] and props["caseIds"]["maxItems"] == 2
    # 필드 순서가 그대로라 모델은 코드를 먼저 정하고 그 코드를 허용하는 근거를 고른다
    assert list(props) == list(response_schema()["properties"])


@pytest.mark.parametrize("name", CASES)
def test_request_schema_never_blocks_an_answer_production_accepts(name):
    """좁힌 스키마는 운영이 받아들이는 응답을 막지 않고, 운영이 거절할 조합은 막는다."""
    content, finish_reason, expected = CASES[name]
    ok = valid(response_schema(SUPPLIED["evidence"]), content)
    if expected and finish_reason == "stop":
        assert ok
    if name in {"사례를 법령 칸에", "법령을 사례 칸에", "없는 근거 ID", "조문 위치 없는 법령 인용", "허용 코드 밖",
                "한 글자 출력(RunPod 실측)", "부적합인데 법령 없음", "부적합인데 코드 null", "적합인데 코드 있음"}:
        assert not ok


RICH = FixedSearchResult.model_validate({
    **SEARCH.model_dump(by_alias=True, mode="json"),
    "results": [evidence(LAW), evidence("law:426e03491e10c123:B001:R004", citation="별표 1 제1호 나목", codes=("1-나",)),
                evidence("law:7d237411cc7cb62e:A008:P001:I001", citation="제8조 제1항 제1호", codes=("1-가", "1-나", "1-다")),
                evidence("law:aaaa:M002", citation="제2조", codes=()), evidence(LAW_NO_CITATION, citation=None),
                evidence(CASE, evidence_type="REFERENCE_CASE", citation=None, codes=())],
})


def test_every_answer_the_request_schema_allows_passes_the_production_check():
    """스키마를 통과한 응답은 운영 _report도 받아들인다. 거꾸로 운영이 받아들이는데 스키마가 막는 경우는
    3개 이상 인용과 코드를 허용하는 법령을 두 번째에 둔 인용, 이 두 가지뿐이다."""
    import itertools

    supplied = json.loads(model_messages(JOB.text, JOB.product_category, RICH)[-1]["content"])
    schema = response_schema(supplied["evidence"])
    ids = [item.result_id for item in RICH.results]
    lists = [list(c) for n in range(4) for c in itertools.product(ids, repeat=n)]
    allowed = blocked = 0
    for decision, code, evidence_ids, case_ids in itertools.product(
            ("SUITABLE", "UNSUITABLE"), (None, "1-가", "1-나", "1-다", "3"), lists, ([], [CASE])):
        content = answer(decision=decision, violationCode=code, evidenceIds=evidence_ids, caseIds=case_ids)
        try:
            _report(JOB, Prediction.model_validate_json(content), RICH.results)
            accepted = True
        except InvalidModelOutput:
            accepted = False
        if valid(schema, content):
            allowed += 1
            assert accepted, content
        elif accepted:
            blocked += 1
            laws = list(dict.fromkeys(evidence_ids))
            assert len(evidence_ids) > 2 or (decision == "UNSUITABLE" and code not in {
                c for item in RICH.results if item.result_id == evidence_ids[0] for c in item.allowed_codes}), (content, laws)
    assert allowed and blocked


EVIDENCE_SETS = {
    "법령·사례": SUPPLIED["evidence"],
    "사례 없음": [{"id": LAW, "kind": "LAW", "reference": "별표 1", "allowedCodes": ["1-다", "1-라"]}],
    "허용 코드 없는 법령만": [{"id": LAW, "kind": "LAW", "reference": "제8조", "allowedCodes": []}],
    "조문 위치 있는 법령 없음": [{"id": LAW, "kind": "LAW", "reference": None, "allowedCodes": ["1-다"]},
                         {"id": CASE, "kind": "CASE", "reference": None, "allowedCodes": []}],
    "코드 겹침·상품 사실": [{"id": LAW, "kind": "LAW", "reference": "별표 1", "allowedCodes": ["1-다"]},
                     {"id": "law:x:I001", "kind": "LAW", "reference": "제8조", "allowedCodes": ["1-가", "1-다"]},
                     {"id": "fact:1", "kind": "FACT", "reference": None, "allowedCodes": []}],
}
# vLLM 0.11.0(v1/structured_output/backend_xgrammar.has_xgrammar_unsupported_json_features)이 xgrammar 대신
# 다른 엔진으로 넘기는 키워드. 운영 스키마는 이 키워드를 쓰지 않아 Pod와 운영 모두 xgrammar로 디코딩한다
XGRAMMAR_UNSUPPORTED = {"multipleOf", "uniqueItems", "contains", "minContains", "maxContains", "format",
                        "minProperties", "maxProperties", "propertyNames", "patternProperties"}


def keys(node):
    if isinstance(node, dict):
        return set(node) | {k for value in node.values() for k in keys(value)}
    if isinstance(node, list):
        return {k for value in node for k in keys(value)}
    return set()


@pytest.mark.parametrize("name", EVIDENCE_SETS)
def test_request_schema_matches_production_for_every_evidence_shape(name):
    evidence = EVIDENCE_SETS[name]
    schema = response_schema(evidence)
    assert V.narrow_schema(response_schema(), evidence) == schema
    jsonschema.Draft202012Validator.check_schema(schema)
    assert not keys(schema) & XGRAMMAR_UNSUPPORTED
    if name in ("허용 코드 없는 법령만", "조문 위치 있는 법령 없음"):
        # 허용 코드가 없으면 판정을 적합으로 몰지 않는다: 코드 null만 허용하고 부적합은 _report가 거절한다
        props = schema["properties"]
        assert props["decision"] == response_schema()["properties"]["decision"]
        assert props["violationCode"] == {"type": "null"}
        if name == "허용 코드 없는 법령만":
            assert props["caseIds"] == {"type": "array", "maxItems": 0}
        if name == "조문 위치 있는 법령 없음":
            assert props["evidenceIds"] == {"type": "array", "maxItems": 0}
            assert props["caseIds"]["items"]["enum"] == [CASE]
    if name == "코드 겹침·상품 사실":
        branches = {b["properties"]["violationCode"].get("const"): b["properties"]["evidenceIds"] for b in schema["anyOf"]}
        assert list(branches) == [None, "1-다", "1-가"]
        assert branches["1-다"]["prefixItems"][0]["enum"] == [LAW, "law:x:I001"]
        assert branches["1-가"]["prefixItems"][0]["enum"] == ["law:x:I001"]
        assert branches["1-가"]["items"]["enum"] == [LAW, "law:x:I001"]


def test_decoding_schema_replaces_full_match_patterns_with_min_length():
    # vLLM 구조화 출력은 pattern을 문자열 전체와 맞춘다. Prediction의 \S를 그대로 보내면 모든 문자열이
    # 공백 아닌 글자 하나로 묶인다(RunPod vLLM 0.11.0 실측). 공백만인 문자열은 응답을 받은 뒤 Prediction이 거른다.
    schema, model = response_schema(), Prediction.model_json_schema()
    assert '"pattern"' not in json.dumps(schema)
    props = schema["properties"]
    assert props["rationale"]["minLength"] == 1
    assert props["evidenceIds"]["items"]["minLength"] == 1 and props["caseIds"]["items"]["minLength"] == 1
    assert {"type": "string", "minLength": 1} in props["violationCode"]["anyOf"]
    assert props["sentenceId"] == model["properties"]["sentenceId"] and props["decision"] == model["properties"]["decision"]
    assert schema["required"] == model["required"] and schema["additionalProperties"] is False


def test_rejection_reasons_say_which_check_failed():
    reasons = {name: V.accept(completion(c, f), SUPPLIED)[1] for name, (c, f, _) in CASES.items()}
    assert reasons["길이 초과로 끊김"] == "finish_reason"
    assert reasons["JSON 아님"] == "parse"
    assert reasons["필드 빠짐(Baseline 실패 형태)"] == "schema"
    assert reasons["사례를 법령 칸에"] == "evidence"
    assert reasons["허용 코드 밖"] == "code"


def row(gold_decision="UNSUITABLE", code="1-다", evidence_ids=(LAW,)):
    gold = {"sentenceId": "s1", "decision": gold_decision, "violationCode": code, "rationale": "정답",
            "evidenceIds": list(evidence_ids), "caseIds": []}
    return {"prompt": MESSAGES, "completion": [{"role": "assistant", "content": json.dumps(gold, ensure_ascii=False)}]}


def test_metrics_count_rejections_like_eval_judge():
    rows = [row(), row(), row("SUITABLE", None, ())]
    responses = iter([completion(answer()),
                      completion(json.dumps({"violationCode": "1-다", "evidenceIds": [LAW], "caseIds": []})),
                      {"error": "HTTP 400: prompt too long"}])
    bodies = []

    def send(body):
        bodies.append(body)
        return next(responses)

    predictions, metrics = V.evaluate(rows, send, "qwen25-base", response_schema(), ["1-다"])
    assert [p["rejected"] for p in predictions] == [None, "schema", "http_error"]
    assert predictions[2]["raw"] == "HTTP 400: prompt too long"
    # 표본마다 프롬프트의 후보로 좁힌 스키마를 보낸다 (운영 judge_with_http와 같다)
    assert all(b["response_format"]["json_schema"]["schema"] == response_schema(SUPPLIED["evidence"]) for b in bodies)
    assert metrics["rejections"] == {"schema": 1, "http_error": 1}
    assert metrics["invalid_outputs"] == 2 and metrics["invalid_output_rate"] == 0.6667
    assert metrics["unsuitable_recall"] == 0.5 and metrics["violation_code_accuracy"] == 0.5
    assert metrics["suitable_false_positive_rate"] == 0.0
    assert metrics["gold_evidence_retrieval_rate"] == 1.0 and metrics["gold_evidence_citation_rate"] == 0.5
    assert metrics["high_risk_samples"] == 2 and metrics["high_risk_missed"] == 1


def test_cli_writes_results_and_refuses_a_model_the_server_does_not_serve(tmp_path, monkeypatch):
    dataset = tmp_path / "eval-oracle.jsonl"
    dataset.write_text(json.dumps(row(), ensure_ascii=False) + "\n", encoding="utf-8")
    schema = tmp_path / "prediction_schema.json"
    schema.write_text(json.dumps(response_schema()), encoding="utf-8")
    pages = {"http://vllm/v1/models": {"data": [{"id": "qwen25-base"}]}, "http://vllm/version": {"version": "0.11.0"}}
    monkeypatch.setattr(V, "get_json", lambda url, timeout=10.0, api_key="": pages[url])
    monkeypatch.setattr(V, "http_sender", lambda base_url, api_key="": lambda body: completion(answer()))

    def run(model, out):
        monkeypatch.setattr(sys, "argv", ["eval_judge_vllm.py", "--dataset", str(dataset), "--out", str(out),
                                          "--model", model, "--base-url", "http://vllm/v1/", "--schema", str(schema)])
        V.main()

    with pytest.raises(SystemExit):
        run("adguard-judge-v1", tmp_path / "missing")
    assert not (tmp_path / "missing").exists()
    run("qwen25-base", tmp_path / "out")
    saved = json.loads((tmp_path / "out" / "metrics.json").read_text(encoding="utf-8"))
    assert saved["vllm_version"] == "0.11.0" and saved["served_models"] == ["qwen25-base"]
    assert saved["metrics"]["invalid_outputs"] == 0 and saved["metrics"]["unsuitable_recall"] == 1.0


def test_script_runs_on_the_standard_library_only():
    # vLLM 가상환경이나 학습 가상환경 없이 Pod의 시스템 python3로 실행한다
    tree = ast.parse(Path(V.__file__).read_text(encoding="utf-8"))
    modules = {alias.name.split(".")[0] for node in ast.walk(tree) if isinstance(node, ast.Import) for alias in node.names}
    modules |= {node.module.split(".")[0] for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)}
    assert modules <= sys.stdlib_module_names


def test_production_variant_sends_exactly_what_production_sends():
    messages, schema = V.request_parts(MESSAGES, response_schema(), SUPPLIED["evidence"], "production")
    assert messages == MESSAGES and schema == response_schema(SUPPLIED["evidence"])


def test_evidence_first_variant_picks_evidence_before_the_verdict():
    """실험 변형: 이유 → 근거 → 판정 → 코드 순서, 첫 근거를 고르면 코드는 그 법령의 허용 코드에서만 고른다."""
    supplied = json.loads(model_messages(JOB.text, JOB.product_category, RICH)[-1]["content"])
    messages, schema = V.request_parts(MESSAGES, response_schema(), supplied["evidence"], "evidence-first")
    assert messages == MESSAGES  # 프롬프트는 그대로
    suitable, *unsuitable = schema["anyOf"]
    assert list(suitable["properties"]) == list(V.EVIDENCE_FIRST_ORDER)
    assert suitable["properties"]["decision"]["const"] == "SUITABLE" and suitable["properties"]["violationCode"] == {"type": "null"}
    by_law = {b["properties"]["evidenceIds"]["prefixItems"][0]["enum"][0]: b["properties"]["violationCode"]["enum"]
              for b in unsuitable}
    assert by_law == {LAW: ["1-다"], "law:426e03491e10c123:B001:R004": ["1-나"],
                      "law:7d237411cc7cb62e:A008:P001:I001": ["1-가", "1-나", "1-다"]}  # 허용 코드 없는 M002는 첫 근거가 못 된다
    assert not keys(schema) & XGRAMMAR_UNSUPPORTED
    jsonschema.Draft202012Validator.check_schema(schema)


def test_every_answer_the_evidence_first_schema_allows_passes_the_production_check():
    import itertools

    supplied = json.loads(model_messages(JOB.text, JOB.product_category, RICH)[-1]["content"])
    schema = V.evidence_first_schema(response_schema(), supplied["evidence"])
    ids = [item.result_id for item in RICH.results]
    allowed = 0
    for decision, code, evidence_ids, case_ids in itertools.product(
            ("SUITABLE", "UNSUITABLE"), (None, "1-가", "1-나", "1-다", "3"),
            [list(c) for n in range(3) for c in itertools.product(ids, repeat=n)], ([], [CASE])):
        content = answer(decision=decision, violationCode=code, evidenceIds=evidence_ids, caseIds=case_ids)
        if valid(schema, content):
            allowed += 1
            assert V.accept(completion(content), supplied)[1] is None, content
    assert allowed


def test_hint_variant_only_appends_to_the_system_prompt():
    messages, schema = V.request_parts(MESSAGES, response_schema(), SUPPLIED["evidence"], "evidence-first-hint")
    assert messages[0]["content"] == MESSAGES[0]["content"] + V.HINT and messages[1:] == MESSAGES[1:]
    assert schema == V.evidence_first_schema(response_schema(), SUPPLIED["evidence"])
    assert MESSAGES[0]["content"] != messages[0]["content"]  # 원본 messages는 바꾸지 않는다


def test_variant_is_recorded_and_production_is_the_default(tmp_path, monkeypatch):
    dataset = tmp_path / "eval-retrieved.jsonl"
    dataset.write_text(json.dumps(row(), ensure_ascii=False) + "\n", encoding="utf-8")
    schema = tmp_path / "prediction_schema.json"
    schema.write_text(json.dumps(response_schema()), encoding="utf-8")
    pages = {"http://vllm/v1/models": {"data": [{"id": "qwen25-base"}]}, "http://vllm/version": {"version": "0.11.0"}}
    bodies = []
    monkeypatch.setattr(V, "get_json", lambda url, timeout=10.0, api_key="": pages[url])
    monkeypatch.setattr(V, "http_sender", lambda base_url, api_key="": lambda body: bodies.append(body) or completion(answer()))
    for variant, out in ((None, "default"), ("evidence-first", "first")):
        argv = ["eval_judge_vllm.py", "--dataset", str(dataset), "--out", str(tmp_path / out), "--model", "qwen25-base",
                "--base-url", "http://vllm/v1", "--schema", str(schema)] + (["--variant", variant] if variant else [])
        monkeypatch.setattr(sys, "argv", argv)
        V.main()
    saved = [json.loads((tmp_path / out / "metrics.json").read_text(encoding="utf-8")) for out in ("default", "first")]
    assert [s["variant"] for s in saved] == ["production", "evidence-first"]
    assert bodies[0]["response_format"]["json_schema"]["schema"] == response_schema(SUPPLIED["evidence"])
    assert list(bodies[1]["response_format"]["json_schema"]["schema"]["anyOf"][0]["properties"]) == list(V.EVIDENCE_FIRST_ORDER)


RICH_MESSAGES = model_messages(JOB.text, JOB.product_category, RICH)
R004 = "law:426e03491e10c123:B001:R004"
I001 = "law:7d237411cc7cb62e:A008:P001:I001"


def test_trim_laws_keeps_the_first_laws_and_every_other_evidence():
    trimmed = V.trim_laws(RICH_MESSAGES, 2)
    assert [e["id"] for e in json.loads(trimmed[-1]["content"])["evidence"]] == [LAW, R004, CASE]
    assert trimmed[0] == RICH_MESSAGES[0]
    assert V.trim_laws(RICH_MESSAGES, 0) is RICH_MESSAGES
    # 자르지 않으면 운영 model_messages와 글자까지 같다
    assert V.trim_laws(RICH_MESSAGES, 99)[-1]["content"] == RICH_MESSAGES[-1]["content"]


def test_trimmed_candidates_are_all_the_model_sees_and_all_production_would_accept():
    row = {"prompt": RICH_MESSAGES,
           "completion": [{"role": "assistant", "content": answer(violationCode="1-가", evidenceIds=[I001], caseIds=[])}]}
    bodies = []

    def send(body):
        bodies.append(body)
        return completion(answer(violationCode="1-가", evidenceIds=[I001], caseIds=[]))

    predictions, metrics = V.evaluate([row], send, "qwen25-base", response_schema(), [], max_laws=2)
    supplied = json.loads(bodies[0]["messages"][-1]["content"])
    assert [e["id"] for e in supplied["evidence"] if e["kind"] == "LAW"] == [LAW, R004]
    assert bodies[0]["response_format"]["json_schema"]["schema"] == response_schema(supplied["evidence"])
    assert predictions[0]["rejected"] == "evidence"  # 잘린 I001은 후보가 아니다
    assert metrics["gold_evidence_retrieval_rate"] == 0.0


def test_max_laws_is_recorded(tmp_path, monkeypatch):
    dataset = tmp_path / "eval-retrieved.jsonl"
    dataset.write_text(json.dumps(row(), ensure_ascii=False) + "\n", encoding="utf-8")
    schema = tmp_path / "prediction_schema.json"
    schema.write_text(json.dumps(response_schema()), encoding="utf-8")
    pages = {"http://vllm/v1/models": {"data": [{"id": "qwen25-base"}]}, "http://vllm/version": {"version": "0.11.0"}}
    monkeypatch.setattr(V, "get_json", lambda url, timeout=10.0, api_key="": pages[url])
    monkeypatch.setattr(V, "http_sender", lambda base_url, api_key="": lambda body: completion(answer()))
    monkeypatch.setattr(sys, "argv", ["eval_judge_vllm.py", "--dataset", str(dataset), "--out", str(tmp_path / "out"),
                                      "--model", "qwen25-base", "--base-url", "http://vllm/v1", "--schema", str(schema),
                                      "--max-laws", "3"])
    V.main()
    saved = json.loads((tmp_path / "out" / "metrics.json").read_text(encoding="utf-8"))
    assert saved["max_laws"] == 3 and saved["variant"] == "production" and "운영과 다른 요청" in saved["decoding"]


def test_chat_template_kwargs_are_added_only_when_given():
    schema = response_schema(SUPPLIED["evidence"])
    plain = V.chat_request("qwen25-base", MESSAGES, schema)
    assert "chat_template_kwargs" not in plain  # 없으면 운영 요청과 같다
    qwen3 = V.chat_request("qwen3-8b-base", MESSAGES, schema, {"enable_thinking": False})
    assert qwen3 == {**plain, "model": "qwen3-8b-base", "chat_template_kwargs": {"enable_thinking": False}}


def test_cli_passes_and_records_chat_template_kwargs(tmp_path, monkeypatch):
    dataset = tmp_path / "eval-oracle.jsonl"
    dataset.write_text(json.dumps(row(), ensure_ascii=False) + "\n", encoding="utf-8")
    schema = tmp_path / "prediction_schema.json"
    schema.write_text(json.dumps(response_schema()), encoding="utf-8")
    pages = {"http://vllm/v1/models": {"data": [{"id": "qwen3-8b-base"}]}, "http://vllm/version": {"version": "0.11.0"}}
    bodies = []
    monkeypatch.setattr(V, "get_json", lambda url, timeout=10.0, api_key="": pages[url])
    monkeypatch.setattr(V, "http_sender", lambda base_url, api_key="": lambda body: bodies.append(body) or completion(answer()))

    def run(out, *extra):
        monkeypatch.setattr(sys, "argv", ["eval_judge_vllm.py", "--dataset", str(dataset), "--out", str(tmp_path / out),
                                          "--model", "qwen3-8b-base", "--base-url", "http://vllm/v1", "--schema", str(schema),
                                          *extra])
        V.main()

    run("ok", "--chat-template-kwargs", '{"enable_thinking": false}')
    saved = json.loads((tmp_path / "ok" / "metrics.json").read_text(encoding="utf-8"))
    assert bodies[0]["chat_template_kwargs"] == {"enable_thinking": False}
    assert saved["chat_template_kwargs"] == {"enable_thinking": False} and "enable_thinking" in saved["decoding"]
    with pytest.raises(SystemExit):
        run("bad", "--chat-template-kwargs", "[1]")
    assert not (tmp_path / "bad").exists()


def test_run_sh_keeps_qwen25_names_and_registers_qwen3_without_thinking():
    script = (Path(V.__file__).parent / "run.sh").read_text(encoding="utf-8")
    assert 'BASE_MODEL="${ADGUARD_BASE_MODEL:-Qwen/Qwen2.5-7B-Instruct}"' in script
    assert "Qwen/Qwen2.5-7B-Instruct) BASE_KEY=qwen25-7b; BASE_TAG=qwen25;" in script  # 기존 qwen25-base·qwen25-* 이름 유지
    assert """Qwen/Qwen3-8B) BASE_KEY=qwen3-8b; BASE_TAG=qwen3-8b; CHAT_KWARGS='{"enable_thinking": false}'""" in script
    assert '--served-model-name "$SERVED_BASE"' in script and "qwen25-7b.revision" not in script


class FakeResponse:
    def __init__(self, payload):
        self.payload = payload

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def read(self):
        return json.dumps(self.payload).encode("utf-8")


def test_requests_carry_the_api_key_only_when_one_is_set(monkeypatch):
    seen = []

    def urlopen(request, timeout):
        seen.append(request.get_header("Authorization"))
        return FakeResponse({"data": []})

    monkeypatch.setattr(V.urllib.request, "urlopen", urlopen)
    V.get_json("http://vllm/v1/models", api_key="secret")
    V.get_json("http://vllm/v1/models")
    V.http_sender("http://vllm/v1", api_key="secret")({"model": "qwen25-base"})
    V.http_sender("http://vllm/v1")({"model": "qwen25-base"})
    assert seen == ["Bearer secret", None, "Bearer secret", None]  # 운영 judge_with_http와 같은 Bearer 형식


def test_cli_uses_vllm_api_key_explains_a_rejection_and_never_records_the_key(tmp_path, monkeypatch, capsys):
    dataset = tmp_path / "eval-oracle.jsonl"
    dataset.write_text(json.dumps(row(), ensure_ascii=False) + "\n", encoding="utf-8")
    schema = tmp_path / "prediction_schema.json"
    schema.write_text(json.dumps(response_schema()), encoding="utf-8")
    pages = {"http://vllm/v1/models": {"data": [{"id": "qwen25-base"}]}, "http://vllm/version": {"version": "0.11.0"}}
    keys = []

    def get_json(url, timeout=10.0, api_key=""):
        if url.endswith("/v1/models") and api_key != "right-key":
            raise V.urllib.error.HTTPError(url, 401, "Unauthorized", {}, None)
        return pages[url]

    monkeypatch.setattr(V, "get_json", get_json)
    monkeypatch.setattr(V, "http_sender", lambda base_url, api_key="": keys.append(api_key) or (lambda body: completion(answer())))

    def run(out):
        monkeypatch.setattr(sys, "argv", ["eval_judge_vllm.py", "--dataset", str(dataset), "--out", str(tmp_path / out),
                                          "--model", "qwen25-base", "--base-url", "http://vllm/v1", "--schema", str(schema)])
        V.main()

    monkeypatch.setenv("VLLM_API_KEY", "wrong-key")
    with pytest.raises(SystemExit):
        run("rejected")
    assert "HTTP 401" in capsys.readouterr().err and not (tmp_path / "rejected").exists()
    monkeypatch.setenv("VLLM_API_KEY", "right-key")
    run("ok")
    saved = (tmp_path / "ok" / "metrics.json").read_text(encoding="utf-8")
    assert keys == ["right-key"] and json.loads(saved)["auth"] == "Bearer (VLLM_API_KEY)"
    assert "right-key" not in saved  # 키 값은 결과 파일에 남기지 않는다


def test_run_sh_keeps_vllm_local_unless_a_key_is_set():
    script = (Path(V.__file__).parent / "run.sh").read_text(encoding="utf-8")
    assert 'VLLM_HOST="${VLLM_HOST:-127.0.0.1}"' in script and '--host "$VLLM_HOST"' in script
    assert 'if [ "$VLLM_HOST" != 127.0.0.1 ] && [ -z "${VLLM_API_KEY:-}" ]; then' in script  # 키 없이 외부로 열지 않는다
    assert "--api-key" not in script  # 키는 명령줄(ps에 보임)이 아니라 환경 변수로 넘긴다
