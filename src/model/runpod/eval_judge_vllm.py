"""운영 Agent와 같은 조건으로 판정 모델을 평가한다 (vLLM OpenAI 호환 서버 + JSON 스키마 제약).

eval_judge.py는 transformers로 제약 없이 생성해서, 지시문에 없는 필드(decision·rationale·sentenceId)를 모델이 빠뜨리면
판정이 맞아도 모두 형식 오류가 된다. 운영(src/supervisor/fixed_review.judge_with_http)은 vLLM에 JSON 스키마 제약을 걸어
호출하므로, 이 스크립트는 그 호출과 응답 검사를 그대로 따른다.

- 요청: 평가 JSONL의 prompt를 messages로, temperature 0, max_tokens 512, response_format json_schema("ad_review", 요청별 스키마).
  요청별 스키마는 프롬프트의 후보(조문 위치가 있는 LAW ID, CASE ID, 그 법령들의 allowedCodes)와 판정·코드·근거 조합으로
  좁힌 것이다: 적합이면 코드 null, 부적합이면 코드마다 갈래를 두고 첫 근거는 그 코드를 허용하는 법령, 인용은 최대 2개
  (운영 fixed_review.response_schema(evidence)와 같다)
- 응답 검사(운영과 같은 순서): finish_reason이 stop → Prediction 스키마(6개 필드, 추가 필드 금지, 빈 문자열 금지) →
  evidenceIds는 후보 중 조문 위치(reference)가 있는 LAW, caseIds는 CASE → 부적합이면 대표 코드가 인용 법령의 allowedCodes에 있음,
  적합이면 violationCode가 null
- 지표 이름은 eval_judge.py와 같다. 거절 사유별 건수(rejections)를 더 남긴다. 지연은 HTTP 요청 기준이다.

기본 스키마는 prepare_upload가 운영과 같은 함수(fixed_review.response_schema())로 만든 prediction_schema.json이고,
표본마다 narrow_schema()로 좁혀 보낸다.
표준 라이브러리만 쓰므로 vLLM 서버와 다른 파이썬 환경에서 실행해도 된다.

사용: python3 eval_judge_vllm.py --dataset eval-oracle.jsonl --model qwen25-base --out results/qwen25-base-oracle-vllm
"""

import argparse
import hashlib
import json
import math
import os
import re
import statistics
import time
import urllib.error
import urllib.request
from pathlib import Path

MAX_NEW_TOKENS = 512
FIELDS = {"sentenceId", "decision", "violationCode", "rationale", "evidenceIds", "caseIds"}
TEXT = re.compile(r"\S")


def chat_request(model: str, messages: list[dict], schema: dict, chat_template_kwargs: dict | None = None) -> dict:
    """운영 judge_with_http와 같은 요청 본문.

    chat_template_kwargs는 기본 모델의 채팅 템플릿 옵션이다(vLLM chat completions의 chat_template_kwargs).
    예: Qwen3의 생각 모드 끄기 {"enable_thinking": false}. 없으면 운영 요청과 글자까지 같다."""
    body = {
        "model": model,
        "messages": messages,
        "temperature": 0,
        "max_tokens": MAX_NEW_TOKENS,
        "response_format": {"type": "json_schema", "json_schema": {"name": "ad_review", "schema": schema}},
    }
    if chat_template_kwargs:
        body["chat_template_kwargs"] = chat_template_kwargs
    return body


MAX_CITATIONS = 2


def narrow_schema(schema: dict, evidence: list[dict]) -> dict:
    """운영 fixed_review.narrow_schema와 같다: 후보 ID와 판정·코드·근거 조합으로 스키마를 좁힌다."""
    laws = [item for item in evidence if item["kind"] == "LAW" and item.get("reference")]
    law_ids = list(dict.fromkeys(item["id"] for item in laws))
    case_ids = list(dict.fromkeys(item["id"] for item in evidence if item["kind"] == "CASE"))
    codes = list(dict.fromkeys(code for item in laws for code in item.get("allowedCodes", [])))

    def choices(values, **extra):
        if not values:
            return {"type": "array", "maxItems": 0}
        return {"type": "array", **extra, "items": {"type": "string", "enum": values}, "maxItems": MAX_CITATIONS}

    def branch(**overrides):
        properties = {key: overrides.get(key, value) for key, value in schema["properties"].items()}
        return {**schema, "properties": properties}

    cases = choices(case_ids)
    if not codes:
        return branch(violationCode={"type": "null"}, evidenceIds=choices(law_ids), caseIds=cases)
    suitable = branch(decision={"type": "string", "const": "SUITABLE"}, violationCode={"type": "null"},
                      evidenceIds=choices(law_ids), caseIds=cases)
    unsuitable = [
        branch(decision={"type": "string", "const": "UNSUITABLE"}, violationCode={"type": "string", "const": code},
               evidenceIds=choices(law_ids, prefixItems=[{"type": "string", "enum": list(dict.fromkeys(
                   item["id"] for item in laws if code in item.get("allowedCodes", [])))}], minItems=1),
               caseIds=cases)
        for code in codes
    ]
    return {"anyOf": [suitable, *unsuitable]}


# 실험용 변형 (운영 기본값은 production). 운영 코드는 바꾸지 않고 평가에서만 켠다
VARIANTS = ("production", "evidence-first", "evidence-first-hint")
EVIDENCE_FIRST_ORDER = ("sentenceId", "rationale", "evidenceIds", "decision", "violationCode", "caseIds")
HINT = (" 먼저 판정 이유를 쓰고, 후보 법령 중 광고 문구에 직접 해당하는 가장 구체적인 조항(allowedCodes가 하나인 행 등)을 "
        "evidenceIds 첫 번째에 넣은 뒤 그 조항의 allowedCodes에서 위반 코드를 고르세요. 직접 해당하는 조항이 없으면 적합입니다.")


def evidence_first_schema(schema: dict, evidence: list[dict]) -> dict:
    """실험: 이유 → 근거 → 판정 → 코드 순서로 쓰게 하고, 갈래를 근거 기준으로 나눈다.

    운영(narrow_schema)은 코드를 먼저 정하고 그 코드를 허용하는 근거를 고르게 한다. 여기서는 첫 근거(법령)를 먼저 고르고
    코드는 그 법령의 allowedCodes에서만 고른다. 후보 선택 실패(정답 행이 있는데 다른 행을 고름)를 줄이는지 보는 실험이다.
    인용 수 상한, 허용 코드가 없을 때 적합으로 몰지 않는 규칙은 운영과 같다. 응답 검사(accept)는 운영과 같다."""
    laws = [item for item in evidence if item["kind"] == "LAW" and item.get("reference")]
    law_ids = list(dict.fromkeys(item["id"] for item in laws))
    case_ids = list(dict.fromkeys(item["id"] for item in evidence if item["kind"] == "CASE"))
    coded = {}
    for item in laws:
        coded.setdefault(item["id"], [])
        coded[item["id"]] = list(dict.fromkeys(coded[item["id"]] + list(item.get("allowedCodes", []))))
    coded = {law_id: codes for law_id, codes in coded.items() if codes}

    def choices(values, **extra):
        if not values:
            return {"type": "array", "maxItems": 0}
        return {"type": "array", **extra, "items": {"type": "string", "enum": values}, "maxItems": MAX_CITATIONS}

    def branch(**overrides):
        properties = {key: overrides.get(key, schema["properties"][key]) for key in EVIDENCE_FIRST_ORDER}
        return {**schema, "properties": properties}

    cases = choices(case_ids)
    if not coded:
        return branch(violationCode={"type": "null"}, evidenceIds=choices(law_ids), caseIds=cases)
    suitable = branch(decision={"type": "string", "const": "SUITABLE"}, violationCode={"type": "null"},
                      evidenceIds=choices(law_ids), caseIds=cases)
    unsuitable = [
        branch(evidenceIds=choices(law_ids, prefixItems=[{"type": "string", "enum": [law_id]}], minItems=1),
               decision={"type": "string", "const": "UNSUITABLE"}, violationCode={"type": "string", "enum": codes},
               caseIds=cases)
        for law_id, codes in coded.items()
    ]
    return {"anyOf": [suitable, *unsuitable]}


def trim_laws(messages: list[dict], max_laws: int) -> list[dict]:
    """실험: 프롬프트의 법령 근거를 앞에서부터 max_laws개만 남긴다 (0이면 그대로). 사례·상품 사실은 그대로 둔다.

    법령 순서는 검색 순위이고 그래프로 붙은 법 제8조 조항이 대부분 뒤에 온다. 오답 후보를 줄이면 정답 행 선택이
    나아지는지 보는 실험이다. 운영에서라면 검색 topK나 Agent의 후보 필터로 같은 효과를 낸다."""
    if not max_laws:
        return messages
    *head, user = messages
    request = json.loads(user["content"])
    kept, laws = [], 0
    for item in request["evidence"]:
        if item["kind"] == "LAW":
            laws += 1
            if laws > max_laws:
                continue
        kept.append(item)
    return [*head, {**user, "content": json.dumps({**request, "evidence": kept}, ensure_ascii=False)}]


def request_parts(messages: list[dict], schema: dict, evidence: list[dict], variant: str) -> tuple[list[dict], dict]:
    """변형에 따라 모델에 보낼 messages와 스키마. production은 운영 judge_with_http와 같다."""
    if variant == "production":
        return messages, narrow_schema(schema, evidence)
    if variant == "evidence-first-hint":
        system, *rest = messages
        messages = [{**system, "content": system["content"] + HINT}, *rest]
    return messages, evidence_first_schema(schema, evidence)


def _text(value) -> bool:
    return isinstance(value, str) and bool(TEXT.search(value))


def schema_ok(prediction) -> bool:
    """운영 Prediction 모델과 같은 조건: 6개 필드만, sentenceId는 s1, 문자열은 공백만이면 안 된다."""
    if not isinstance(prediction, dict) or prediction.keys() != FIELDS:
        return False
    if prediction["sentenceId"] != "s1" or prediction["decision"] not in ("SUITABLE", "UNSUITABLE"):
        return False
    if prediction["violationCode"] is not None and not _text(prediction["violationCode"]):
        return False
    if not _text(prediction["rationale"]):
        return False
    return all(isinstance(prediction[f], list) and all(_text(v) for v in prediction[f]) for f in ("evidenceIds", "caseIds"))


def accept(response: dict, supplied: dict) -> tuple[dict | None, str | None]:
    """운영과 같은 순서로 응답을 받아들인다. (예측, 거절 사유) — 받아들이면 사유는 None."""
    try:
        choice = response["choices"][0]
        if choice["finish_reason"] != "stop":
            return None, "finish_reason"
        prediction = json.loads(choice["message"]["content"])
    except (KeyError, IndexError, TypeError, ValueError):
        return None, "parse"
    if not schema_ok(prediction):
        return None, "schema"
    laws = {e["id"]: e for e in supplied["evidence"] if e["kind"] == "LAW" and e.get("reference")}
    cases = {e["id"] for e in supplied["evidence"] if e["kind"] == "CASE"}
    if any(i not in laws for i in prediction["evidenceIds"]) or any(i not in cases for i in prediction["caseIds"]):
        return None, "evidence"
    if prediction["decision"] == "UNSUITABLE":
        if not any(prediction["violationCode"] in laws[i].get("allowedCodes", []) for i in prediction["evidenceIds"]):
            return None, "code"
    elif prediction["violationCode"] is not None:
        return None, "code"
    return prediction, None


def raw_content(response: dict):
    try:
        return response["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError):
        return None


def auth_headers(api_key: str) -> dict:
    """vLLM을 키(VLLM_API_KEY)와 함께 띄웠을 때 /v1 요청에 필요한 헤더. 운영 judge_with_http와 같은 Bearer 형식."""
    return {"Authorization": f"Bearer {api_key}"} if api_key else {}


def http_sender(base_url: str, timeout: float = 120.0, api_key: str = ""):
    def send(body: dict) -> dict:
        request = urllib.request.Request(f"{base_url.rstrip('/')}/chat/completions", data=json.dumps(body).encode("utf-8"),
                                         headers={"Content-Type": "application/json", **auth_headers(api_key)})
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                return json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:  # 서버가 요청을 거절한 경우. 전체 본문을 진단 로그에 남긴다
            body_text = exc.read().decode("utf-8", "replace")
            return {"error": f"HTTP {exc.code}: {body_text}", "failureType": "http_error",
                    "statusCode": exc.code, "responseBody": body_text}
    return send


def get_json(url: str, timeout: float = 10.0, api_key: str = ""):
    with urllib.request.urlopen(urllib.request.Request(url, headers=auth_headers(api_key)), timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))


def require_served_model(base_url: str, model: str, api_key: str = "", timeout: float = 10.0) -> list[str]:
    """Fail before evaluation unless vLLM is healthy and serves the requested alias."""
    base = base_url.rstrip("/")
    health_url = base[:-3] + "/health" if base.endswith("/v1") else base + "/health"
    request = urllib.request.Request(health_url, headers=auth_headers(api_key))
    with urllib.request.urlopen(request, timeout=timeout) as response:
        status = getattr(response, "status", 200)
        if not 200 <= status < 300:
            raise ValueError(f"vLLM health endpoint returned HTTP {status}: {health_url}")
    payload = get_json(f"{base}/models", timeout=timeout, api_key=api_key)
    entries = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(entries, list):
        raise ValueError(f"vLLM /models response is malformed: {base}/models")
    served = [entry.get("id") for entry in entries if isinstance(entry, dict) and isinstance(entry.get("id"), str)]
    if model not in served:
        raise ValueError(f"vLLM is healthy but requested alias {model!r} is unavailable; served aliases: {served}")
    return served


def rate(numerator, denominator):
    return round(numerator / denominator, 4) if denominator else None


def evaluate(rows: list[dict], send, model: str, schema: dict, high_risk_codes: list[str],
             variant: str = "production", max_laws: int = 0,
             chat_template_kwargs: dict | None = None) -> tuple[list[dict], dict]:
    predictions = []
    for line_no, row in enumerate(rows, start=1):
        prompt = trim_laws(row["prompt"], max_laws)  # 0이면 평가 JSONL의 prompt 그대로
        supplied = json.loads(prompt[-1]["content"])
        gold = json.loads(row["completion"][0]["content"])
        started = time.perf_counter()
        messages, request_schema = request_parts(prompt, schema, supplied["evidence"], variant)
        try:
            response = send(chat_request(model, messages, request_schema, chat_template_kwargs))
        except TimeoutError as exc:
            response = {"error": f"request timeout: {exc}", "rejected": "timeout"}
        except urllib.error.URLError as exc:
            reason = "timeout" if isinstance(getattr(exc, "reason", None), TimeoutError) else "connection_error"
            response = {"error": f"request connection error: {exc}", "rejected": reason}
        except (ConnectionError, OSError) as exc:
            response = {"error": f"request connection error: {exc}", "rejected": "connection_error"}
        seconds = time.perf_counter() - started
        if isinstance(response.get("recordedSeconds"), (int, float)):  # Agent 경로가 미리 잰 요청 시간(재채점용)
            seconds = response["recordedSeconds"]
        usage = response.get("usage") or {}
        input_tokens = usage.get("prompt_tokens")
        output_tokens = usage.get("completion_tokens")
        if "error" in response:  # network/HTTP request failure is a per-row MODEL_FAILED
            prediction, reason, raw = None, response.get("failureType", response.get("rejected", "http_error")), response["error"]
        else:
            prediction, reason = accept(response, supplied)
            raw = raw_content(response)
        if response.get("error"):
            response_category = reason
        elif prediction is not None:
            response_category = "valid_schema_response"
        elif raw is None:
            response_category = "missing_response_content"
        elif reason == "parse":
            response_category = "invalid_json"
        else:
            response_category = "invalid_response_schema"
        retrieved = {item["id"] for item in supplied["evidence"]}
        cited = set(prediction["evidenceIds"]) if prediction else set()
        gold_ids = set(gold["evidenceIds"])
        citable_evidence = [item for item in supplied["evidence"]
                            if item.get("kind") == "LAW" and item.get("reference") and item.get("id")]
        predictions.append({
            "example": line_no, "sentenceId": supplied["sentenceId"], "gold": gold, "prediction": prediction,
            "rejected": reason, "raw": raw, "responseCategory": response_category,
            "responseEnvelope": response,
            "failureType": "MODEL_FAILED" if reason in {"http_error", "timeout", "connection_error", "model_error"} else None,
            "seconds": round(seconds, 4),
            "inputTokens": input_tokens if isinstance(input_tokens, int) else None,
            "outputTokens": output_tokens if isinstance(output_tokens, int) else None,
            "modelCalls": 1,
            "detected": bool(prediction and prediction["decision"] == "UNSUITABLE"),
            "correctCode": bool(prediction and prediction["decision"] == "UNSUITABLE"
                                and prediction["violationCode"] == gold["violationCode"]),
            "goldEvidenceRetrieved": bool(retrieved & gold_ids),
            "goldEvidenceCited": bool(cited & gold_ids),
            "citableEvidenceIds": [item["id"] for item in citable_evidence],
            "citableEvidenceCodes": {item["id"]: item.get("allowedCodes", []) for item in citable_evidence},
        })
    positives = [p for p in predictions if p["gold"]["decision"] == "UNSUITABLE"]
    negatives = [p for p in predictions if p["gold"]["decision"] == "SUITABLE"]
    high_risk = [p for p in positives if p["gold"]["violationCode"] in high_risk_codes]
    with_evidence = [p for p in positives if p["gold"]["evidenceIds"]]
    invalid = sum(p["prediction"] is None for p in predictions)
    durations = sorted(p["seconds"] for p in predictions)
    rejections = {}
    for p in predictions:
        if p["rejected"]:
            rejections[p["rejected"]] = rejections.get(p["rejected"], 0) + 1
    metrics = {
        "samples": len(predictions), "positive_samples": len(positives), "negative_samples": len(negatives),
        "high_risk_samples": len(high_risk),
        "high_risk_missed": sum(not p["detected"] for p in high_risk) if high_risk else None,
        "high_risk_codes": high_risk_codes,
        "unsuitable_recall": rate(sum(p["detected"] for p in positives), len(positives)),
        "suitable_false_positive_rate": rate(sum(p["detected"] for p in negatives), len(negatives)),
        "violation_code_accuracy": rate(sum(p["correctCode"] for p in positives), len(positives)),
        "gold_evidence_retrieval_rate": rate(sum(p["goldEvidenceRetrieved"] for p in with_evidence), len(with_evidence)),
        "gold_evidence_citation_rate": rate(sum(p["goldEvidenceCited"] for p in with_evidence), len(with_evidence)),
        "invalid_outputs": invalid, "invalid_output_rate": rate(invalid, len(predictions)), "rejections": rejections,
        "model_failures": sum(p.get("failureType") == "MODEL_FAILED" for p in predictions),
        "request_p95_seconds": durations[math.ceil(0.95 * len(durations)) - 1] if durations else None,
        "request_mean_seconds": round(statistics.fmean(durations), 4) if durations else None,
        "request_p50_seconds": round(statistics.median(durations), 4) if durations else None,
        "input_tokens": sum(p["inputTokens"] or 0 for p in predictions),
        "output_tokens": sum(p["outputTokens"] or 0 for p in predictions),
        "model_calls": sum(p["modelCalls"] for p in predictions),
    }
    return predictions, metrics


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--dataset", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--model", required=True, help="vLLM의 served model 이름 또는 LoRA 모듈 이름")
    parser.add_argument("--base-url", default="http://127.0.0.1:8000/v1")
    parser.add_argument("--schema", type=Path, default=Path("prediction_schema.json"))
    parser.add_argument("--high-risk-codes", nargs="+", default=[])
    parser.add_argument("--variant", choices=VARIANTS, default="production",
                        help="실험용. evidence-first: 이유→근거→판정→코드 순서·근거 기준 갈래, -hint: 시스템 프롬프트 지시 추가")
    parser.add_argument("--max-laws", type=int, default=0,
                        help="실험용. 프롬프트의 법령 근거를 앞에서부터 이 개수만 남긴다 (0이면 그대로)")
    parser.add_argument("--chat-template-kwargs", type=json.loads, default=None,
                        help='기본 모델의 채팅 템플릿 옵션(JSON 객체). 예: Qwen3 생각 모드 끄기 \'{"enable_thinking": false}\'')
    args = parser.parse_args()
    if args.chat_template_kwargs is not None and not isinstance(args.chat_template_kwargs, dict):
        parser.error("--chat-template-kwargs는 JSON 객체입니다.")
    if args.out.exists():
        parser.error(f"Output already exists: {args.out}")
    dataset_bytes = args.dataset.read_bytes()
    rows = [json.loads(line) for line in dataset_bytes.decode("utf-8-sig").splitlines() if line.strip()]
    if not rows:
        parser.error("The dataset is empty.")
    schema = json.loads(args.schema.read_text(encoding="utf-8"))
    base_url = args.base_url.rstrip("/")
    # 서버를 키와 함께 띄웠으면(run.sh serve의 VLLM_API_KEY) 같은 키로 요청한다. 키는 기록하지 않는다
    api_key = os.environ.get("VLLM_API_KEY", "")
    try:
        served = [m["id"] for m in get_json(f"{base_url}/models", api_key=api_key)["data"]]
    except urllib.error.HTTPError as exc:
        if exc.code in (401, 403):
            parser.error(f"vLLM 서버가 인증을 거절했습니다(HTTP {exc.code}). VLLM_API_KEY를 서버를 띄울 때와 같은 값으로 설정하세요.")
        parser.error(f"vLLM 서버에 연결하지 못했습니다({base_url}): {exc}. 먼저: bash run.sh serve")
    except (OSError, KeyError, ValueError) as exc:
        parser.error(f"vLLM 서버에 연결하지 못했습니다({base_url}): {exc}. 먼저: bash run.sh serve")
    if args.model not in served:
        parser.error(f"서버에 '{args.model}' 모델이 없습니다. 제공 중: {served}")
    try:
        server_version = get_json(base_url.removesuffix("/v1") + "/version").get("version")
    except (OSError, ValueError, AttributeError):
        server_version = None
    if args.max_laws < 0:
        parser.error("--max-laws는 0 이상입니다.")
    predictions, metrics = evaluate(rows, http_sender(base_url, api_key=api_key), args.model, schema, args.high_risk_codes, args.variant,
                                    args.max_laws, args.chat_template_kwargs)
    args.out.mkdir(parents=True, exist_ok=False)
    (args.out / "predictions.jsonl").write_text(
        "".join(json.dumps(p, ensure_ascii=False) + "\n" for p in predictions), encoding="utf-8")
    (args.out / "metrics.json").write_text(json.dumps({
        "dataset": str(args.dataset), "dataset_sha256": hashlib.sha256(dataset_bytes).hexdigest(),
        "model": args.model, "served_models": served, "vllm_version": server_version, "base_url": base_url,
        "decoding": ("vllm json_schema, 요청별 후보·판정·코드·근거 조합으로 좁힘 (운영 judge_with_http와 같은 요청)"
                     if args.variant == "production" and not args.max_laws else
                     f"실험 변형 {args.variant}, 법령 후보 {args.max_laws or '전부'} (운영과 다른 요청)")
                    + (f", 채팅 템플릿 옵션 {json.dumps(args.chat_template_kwargs)} (운영 요청에도 같은 옵션 필요)"
                       if args.chat_template_kwargs else ""),
        "variant": args.variant, "max_laws": args.max_laws, "chat_template_kwargs": args.chat_template_kwargs,
        "auth": "Bearer (VLLM_API_KEY)" if api_key else None,
        "schema_sha256": hashlib.sha256(args.schema.read_bytes()).hexdigest(), "max_new_tokens": MAX_NEW_TOKENS,
        "metrics": metrics,
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(metrics, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
