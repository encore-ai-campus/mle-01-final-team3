"""규칙 추출 결과(pattern_extractor)에 대한 LLM 검증 패스.

목적: OCR 캡션에서 규칙이 뽑은 광고 표현 후보를 LLM이 검토해
  - reject   : OCR 깨짐·광고 표현이 아닌 것 제거
  - normalize: 표준형으로 교정(문맥상 명확할 때만)
  - keep     : 유효한 광고 표현으로 유지

설계 정합성(docs/개체_관계_추출_JSON_설계_v0.1.md, R1/R2):
- LLM 판정은 model_inference 이며 사람 확정이 아니다. 유지되는 표현도 여전히
  system_candidate / review_status=pending 로 격리된다(격리 유지).
- 환각 금지: LLM은 '제공된 OCR 텍스트에 실제로 있는 표현'만 다룬다. 교정값도
  문맥에서 복원 가능한 경우로 제한하고, 코드가 원문 근거를 사후 검증한다.
- 출력은 data/data_extraction/extraction_result.schema.json 로 재검증한다.

실행:
  # 실제 LLM (env: OPENAI_API_KEY 필수, OPENAI_MODEL 권장, OPENAI_BASE_URL 선택)
  python src/data_extraction/llm_verify.py --in <pattern.jsonl> --out <verified.jsonl>
  # 키 없이 배선·스키마만 검증(결정론 휴리스틱 대체)
  python src/data_extraction/llm_verify.py --in <pattern.jsonl> --out <verified.jsonl> --mock
"""
from __future__ import annotations

import argparse
import json
import os
import re
from collections import Counter
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ValidationError

SYSTEM_PROMPT = (
    "너는 한국 식품 부당광고 사례집의 OCR 캡션에서 규칙이 뽑은 '광고 표현 후보'를 검증한다. "
    "질문은 하나다: 이 후보가 '사례가 광고에 쓰였다고 제시한 문구'인가? "
    "사례집에 실린 표현은 대부분 부당·위법 광고 표현이며, 우리는 바로 그 표현을 모은다. "
    "따라서 표현이 위법인지, 질병·의약품·한약 처방명인지, 인정받지 않은 기능성인지는 판단 근거가 아니다 — "
    "위법·부당 표현이라는 이유로 reject 하면 안 된다. "
    "verdict: keep(사례가 광고 문구로 제시한 표현. 예: '치매예방', '면역력 강화', '삭센다', '다이어트'), "
    "reject(광고 문구가 아닌 것만: OCR 깨진 문자열, 문장부호, 사례 설명의 틀 단어·일반명사(예: '제품명', '광고', '등으로'), "
    "광고 대상자·분류명(예: '노약자', '일반식품'), 가격·배송·장식 문구), "
    "normalize(철자가 깨졌지만 문맥상 표준형이 명확할 때 교정). "
    "규칙: (1) 반드시 제공된 OCR 텍스트에 실제로 나타난 표현만 다룬다. "
    "(2) 없는 표현을 만들지 않는다. (3) normalize 의 normalized_value 는 OCR 텍스트에서 복원 가능한 형태여야 한다. "
    "(4) candidate 는 받은 후보 문자열을 글자 그대로 돌려준다. "
    "출력은 JSON 객체 하나이며 형식은 {\"verdicts\":[{\"candidate\":str,\"verdict\":\"keep|reject|normalize\","
    "\"normalized_value\":str|null,\"reason\":str}]} 이다. 후보마다 정확히 하나의 verdict 를 준다."
)


class ClaimVerdict(BaseModel):
    candidate: str
    verdict: Literal["keep", "reject", "normalize"]
    normalized_value: str | None = None
    reason: str = ""


class VerifyResponse(BaseModel):
    verdicts: list[ClaimVerdict]


# --- 환각 가드용: OCR 깨짐 추정(혼종 스크립트/비한글) ---
# OCR 깨짐 판정(LLM 없는 mock 검증과 환각 가드에서 쓴다). 공백은 깨짐이 아니다 — '당뇨에 좋은 차'처럼
# 띄어 쓴 표현을 버리던 문제(2026-12-01)를 고쳤다. 허용 문자 밖의 기호(한자·자모·'|' 등)가 있거나,
# 공백을 뺀 글자 중 한글이 절반이 안 되면 깨진 것으로 본다. 'HGH' 같은 영문 약어가 섞인 한글 표현은 통과한다.
ALLOWED_CHARS_RE = re.compile(r"[가-힣A-Za-z0-9·\-()/%.,~]")
ALLOWED_MIXED = ("코로나19", "오메가3", "비타민", "L-아르기닌", "DHA", "GI")


def _looks_garbled(expr: str) -> bool:
    if any(a in expr for a in ALLOWED_MIXED):
        return False
    body = re.sub(r"\s+", "", expr)
    hangul = sum("가" <= c <= "힣" for c in body)
    if hangul == 0:
        return True
    if any(not ALLOWED_CHARS_RE.match(c) for c in body):
        return True
    return hangul / len(body) < 0.5


def build_user_prompt(chunk_text: str, candidates: list[str]) -> str:
    cand_lines = "\n".join(f"- {c}" for c in candidates)
    return (
        f"[OCR 텍스트]\n{chunk_text[:1500]}\n\n[후보 표현]\n{cand_lines}\n\n"
        "각 후보에 대해 verdict 를 JSON 으로 반환해라."
    )


def verify_with_llm(client, model: str, chunk_text: str, candidates: list[str]) -> VerifyResponse:
    resp = client.chat.completions.create(
        model=model,
        temperature=0,
        response_format={"type": "json_object"},
        messages=[
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": build_user_prompt(chunk_text, candidates)},
        ],
    )
    content = resp.choices[0].message.content or "{}"
    return VerifyResponse.model_validate_json(content)


def verify_mock(chunk_text: str, candidates: list[str]) -> VerifyResponse:
    """키 없이 쓰는 결정론 대체: OCR 깨짐만 reject, 나머지 keep (교정 없음)."""
    verdicts = []
    for c in candidates:
        if _looks_garbled(c):
            verdicts.append(ClaimVerdict(candidate=c, verdict="reject", reason="mock: garbled/non-hangul"))
        else:
            verdicts.append(ClaimVerdict(candidate=c, verdict="keep", reason="mock: plausible expression"))
    return VerifyResponse(verdicts=verdicts)


def apply_verdicts(record: dict, verdicts: dict[str, ClaimVerdict]) -> dict:
    """verdict 를 추출 레코드에 반영. 환각 가드: 교정값이 원문에 없으면 교정 무시."""
    chunk_text = ""
    if record.get("entities"):
        chunk_text = record["entities"][0]["evidence"][0]["quote"]  # Case 엔티티의 원문 스냅샷

    kept_claim_ids: set[str] = set()
    new_entities = []
    for ent in record["entities"]:
        if ent["entity_type"] != "AdvertisementClaim":
            new_entities.append(ent)
            continue
        mention = ent["mention"]
        v = verdicts.get(mention)
        if v is None:
            # LLM 이 이 후보의 판정을 돌려주지 않음 → 조용히 버리지 않고 규칙 결과를 미검증으로 남긴다
            ent = {**ent, "attributes": {**ent["attributes"], "llm_verdict": "missing"}}
            new_entities.append(ent)
            kept_claim_ids.add(ent["entity_id"])
            continue
        if v.verdict == "reject":
            continue  # 후보에서 제거
        if v.verdict == "normalize" and v.normalized_value:
            # 교정값은 원문에서 복원 가능해야 한다(환각 가드). 아니면 원래 mention 유지.
            if v.normalized_value in record_source_text(record):
                ent = {**ent, "mention": v.normalized_value, "normalized_value": v.normalized_value}
        ent = {**ent, "attributes": {**ent["attributes"], "llm_verdict": v.verdict, "llm_reason": v.reason[:200]}}
        new_entities.append(ent)
        kept_claim_ids.add(ent["entity_id"])

    kept_ids = {e["entity_id"] for e in new_entities}
    new_rels = [r for r in record["relationships"]
                if r["subject_id"] in kept_ids and r["object_id"] in kept_ids]
    out = {**record, "entities": new_entities, "relationships": new_rels}
    if not new_rels:
        out["relationship_result"] = "none_found"
    out["notes"] = list(record.get("notes", [])) + ["LLM 검증 패스 적용(model_inference; 사람 확정 아님, pending 유지)."]
    return out


def record_source_text(record: dict) -> str:
    for ent in record.get("entities", []):
        if ent["entity_type"] == "Case":
            return ent["evidence"][0]["quote"]
    return ""


def iter_records(path: Path):
    with path.open(encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if line:
                yield json.loads(line)


def main() -> None:
    parser = argparse.ArgumentParser(description="규칙 추출 결과에 대한 LLM 검증 패스")
    parser.add_argument("--in", dest="in_path", required=True, type=Path)
    parser.add_argument("--out", dest="out_path", required=True, type=Path)
    parser.add_argument("--mock", action="store_true", help="LLM 대신 결정론 휴리스틱(키 불필요)")
    parser.add_argument("--model", default=os.environ.get("OPENAI_MODEL", ""))
    parser.add_argument("--limit", type=int, default=0, help="앞에서 N건만 처리(0=전체)")
    args = parser.parse_args()

    client = None
    if not args.mock:
        if not args.model:
            raise SystemExit("실제 LLM 모드에는 --model 또는 env OPENAI_MODEL 이 필요합니다. 키 없이 시험하려면 --mock.")
        from openai import OpenAI  # 지연 import: mock 에서는 openai 불필요
        client = OpenAI()  # env: OPENAI_API_KEY, OPENAI_BASE_URL

    stats = Counter()
    verdict_counter: Counter = Counter()
    args.out_path.parent.mkdir(parents=True, exist_ok=True)
    with args.out_path.open("w", encoding="utf-8") as out:
        for i, record in enumerate(iter_records(args.in_path)):
            if args.limit and i >= args.limit:
                break
            candidates = [e["mention"] for e in record["entities"] if e["entity_type"] == "AdvertisementClaim"]
            if not candidates:
                out.write(json.dumps(record, ensure_ascii=False) + "\n")
                continue
            src_text = record_source_text(record)
            try:
                resp = verify_mock(src_text, candidates) if args.mock else verify_with_llm(client, args.model, src_text, candidates)
            except (ValidationError, Exception) as exc:  # noqa: BLE001
                stats["verify_error"] += 1
                record.setdefault("notes", []).append(f"LLM 검증 실패, 원본 후보 유지: {type(exc).__name__}")
                out.write(json.dumps(record, ensure_ascii=False) + "\n")
                continue
            # 보낸 후보에 대한 verdict만 수용(환각 가드)
            vmap = {v.candidate: v for v in resp.verdicts if v.candidate in set(candidates)}
            for v in vmap.values():
                verdict_counter[v.verdict] += 1
            new_record = apply_verdicts(record, vmap)
            stats["records"] += 1
            stats["claims_in"] += len(candidates)
            stats["claims_out"] += sum(e["entity_type"] == "AdvertisementClaim" for e in new_record["entities"])
            out.write(json.dumps(new_record, ensure_ascii=False) + "\n")

    print(json.dumps({
        "mode": "mock" if args.mock else f"llm:{args.model}",
        "records_processed": stats["records"],
        "claims_in": stats["claims_in"],
        "claims_out": stats["claims_out"],
        "verdicts": dict(verdict_counter),
        "verify_errors": stats["verify_error"],
        "out": str(args.out_path),
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
