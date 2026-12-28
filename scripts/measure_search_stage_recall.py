"""저장된 검색 결과로 '거르기 전후'의 정답 근거 포함률과 위반 코드 일치율을 계산한다 (서버·API 호출 없음).

입력은 한 줄에 한 광고인 JSONL이다: {"id", "<조건>": {"search": 판정 입력(FixedSearchResult, snake_case)}}.
정답 청크 ID와 정답 위반 코드는 평가셋 파일에서 읽는다.

사용 예:
  uv run python scripts/measure_search_stage_recall.py `
    --results tmp/experiments/search_options_20261228/all129.jsonl --condition off

판정 조항은 전부 순위를 매기므로 '후보에 있음'은 거의 항상 100%다. 그래서 후보 순위도 함께 보여 준다.

위반 코드 일치율은 최종 결과에 정답 위반 코드를 고를 수 있는 법령(allowed_codes)이 하나라도 있는 광고의 비율이다.
판정 모델은 인용한 법령의 allowed_codes 안에서만 코드를 고르므로, 없으면 정답 코드를 맞힐 수 없다.
"""
import argparse
import json
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EVAL = ROOT / "data" / "data_evaluation"


def rows(path: Path):
    with path.open(encoding="utf-8-sig") as handle:
        for line in handle:
            if line.strip():
                yield json.loads(line)


def gold_answers() -> dict[str, tuple[list[str], str]]:
    """광고 ID → (정답 청크 ID, 정답 위반 코드). 위반 광고의 검색 골든셋과 새 문구 51건만 읽는다."""
    gold = {}
    for row in rows(EVAL / "ragas_input_runtime_v1.jsonl"):
        meta = row["metadata"]
        if row.get("reference_contexts"):
            gold[meta["source_case_id"]] = (meta["relevant_chunk_ids"], meta["violation_type_code"])
    for row in rows(EVAL / "search_eval_new_51_v3.jsonl"):
        if row.get("case_id"):
            gold[row["case_id"]] = ([item["chunk_id"] for item in row["answer"]["relevant_chunk_texts"]],
                                    row["violation_type_code"])
    return gold


def measure(search: dict, wanted: list[str]) -> list[dict]:
    """정답 청크마다 최종 순위, 후보 여부, 탈락 단계·사유·후보 순위."""
    final = [item["chunk_id"] for item in search["results"]]
    rejected = {}
    for item in (search.get("candidate_audit") or {}).get("rejectedCandidates", []):
        rejected.setdefault(item["chunkId"], []).append(item)
    out = []
    for chunk_id in wanted:
        drops = rejected.get(chunk_id, [])
        ranks = [item["rank"] for item in drops if item.get("rank")]
        kept = chunk_id in final
        out.append({"chunkId": chunk_id, "finalRank": final.index(chunk_id) + 1 if kept else None,
                    "candidate": kept or bool(drops),
                    "dropped": None if kept else sorted({f"{d['stage']}/{d['reasonCode']}" for d in drops}),
                    "candidateRank": None if kept or not ranks else min(ranks)})
    return out


def code_rank(search: dict, code: str) -> int | None:
    """정답 위반 코드를 고를 수 있는 근거의 가장 앞 순위. 없으면 None."""
    return next((rank for rank, item in enumerate(search["results"], 1)
                 if code in (item.get("allowed_codes") or [])), None)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--results", type=Path, required=True)
    parser.add_argument("--condition", default="off")
    args = parser.parse_args()
    gold, totals, missed, missed_codes, truncated = gold_answers(), {}, [], [], 0
    for row in rows(args.results):
        if row["id"] not in gold:
            continue
        name = "new51" if row["id"].startswith("AG-V2-") else "ad78"
        search = row[args.condition]["search"]
        truncated += bool((search.get("candidate_audit") or {}).get("truncated"))
        count = totals.setdefault(name, Counter())
        wanted, code = gold[row["id"]]
        found = measure(search, wanted)
        rank = code_rank(search, code)
        count["ads"] += 1
        count["ads_all_found"] += all(item["finalRank"] for item in found)
        count["code"] += rank is not None
        count["code_at_5"] += (rank or 99) <= 5
        count["code_at_1"] += rank == 1
        if rank is None:
            missed_codes.append((row["id"], code))
        for item in found:
            count["gold"] += 1
            count["candidate"] += item["candidate"]
            count["final"] += item["finalRank"] is not None
            count["final_at_5"] += (item["finalRank"] or 99) <= 5
            if item["finalRank"] is None:
                missed.append((row["id"], item))
    for name, count in totals.items():
        total = count["gold"]
        print(f"{name}: 광고 {count['ads']}건, 정답 근거 {total}개")
        print(f"  거르기 전(후보에 있음) {count['candidate']}/{total} = {count['candidate'] / total:.3f}")
        print(f"  거르기 후(최종 결과)   {count['final']}/{total} = {count['final'] / total:.3f}")
        print(f"  최종 5위 안            {count['final_at_5']}/{total} = {count['final_at_5'] / total:.3f}")
        print(f"  정답을 모두 찾은 광고  {count['ads_all_found']}/{count['ads']}")
        print(f"  위반 코드 일치율       {count['code']}/{count['ads']} = {count['code'] / count['ads']:.3f}"
              f" (5위 안 {count['code_at_5']}, 1위 {count['code_at_1']})")
    print(f"탈락 기록이 잘린 광고 {truncated}건")
    for case_id, item in missed:
        print(f"  놓침 {case_id} {item['chunkId']} 후보 순위 {item['candidateRank']} 단계 {item['dropped']}")
    for case_id, code in missed_codes:
        print(f"  정답 코드 없음 {case_id} {code}")


if __name__ == "__main__":
    main()
