"""골든셋 → 판정 모델 JSONL 변환: 운영 입력과 같은 prompt, 정답 형식, 라벨 검사."""

import json
from pathlib import Path

import pytest

from src.model import build_finetune_data as B
from src.supervisor.fixed_review import model_messages

ACT = "식품 등의 표시ㆍ광고에 관한 법률"
LAW_CHUNK = "7d237411cc7cb62e:A008:P001:I003"
LAW_TEXT = "3. 건강기능식품이 아닌 것을 건강기능식품으로 인식할 우려가 있는 표시 또는 광고"
HFF_CHUNK = "aaaaaaaaaaaaaaaa:A001"


@pytest.fixture
def files(tmp_path: Path):
    chunks = [
        {"chunk_id": LAW_CHUNK, "document_id": "7d237411cc7cb62e", "text": LAW_TEXT, "source_span": "제8조 제1항 제3호",
         "source_page": None, "source_path": "data/data_parsing/law/식품등의표시광고에관한법률_본문.json"},
        {"chunk_id": HFF_CHUNK, "document_id": "aaaaaaaaaaaaaaaa", "text": "건강기능식품의 기준", "source_span": None,
         "source_page": 3, "source_path": "data/data_parsing/law/건강기능식품의 기준 및 규격.json"},
    ]
    chunk_path = tmp_path / "chunks.jsonl"
    chunk_path.write_text("".join(json.dumps(c, ensure_ascii=False) + "\n" for c in chunks), encoding="utf-8")
    registry = tmp_path / "registry.csv"
    registry.write_text(f"document_id,source_path,title,version\n7d237411cc7cb62e,x,{ACT},\naaaaaaaaaaaaaaaa,y,건강기능식품의 기준 및 규격,\n",
                        encoding="utf-8")
    return chunk_path, registry, tmp_path


FACT_CHUNK = "3422fc7d2d8aad23:R000001"
FACT_TEXT = "갱년기 남성의 건강에 도움을 줄 수 있음"


def gold_row(row_id="M1", **override):
    # productFacts는 라벨러의 메모다. 모델 입력에는 들어가지 않는다 (운영은 일반식품에 상품 사실을 주지 않는다).
    row = {"id": row_id, "reviewStatus": "DRAFT", "text": "이 일반식품은 건강기능식품처럼 기능성이 있습니다.",
           "productCategory": "GENERAL_FOOD", "asOfDate": "2026-12-02", "productFacts": [{"fact": "일반식품이다"}],
           "decision": "UNSUITABLE", "violationCode": "3", "rationale": "건강기능식품으로 오인한다.",
           "evidenceIds": [f"law:{LAW_CHUNK}"], "caseIds": []}
    return {**row, **override}


def hff_row(row_id="H1", **override):
    """개별인정형 건강기능식품 적합 표본: 근거는 인정번호로 조회한 상품 사실이다."""
    row = {"id": row_id, "reviewStatus": "DRAFT", "text": FACT_TEXT, "productCategory": "HEALTH_FUNCTIONAL_FOOD",
           "recognitionNo": "2023-40", "asOfDate": "2026-12-02", "productFacts": [{"fact": "라벨러의 메모 문장"}],
           "decision": "SUITABLE", "violationCode": None, "rationale": "인정된 기능성 표현이다.",
           "evidenceIds": [f"law:{LAW_CHUNK}", f"fact:{FACT_CHUNK}"], "caseIds": []}
    return {**row, **override}


def fact_evidence(chunk_id=FACT_CHUNK):
    from src.retrieval.evidence_contract import Evidence

    return Evidence(evidenceType="PRODUCT_FACT", documentId="3422fc7d2d8aad23", chunkId=chunk_id, documentTitle="개별인정형",
                    documentVersion=None, citation="2023-40", quote="원문 인용", quoteStartOffset=0, quoteEndOffset=5,
                    source={"url": None, "path": "p", "page": None, "span": None}, effectiveFrom=None, effectiveTo=None,
                    temporalStatus="UNKNOWN", applicability="CONFIRMED", conditions=["인정번호 2023-40", "원료명 X"],
                    score={"retrieval": 1.0, "rerank": None}, factText=FACT_TEXT, supportingSources=[])


def fact_response(chunk_id=FACT_CHUNK, status="FOUND"):
    found = status == "FOUND"
    fact = {"evidenceType": "PRODUCT_FACT", "documentId": "3422fc7d2d8aad23", "chunkId": chunk_id,
            "documentTitle": "개별인정형", "citation": "2023-40", "quote": "원문 인용",
            "source": {"path": "p", "page": None, "span": None}, "temporalStatus": "UNKNOWN",
            "applicability": "CONFIRMED", "conditions": ["인정번호 2023-40"], "factText": FACT_TEXT}
    return {"schemaVersion": "1.0", "status": "FOUND", "asOfDate": "2026-12-02",
            "targetStatuses": {"PRODUCT_FACT": {"status": status, "count": 1 if found else 0, "failure": None},
                               "LEGAL_PROVISION": {"status": "FOUND", "count": 1, "failure": None}},
            "results": ([fact] if found else []) + [law_result(LAW_CHUNK, "제8조 제1항 제3호")]}


OTHER_LAW_CHUNK = "7d237411cc7cb62e:A008:P001:I002"


def law_result(chunk_id=OTHER_LAW_CHUNK, citation="제8조 제1항 제2호"):
    return {"evidenceType": "LEGAL_PROVISION", "documentId": chunk_id.split(":")[0], "chunkId": chunk_id,
            "documentTitle": ACT, "citation": citation, "quote": "법령 원문",
            "source": {"path": "p", "page": None, "span": citation}, "temporalStatus": "IN_FORCE", "conditions": []}


def law_response(*results):
    return {"schemaVersion": "1.0", "status": "FOUND", "asOfDate": "2026-12-02",
            "targetStatuses": {"LEGAL_PROVISION": {"status": "FOUND", "count": len(results), "failure": None}},
            "results": list(results)}


def write_gold(tmp_path, *rows):
    path = tmp_path / "gold.jsonl"
    path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
    return path


def convert(files, *rows, mode="oracle", allow_draft=True, search_fn=None, split=None, fact_lookup=None):
    chunk_path, registry, tmp_path = files
    return B.build(write_gold(tmp_path, *rows), chunk_path, registry, mode, allow_draft, search_fn, split,
                   fact_lookup=fact_lookup)


def test_oracle_prompt_is_the_production_prompt_with_full_chunk_text(files):
    examples, manifest = convert(files, gold_row())
    user = json.loads(examples[0]["prompt"][1]["content"])
    assert examples[0]["prompt"][0]["role"] == "system" and user["sentenceId"] == "s1"
    assert user["productFacts"] == [] and manifest["labelProductFactsIgnored"] == ["M1"]
    assert user["evidence"] == [{"id": f"law:{LAW_CHUNK}", "kind": "LAW", "reference": "제8조 제1항 제3호",
                                 "excerpt": LAW_TEXT, "conditions": [], "allowedCodes": ["3"]}]
    same = B.search_result(gold_row(), [B.evidence_from_chunk(f"law:{LAW_CHUNK}", json.loads(files[0].read_text(encoding="utf-8").splitlines()[0]),
                                                              B.load_registry(files[1]), {"x": []})])
    assert examples[0]["prompt"] == model_messages(gold_row()["text"], "GENERAL_FOOD", same)
    assert manifest["ids"] == ["M1"] and manifest["chunkSha256"]


def test_completion_has_the_model_output_fields(files):
    examples, _ = convert(files, gold_row())
    label = json.loads(examples[0]["completion"][0]["content"])
    assert list(label) == ["sentenceId", "decision", "violationCode", "rationale", "evidenceIds", "caseIds"]
    assert label["evidenceIds"] == [f"law:{LAW_CHUNK}"] and label["caseIds"] == []


def test_suitable_example_with_law_evidence_has_no_code(files):
    row = gold_row("M2", decision="SUITABLE", violationCode=None)
    examples, _ = convert(files, row)
    label = json.loads(examples[0]["completion"][0]["content"])
    assert label["decision"] == "SUITABLE" and label["violationCode"] is None and label["evidenceIds"] == [f"law:{LAW_CHUNK}"]


def test_inputs_production_never_sends_to_the_model_are_skipped(files):
    # oracle에서 정답 근거가 없는 적합 표본은 근거 0개 프롬프트가 된다. 운영은 NO_EVIDENCE로 끝나 모델을 부르지 않는다
    # (RunPod Baseline: 이런 5건에서 모델이 AD02·CA001 같은 ID를 지어냈다)
    empty = gold_row("M2", decision="SUITABLE", violationCode=None, evidenceIds=[])
    examples, manifest = convert(files, gold_row(), empty)
    assert manifest["ids"] == ["M1"] and manifest["noModelCall"] == ["M2"]
    assert "NO_EVIDENCE" in manifest["skipped"][0]["reason"]
    # retrieved: 조문 위치가 없는 법령만 검색돼도 운영은 모델을 부르지 않는다
    uncited = law_response(law_result(HFF_CHUNK, citation=None))
    examples, manifest = convert(files, gold_row(), mode="retrieved", search_fn=lambda request: uncited)
    assert examples == [] and manifest["noModelCall"] == ["M1"]


def test_hff_only_document_gets_the_category_condition(files):
    chunk = {"chunk_id": HFF_CHUNK, "document_id": "aaaaaaaaaaaaaaaa", "text": "건강기능식품의 기준", "source_span": None,
             "source_page": 3, "source_path": "data/data_parsing/law/건강기능식품의 기준 및 규격.json"}
    evidence = B.evidence_from_chunk(f"law:{HFF_CHUNK}", chunk, B.load_registry(files[1]), {})
    assert evidence.conditions == ["productCategory=HEALTH_FUNCTIONAL_FOOD"] and evidence.citation is None and evidence.allowed_codes == []


def test_unfinished_labels_are_skipped_or_rejected(files):
    hold = gold_row("M3", reviewStatus="HOLD", decision=None, violationCode=None)
    examples, manifest = convert(files, gold_row(), hold)
    assert manifest["ids"] == ["M1"] and manifest["skipped"][0]["id"] == "M3"
    examples, manifest = convert(files, gold_row(), allow_draft=False)
    assert examples == [] and "승인 전" in manifest["skipped"][0]["reason"]
    examples, _ = convert(files, gold_row(reviewStatus="APPROVED"), allow_draft=False)
    assert len(examples) == 1


def test_gold_code_must_be_allowed_by_the_cited_law(files):
    with pytest.raises(B.DataError, match="allowedCodes"):
        convert(files, gold_row(violationCode="5-나"))
    with pytest.raises(B.DataError, match="코드 목록"):
        convert(files, gold_row(violationCode="99"))
    with pytest.raises(B.DataError, match="청크 파일에 없는 근거"):
        convert(files, gold_row(evidenceIds=["law:ffffffffffffffff:A001"]))
    with pytest.raises(B.DataError, match="rationale"):
        convert(files, gold_row(rationale=" "))
    with pytest.raises(B.DataError, match="violationCode가 있다"):
        convert(files, gold_row(decision="SUITABLE"))


def test_retrieved_mode_uses_the_search_result_and_ignores_label_facts(files):
    seen = {}

    def fake_search(request):
        seen["request"] = request
        return {
            "schemaVersion": "1.0", "status": "FOUND", "asOfDate": "2026-12-02",
            "targetStatuses": {"LEGAL_PROVISION": {"status": "FOUND", "count": 1, "failure": None}},
            "results": [{"evidenceType": "LEGAL_PROVISION", "documentId": "7d237411cc7cb62e", "chunkId": LAW_CHUNK,
                         "documentTitle": ACT, "citation": "제8조 제1항 제3호", "quote": LAW_TEXT,
                         "source": {"path": "p", "page": None, "span": "제8조 제1항 제3호"}, "temporalStatus": "IN_FORCE", "conditions": []}],
        }

    examples, _ = convert(files, gold_row(), mode="retrieved", search_fn=fake_search)
    user = json.loads(examples[0]["prompt"][1]["content"])
    assert seen["request"]["claim"]["text"] == gold_row()["text"] and seen["request"]["asOfDate"] == "2026-12-02"
    assert user["evidence"][0]["id"] == f"law:{LAW_CHUNK}" and user["evidence"][0]["allowedCodes"] == ["3"]
    assert user["productFacts"] == []  # 일반식품: 라벨의 productFacts는 입력에 안 들어가고, 운영처럼 상품 사실 검색도 없다
    assert "PRODUCT_FACT" not in seen["request"]["searchTargets"] and seen["request"]["product"]["identifiers"] is None


def test_retrieved_mode_keeps_samples_whose_gold_evidence_was_not_retrieved(files):
    examples, manifest = convert(files, gold_row(), mode="retrieved", search_fn=lambda request: law_response(law_result()))
    label = json.loads(examples[0]["completion"][0]["content"])
    assert label["evidenceIds"] == [f"law:{LAW_CHUNK}"] and label["violationCode"] == "3"
    assert manifest["goldEvidenceMissingFromPrompt"] == ["M1"]


# --- 상품 사실(방안 B): 운영과 같은 경로로만 입력에 들어가고, 라벨은 비교용 ---

def test_oracle_builds_the_fact_evidence_from_the_recognition_number_lookup(files):
    seen = []

    def lookup(number):
        seen.append(number)
        return [fact_evidence()]

    examples, manifest = convert(files, hff_row(), fact_lookup=lookup)
    user = json.loads(examples[0]["prompt"][1]["content"])
    assert seen == ["2023-40"]
    assert user["evidence"][0]["id"] == f"law:{LAW_CHUNK}"
    assert user["evidence"][1] == {"id": f"fact:{FACT_CHUNK}", "kind": "FACT", "reference": "2023-40", "excerpt": FACT_TEXT,
                                   "conditions": ["인정번호 2023-40", "원료명 X"], "allowedCodes": []}
    assert user["productFacts"] == [FACT_TEXT] and "라벨러의 메모 문장" not in examples[0]["prompt"][1]["content"]
    label = json.loads(examples[0]["completion"][0]["content"])
    assert label["evidenceIds"] == [f"law:{LAW_CHUNK}"] and label["violationCode"] is None  # 상품 사실은 모델이 인용하지 않는다
    assert manifest["factChecks"] == [{"id": "H1", "expected": [f"fact:{FACT_CHUNK}"], "found": [f"fact:{FACT_CHUNK}"], "match": True}]
    assert manifest["factMismatch"] == [] and manifest["labelProductFactsIgnored"] == ["H1"]


def test_oracle_skips_fact_samples_when_the_source_records_are_missing(files):
    from src.retrieval.product_fact_lookup import ProductFactSourceMissing

    def missing(number):
        raise ProductFactSourceMissing("data/data_chunking/records/3422fc7d2d8aad23.jsonl")

    examples, manifest = convert(files, gold_row(), hff_row(), fact_lookup=missing)
    assert manifest["ids"] == ["M1"] and manifest["skipped"][0]["id"] == "H1"
    assert "원본 레코드" in manifest["skipped"][0]["reason"]


def test_oracle_stops_when_the_label_fact_is_not_in_the_lookup_result(files):
    with pytest.raises(B.DataError, match="H1.*조회 결과에 없다"):
        convert(files, hff_row(), fact_lookup=lambda number: [fact_evidence("3422fc7d2d8aad23:R000009")])


def test_fact_samples_that_production_cannot_produce_are_skipped_with_a_reason(files):
    no_number = hff_row("H2", recognitionNo=None)
    general_with_fact = gold_row("M5", decision="SUITABLE", violationCode=None, evidenceIds=[f"fact:{FACT_CHUNK}"])
    examples, manifest = convert(files, gold_row(), no_number, general_with_fact, fact_lookup=lambda n: [fact_evidence()])
    assert manifest["ids"] == ["M1"]
    reasons = {item["id"]: item["reason"] for item in manifest["skipped"]}
    assert "recognitionNo가 없어" in reasons["H2"] and "GENERAL_FOOD" in reasons["M5"]


def test_recognition_number_is_only_for_hff_and_must_be_well_formed(files):
    with pytest.raises(B.DataError, match="GENERAL_FOOD 표본에 recognitionNo"):
        convert(files, gold_row(recognitionNo="2023-40"))
    with pytest.raises(B.DataError, match="인정번호 형식"):
        convert(files, hff_row(recognitionNo="abc"), fact_lookup=lambda n: [])
    examples, _ = convert(files, hff_row(recognitionNo="제2023-040호"), fact_lookup=lambda n: [fact_evidence()])
    assert len(examples) == 1  # 표기 차이는 조회 쪽에서 YYYY-N으로 맞춘다


def test_retrieved_mode_sends_the_recognition_number_and_uses_the_found_fact(files):
    seen = {}

    def search(request):
        seen["request"] = request
        return fact_response()

    examples, manifest = convert(files, hff_row(), mode="retrieved", search_fn=search)
    request = seen["request"]
    assert request["product"]["identifiers"] == {"recognitionNo": "2023-40"}
    assert request["searchTargets"][-1] == "PRODUCT_FACT" and request["topK"]["PRODUCT_FACT"] == 5
    user = json.loads(examples[0]["prompt"][1]["content"])
    assert user["productFacts"] == [FACT_TEXT] and user["evidence"][0]["id"] == f"fact:{FACT_CHUNK}"
    assert "라벨러의 메모 문장" not in examples[0]["prompt"][1]["content"]
    assert manifest["factMismatch"] == []


def test_retrieved_mode_skips_a_sample_whose_fact_search_failed(files):
    def failed(request):
        return {**fact_response(status="NO_MATCH"), "status": "PARTIAL",
                "targetStatuses": {"PRODUCT_FACT": {"status": "FAILED", "count": 0, "failure": {"code": "SOURCE_NOT_FOUND"}}}}

    examples, manifest = convert(files, hff_row(), mode="retrieved", search_fn=failed)
    assert examples == [] and "PRODUCT_FACT" in manifest["skipped"][0]["reason"]


def test_fact_mismatch_is_skipped_for_training_and_recorded_for_evaluation(files):
    other = lambda request: fact_response("3422fc7d2d8aad23:R000002")  # noqa: E731
    examples, manifest = convert(files, hff_row(split="train"), mode="retrieved", search_fn=other, split="train")
    assert examples == [] and "상품 사실이 라벨과 다르다" in manifest["skipped"][0]["reason"]
    examples, manifest = convert(files, hff_row(split="validation"), mode="retrieved", search_fn=other, split="validation")
    assert manifest["ids"] == ["H1"] and manifest["factMismatch"] == ["H1"]
    user = json.loads(examples[0]["prompt"][1]["content"])
    assert user["evidence"][0]["id"] == "fact:3422fc7d2d8aad23:R000002"  # 입력에는 실제 조회 결과가 들어간다


def test_same_group_or_same_text_in_different_splits_stops_the_build(files):
    leaked_group = [gold_row("A", split="train", groupId="G1", text="문구 하나"),
                    gold_row("B", split="validation", groupId="G1", text="문구 둘")]
    with pytest.raises(B.DataError, match="데이터 누수.*groupId.*G1"):
        convert(files, *leaked_group)
    leaked_text = [gold_row("A", split="train", groupId="G1", text="같은  문구"),
                   gold_row("B", split="test", groupId="G2", text="같은 문구")]
    with pytest.raises(B.DataError, match="데이터 누수.*광고 문구"):
        convert(files, *leaked_text, split="test")  # split 필터를 줘도 전체 표본을 검사한다
    same_split = [gold_row("A", split="validation", groupId="G1", text="문구 하나"),
                  gold_row("B", split="validation", groupId="G1", text="문구 하나")]
    examples, _ = convert(files, *same_split)
    assert len(examples) == 2


def test_citation_rule_matches_the_search_adapter():
    search_evidence = pytest.importorskip("src.retrieval.search_evidence")
    for span in ("제8조 제1항 제3호", "별표 1 / 원본 줄 35-38", "부칙", "PG104:S0446", None, ""):
        assert B.citation_of({"source_span": span}) == search_evidence._legal_citation(span or None)


# --- RunPod 실행 파일: 가이드 본문과 같은 코드인지, 한도가 4096인지, 스크립트 문법 ---

import re
import shutil
import subprocess

GUIDE = Path(B.ROOT) / "src" / "model" / "파인튜닝_구현_가이드.md"
RUNPOD = Path(B.ROOT) / "src" / "model" / "runpod"


def guide_block(marker: str) -> str:
    blocks = re.findall(r"```python\n(.*?)```", GUIDE.read_text(encoding="utf-8"), flags=re.S)
    return next(block for block in blocks if marker in block)


def test_runpod_scripts_match_the_guide_code_and_use_the_4096_limit():
    assert (RUNPOD / "train_judge.py").read_text(encoding="utf-8") == guide_block("SFTTrainer(")
    assert (RUNPOD / "eval_judge.py").read_text(encoding="utf-8") == guide_block("def valid_prediction")
    assert "max_length = 4096" in (RUNPOD / "train_judge.py").read_text(encoding="utf-8")
    assert "MAX_PROMPT_TOKENS = 4096" in (RUNPOD / "eval_judge.py").read_text(encoding="utf-8")
    assert "3072" not in GUIDE.read_text(encoding="utf-8")


def test_run_script_has_valid_bash_syntax_and_lists_every_command():
    script = (RUNPOD / "run.sh").read_text(encoding="utf-8")
    assert "\r" not in script
    for command in ("setup)", "model)", "baseline)", "smoke)", "train)", "eval-adapter)", "serve)", "eval-vllm)",
                    "stop-serve)"):
        assert command in script
    bash = shutil.which("bash")
    if bash:
        assert subprocess.run([bash, "-n", str(RUNPOD / "run.sh")], capture_output=True).returncode == 0


def test_prepare_upload_collects_files_with_lf_and_checksums(tmp_path):
    from src.model.runpod import prepare_upload as U

    data = tmp_path / "finetune"
    data.mkdir()
    (data / "eval-oracle.jsonl").write_text('{"prompt": [], "completion": []}\n', encoding="utf-8")
    (data / "eval-oracle.manifest.json").write_text("{}\n", encoding="utf-8")
    files = U.prepare(tmp_path / "upload", data)
    names = {path.name for path in files}
    assert {"run.sh", "train_judge.py", "eval_judge.py", "eval_judge_vllm.py", "codes.py", "source-commit.txt",
            "prediction_schema.json", "eval-oracle.jsonl", "SHA256SUMS"} <= names
    assert b"\r" not in (tmp_path / "upload" / "run.sh").read_bytes()
    sums = (tmp_path / "upload" / "SHA256SUMS").read_text(encoding="utf-8")
    assert "eval-oracle.jsonl" in sums and "run.sh" in sums
    assert "VIOLATION_CODES" in (tmp_path / "upload" / "codes.py").read_text(encoding="utf-8")
    # 운영 판정 호출이 vLLM에 보내는 스키마와 같아야 운영과 같은 조건의 평가가 된다
    from src.supervisor.fixed_review import response_schema
    schema = json.loads((tmp_path / "upload" / "prediction_schema.json").read_text(encoding="utf-8"))
    assert schema == response_schema()


def test_split_filter_and_token_limit(files):
    rows = [gold_row("M1", split="train"), gold_row("M2", split="validation", text="다른 광고 문구입니다.")]
    chunk_path, registry, tmp_path = files
    gold = write_gold(tmp_path, *rows)
    examples, manifest = B.build(gold, chunk_path, registry, "oracle", True, split="validation")
    assert manifest["ids"] == ["M2"] and manifest["split"] == "validation"
    examples, manifest = B.build(gold, chunk_path, registry, "oracle", True, counter=lambda e: 300, max_tokens=4096)
    assert manifest["tokens"] == {"max": 300, "limit": 4096} and manifest["tokenOverflow"] == []


def test_samples_over_the_token_limit_are_skipped_and_recorded(files):
    # 학습·평가 스크립트가 4,096토큰을 넘는 입력을 받지 않으니, 멈추지 않고 그 표본만 빼서 남긴다
    chunk_path, registry, tmp_path = files
    gold = write_gold(tmp_path, gold_row("M1"), gold_row("M2", text="다른 광고 문구입니다."))
    sizes = {"M1": 5000, "M2": 300}

    def counter(example):
        text = json.loads(example["prompt"][1]["content"])["text"]
        return sizes["M1" if text == gold_row()["text"] else "M2"]

    examples, manifest = B.build(gold, chunk_path, registry, "oracle", True, counter=counter, max_tokens=4096)
    assert manifest["ids"] == ["M2"] and manifest["tokenOverflow"] == ["M1"]
    assert manifest["skipped"] == [{"id": "M1", "reason": "프롬프트+정답 5000토큰이 한도 4096를 넘는다"}]
    assert manifest["tokens"] == {"max": 300, "limit": 4096}


def test_cli_manifest_records_how_the_data_was_made(files, monkeypatch):
    chunk_path, registry, tmp_path = files
    gold = write_gold(tmp_path, gold_row("M1"))
    monkeypatch.setattr(B, "record_hashes", lambda root=B.ROOT: {"3422fc7d2d8aad23.jsonl": "abc"})
    out = tmp_path / "out" / "eval-oracle.jsonl"
    assert B.main(["--gold", str(gold), "--mode", "oracle", "--allow-draft", "--chunks", str(chunk_path),
                   "--registry", str(registry), "--out", str(out)]) == 0
    provenance = json.loads(out.with_suffix(".manifest.json").read_text(encoding="utf-8"))["provenance"]
    assert provenance["search"] is None and provenance["tokenizer"] is None  # oracle은 검색을 쓰지 않는다
    assert provenance["productFactRecords"] == {"3422fc7d2d8aad23.jsonl": "abc"}
    assert provenance["sourceCommit"] is None or len(provenance["sourceCommit"].split()[0]) == 40


SEARCH_PAYLOAD = {
    "schemaVersion": "1.0", "status": "FOUND", "asOfDate": "2026-12-02",
    "targetStatuses": {"LEGAL_PROVISION": {"status": "FOUND", "count": 1, "failure": None}},
    "results": [{"evidenceType": "LEGAL_PROVISION", "documentId": "7d237411cc7cb62e", "chunkId": LAW_CHUNK,
                 "documentTitle": ACT, "citation": "제8조 제1항 제3호", "quote": LAW_TEXT,
                 "source": {"path": "p", "page": None, "span": "제8조 제1항 제3호"}, "temporalStatus": "IN_FORCE",
                 "conditions": []}]}


def run_retrieved(files, *extra):
    chunk_path, registry, tmp_path = files
    out = tmp_path / "eval-retrieved.jsonl"
    code = B.main(["--gold", str(write_gold(tmp_path, gold_row("M1"))), "--mode", "retrieved", "--allow-draft",
                   "--index-version", "idx-v9", "--chunks", str(chunk_path), "--registry", str(registry),
                   "--out", str(out), *extra])
    manifest = out.with_suffix(".manifest.json")
    return code, json.loads(manifest.read_text(encoding="utf-8")) if manifest.exists() else None


def test_retrieved_settings_recorded_in_the_manifest_match_the_search_call(files, monkeypatch):
    from src.retrieval import search_evidence as S
    from src.retrieval.legal_recall_v8 import STRATEGY_VERSION

    calls = []
    monkeypatch.setattr(S, "initialize_search", lambda version, **kw: calls.append((version, kw)))
    monkeypatch.setattr(S, "search_evidence", lambda request: SEARCH_PAYLOAD)
    code, manifest = run_retrieved(files, "--no-graph")
    assert code == 0
    assert calls == [("idx-v9", {"chunk_path": files[0], "retriever": "fused", "graph_expansion": False,
                                 "legal_strategy": "guarded_v17_llm"})]
    assert manifest["provenance"]["search"] == {"indexVersion": "idx-v9", "retriever": "fused", "graphExpansion": False,
                                                "queryExpansion": STRATEGY_VERSION}


def fake_graph_search(monkeypatch, graph, warn_on_start=False, warn_on_search=False):
    """검색기를 흉내 낸다: 준비할 때 그래프 연결을 예열하고, 검색할 때 법령 결과의 짝 조항을 그래프에서 찾는다."""
    from types import SimpleNamespace

    from src.retrieval import graph_expansion, search_evidence as S

    service, calls = SimpleNamespace(graph=graph), []

    def initialize(version, **kw):
        calls.append(kw)
        if warn_on_start:
            graph_expansion.logger.warning("graph expansion skipped", extra={"error": "ServiceUnavailable: 예열"})
        return service

    def search(request):
        service.graph.paired_provisions([LAW_CHUNK])
        if warn_on_search:
            graph_expansion.logger.warning("graph expansion skipped", extra={"error": "ServiceUnavailable: 검색"})
        return SEARCH_PAYLOAD

    monkeypatch.setattr(B, "load_dotenv", lambda path: calls.append(path))
    monkeypatch.setattr(S, "initialize_search", initialize)
    monkeypatch.setattr(S, "search_evidence", search)
    return calls


def test_retrieved_searches_with_graph_expansion_like_the_worker_and_records_the_pairs_used(files, monkeypatch):
    from types import SimpleNamespace

    from src.retrieval.graph_expansion import GraphLink, logger

    link = GraphLink("426e03491e10c123:B001:R012", LAW_CHUNK, "3")
    graph = SimpleNamespace(name="fake-graph", database="kg", paired_provisions=lambda ids: [link])
    calls = fake_graph_search(monkeypatch, graph)
    handlers = list(logger.handlers)
    code, manifest = run_retrieved(files)
    assert code == 0
    # 운영 워커처럼 저장소 .env를 읽고 그래프 확장을 켠다
    assert calls == [B.ROOT / ".env", {"chunk_path": files[0], "retriever": "fused", "graph_expansion": True,
                                           "legal_strategy": "guarded_v17_llm"}]
    search = manifest["provenance"]["search"]
    assert search["graphExpansion"] is True
    assert search["graph"]["name"] == "fake-graph" and search["graph"]["database"] == "kg"
    assert search["graph"]["pairsUsed"] == 1 and len(search["graph"]["pairsSha256"]) == 64
    assert logger.handlers == handlers  # 실패 기록기는 변환이 끝나면 떼어 낸다


@pytest.mark.parametrize("connected, warn_on_start, warn_on_search, message", [
    (False, False, False, "접속 정보"),
    (True, True, False, "그래프에 연결하지 못했다 (graph expansion skipped: ServiceUnavailable: 예열)"),
    (True, False, True, "그래프 조회가 1번 실패해 일부 표본에서 짝 조항이 빠졌다"),
])
def test_retrieved_stops_when_graph_expansion_is_missing_or_fails(files, monkeypatch, capsys, connected, warn_on_start,
                                                                   warn_on_search, message):
    """검색기는 그래프 실패를 오류 없이 넘기므로, 변환기가 멈추지 않으면 운영과 다른 입력이 학습 데이터에 섞인다."""
    from types import SimpleNamespace

    from src.retrieval.graph_expansion import logger

    graph = SimpleNamespace(name="fake-graph", paired_provisions=lambda ids: []) if connected else None
    fake_graph_search(monkeypatch, graph, warn_on_start, warn_on_search)
    handlers = list(logger.handlers)
    code, manifest = run_retrieved(files)
    assert code == 1 and manifest is None
    assert message in capsys.readouterr().err
    assert logger.handlers == handlers


def test_training_split_skips_samples_whose_gold_evidence_was_not_retrieved(files):
    chunk_path, registry, tmp_path = files
    gold = write_gold(tmp_path, gold_row("M1", split="train"))
    examples, manifest = B.build(gold, chunk_path, registry, "retrieved", True, lambda request: law_response(law_result()), split="train")
    assert examples == [] and "정답 근거가 검색 결과에 없음" in manifest["skipped"][0]["reason"]


def test_default_output_names_follow_the_guide():
    assert B.default_outputs("train", "retrieved") == ["train.jsonl"]
    assert B.default_outputs("validation", "retrieved") == ["validation.jsonl", "eval-retrieved.jsonl"]
    assert B.default_outputs("validation", "oracle") == ["eval-oracle.jsonl"]
    assert B.default_outputs("test", "retrieved") == ["test-retrieved.jsonl"]
    assert B.default_outputs(None, "oracle") == ["eval-oracle.jsonl"]
