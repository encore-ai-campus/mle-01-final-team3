"""Make a reproducible first-pass review of the saved CQ candidate worklist.

This script only reads exported files and chunk JSONL; it never connects to Neo4j.
"""

import csv
import json
import re
from collections import Counter, defaultdict
from pathlib import Path

from src.data_chunking import chunk_store


ROOT = Path(__file__).resolve().parents[1]
INPUT = ROOT / "docs/evidence/cq_aura_review_2026-12-14/candidate_relationships.csv"
OUTPUT = ROOT / "docs/evidence/cq_aura_review_2026-12-14/ai_first_pass.csv"


ITEM_HEAD_RE = re.compile(r"(?m)^\s*\d+\.\s*\S+광고\s*:")


def compact(value: str) -> str:
    return "".join(value.split()).casefold()


def marker(target: str) -> str:
    if target == "법8-1-1":
        return "1. 질병의 예방"
    if target == "법8-1-4":
        return "4. 거짓"
    if target == "법8-1-5":
        return "5. 소비자를 기만"
    if target == "법8-1-2":
        return "제8조제1항제2호"
    if target == "건강기능식품 오인 (별표1 3호)":
        return "제8조제1항제3호"
    if target == "신체 기능·작용·효과·효능 표현 (별표1 4-라)":
        return "[별표 1] 4. 거짓·과장된 광고 라."
    raise ValueError(f"Unexpected violation target: {target}")


def main() -> None:
    with INPUT.open(encoding="utf-8-sig", newline="") as fh:
        rows = list(csv.DictReader(fh))
    wanted = {row["chunk_id"] for row in rows}
    paths = [chunk_store.TEXT_PATH]
    paths.extend(path for path in chunk_store.record_paths()
                 if path.stem in {cid.split(":", 1)[0] for cid in wanted})
    chunks = {}
    for path in paths:
        with path.open(encoding="utf-8") as fh:
            for line in fh:
                chunk = json.loads(line)
                if chunk.get("chunk_id") in wanted:
                    chunks[chunk["chunk_id"]] = chunk["text"]
    by_chunk = defaultdict(set)
    for row in rows:
        if row["cq_group"] in {"risk", "case"}:
            by_chunk[row["chunk_id"]].add(row["target_text"])

    output = []
    for row in rows:
        chunk = chunks[row["chunk_id"]]
        source, target = row["source_text"], row["target_text"]
        quote_contains_source = source in row["quote"]
        chunk_contains_source = source in chunk
        if row["cq_group"] == "mapping":
            if source == target and chunk_contains_source:
                decision, basis = "SOURCE_SUPPORTED", "원천 원료명과 표준 원료명 동일"
            elif row["evidence_type"] == "recognition_no":
                no = row["target_key"].rsplit(":", 1)[-1]
                ok = no in source and chunk_contains_source
                decision = "SOURCE_SUPPORTED" if ok else "HOLD"
                basis = f"인정번호 {no}가 원천 원료명 및 표준 원료 키에 일치" if ok else "인정번호 재검토 필요"
            elif row["evidence_type"] == "base_name":
                base = re.sub(r"\(고시형\)$", "", source).strip()
                ok = compact(base) == compact(target) and chunk_contains_source
                decision = "SOURCE_SUPPORTED" if ok else "HOLD"
                basis = "고시형 표기 제거 후 원료명 일치" if ok else "기본 원료명 재검토 필요"
            elif row["evidence_type"] == "outer_name":
                ok = compact(source.split("(", 1)[0]) == compact(target) and chunk_contains_source
                decision = "SOURCE_SUPPORTED" if ok else "HOLD"
                basis = "괄호 앞 원료명 일치; 괄호 속 조성은 별도" if ok else "괄호 밖 원료명 재검토 필요"
            else:
                decision, basis = "HOLD", "지원되지 않는 매핑 방식"
            rule_present = ""
        else:
            rule_present = marker(target) in chunk
            if row["cq_group"] == "risk" and not chunk_contains_source:
                decision, basis = "HOLD", "광고 문구가 지정 청크에 없음"
            elif not rule_present:
                decision, basis = "HOLD", "대상 위반 근거가 지정 청크에 없음"
            elif len(by_chunk[row["chunk_id"]]) > 1 and row["cq_group"] == "case":
                decision = "SOURCE_SUPPORTED"
                basis = "사례 청크에 대상 위반 근거가 기재됨(복수 근거 중 하나)"
            elif len(by_chunk[row["chunk_id"]]) > 1 and len(ITEM_HEAD_RE.findall(chunk)) == 1:
                decision = "SOURCE_SUPPORTED_ITEM_LEVEL"
                basis = "청크의 단일 광고 항목에 문구 목록과 복수 위반 근거가 함께 기재됨; 근거는 항목 전체에 적용되며 문구별 배분은 원문에 없음"
            elif len(by_chunk[row["chunk_id"]]) > 1:
                decision = "HOLD_GROUP_ASSIGNMENT"
                basis = "복수 광고 항목과 복수 위반 근거가 섞여 개별 문구별 적용은 단정 불가"
            else:
                decision = "SOURCE_SUPPORTED"
                basis = "동일 원문 청크에 문구·단일 위반 유형이 함께 기재됨" if row["cq_group"] == "risk" else "사례 청크에 단일 위반 유형이 기재됨"
        output.append({
            "cq_group": row["cq_group"], "rel_key": row["rel_key"],
            "source_text": source, "target_text": target, "chunk_id": row["chunk_id"],
            "ai_decision": decision, "ai_basis": basis,
            "source_in_saved_quote": quote_contains_source if row["cq_group"] == "risk" else "",
            "source_in_full_chunk": chunk_contains_source if row["cq_group"] != "case" else "",
            "rule_marker_in_full_chunk": rule_present,
            "aura_change_required": "NO" if decision.startswith("SOURCE_SUPPORTED") else "UNDETERMINED",
        })
    if len(output) != 133 or len({r["rel_key"] for r in output}) != len(output):
        raise ValueError("Candidate inventory changed unexpectedly")
    with OUTPUT.open("w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=output[0].keys())
        writer.writeheader()
        writer.writerows(output)
    print(json.dumps({"rows": len(output), "decisions": dict(Counter(r["ai_decision"] for r in output)),
                      "output": str(OUTPUT)}, ensure_ascii=False))


if __name__ == "__main__":
    main()
