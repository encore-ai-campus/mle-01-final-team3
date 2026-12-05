"""원료 ER 결과를 가린 층화 표본과 출처 기반 후보 목록을 만든다.

후보 검색은 매핑 알고리즘의 match() 결과를 사용하지 않는다. AI와 사람은 별도
매핑 보고서의 status/rule/masters를 보지 않고 원천·마스터 출처로 판정한다.
"""

import argparse
from collections import Counter, defaultdict
from hashlib import sha256
import json
from pathlib import Path
import random
import re
import unicodedata

from src.graph_loading.ingredient_mapping import MasterIndex


DEFAULT_QUOTAS = {"recognition_no": 11, "outer_name": 4, "exact_name": 30,
                  "base_name": 45, "ambiguous": 40, "unmatched": 70}


def stratum(row: dict) -> str:
    return row["rule"] if row["status"] == "matched" else row["status"]


def select_rows(rows: list[dict], quotas: dict[str, int], *, seed: int) -> tuple[list[dict], dict[str, int]]:
    pools = defaultdict(list)
    for row in rows:
        pools[stratum(row)].append(row)
    rng = random.Random(seed)
    selected = []
    counts = {}
    for group, quota in quotas.items():
        pool = sorted(pools[group], key=lambda r: r["ingredient_occurrence_id"])
        if len(pool) < quota:
            raise ValueError(f"{group}: requested {quota}, available {len(pool)}")
        chosen = rng.sample(pool, quota)
        selected.extend(chosen)
        counts[group] = len(chosen)
    rng.shuffle(selected)
    return selected, counts


def review_case(row: dict, case_id: str, candidates: list[dict], product_name: str | None) -> dict:
    """로더가 고른 정답·규칙·상태를 제외하고 검토자가 볼 사실만 반환한다."""
    return {
        "case_id": case_id,
        "ingredient_occurrence_id": row["ingredient_occurrence_id"],
        "product_name": product_name,
        "raw_name": row["raw_name"],
        "ingredient_role": row.get("ingredient_role"),
        "product_chunk_id": row["product_chunk_id"],
        "candidate_masters": candidates,
        "candidate_list_complete": False,
        "ai_draft": {"decision": None, "master_id": None, "reason": None,
                     "evidence_chunk_ids": [], "confidence": None},
        "human_review": {"decision": None, "master_id": None, "reviewer": None,
                         "reviewed_at": None, "reason": None, "evidence_chunk_ids": []},
    }


def search_key(value: str | None) -> str:
    return "".join(c for c in unicodedata.normalize("NFKC", value or "").casefold() if c.isalnum())


def grams(value: str) -> set[str]:
    return {value[i:i + 2] for i in range(len(value) - 1)} if len(value) > 1 else ({value} if value else set())


class CandidateSearch:
    """넓은 문자 2-gram 후보 검색. 매핑 상태·선택된 마스터는 읽지 않는다."""

    def __init__(self, index: MasterIndex):
        self.index = index
        self.terms = defaultdict(set)
        self.postings = defaultdict(set)
        for table in (index.by_name, index.by_alias):
            for term, ids in table.items():
                key = search_key(term)
                if not key:
                    continue
                for mid in ids:
                    self.terms[mid].add(key)
                    for gram in grams(key):
                        self.postings[gram].add(mid)

    def candidates(self, raw_name: str, *, limit: int = 8) -> list[dict]:
        variants = {search_key(raw_name), search_key((raw_name or "").split("(", 1)[0])}
        variants.discard("")
        ids = set()
        for variant in variants:
            for gram in grams(variant):
                ids.update(self.postings[gram])
        recognition = re.search(r"(?:제\s*)?(\d{4})\s*-\s*(\d+)\s*호?", raw_name or "")
        recog_id = self.index.by_recog.get(f"{recognition.group(1)}-{int(recognition.group(2))}") if recognition else None
        if recog_id:
            ids.add(recog_id)

        def similarity(mid: str) -> float:
            if mid == recog_id:
                return 2.0
            return max((len(grams(variant) & grams(term)) / len(grams(variant) | grams(term))
                        for variant in variants for term in self.terms[mid]
                        if grams(variant) | grams(term)), default=0.0)

        ranked = sorted(ids, key=lambda mid: (-similarity(mid), mid))[:limit]
        # 정렬 점수가 AI 판정의 근거로 보이지 않도록 표시 순서를 고정 난수로 섞는다.
        rng = random.Random(int(sha256((raw_name or "").encode("utf-8")).hexdigest()[:16], 16))
        rng.shuffle(ranked)
        out = []
        for mid in ranked:
            master = self.index.masters[mid]
            fields = json.loads(master.chunk["text"])
            out.append({"ingredient_id": mid, "name": master.name, "kind": master.kind,
                        "recognition_no": master.recognition_no,
                        "source_document_id": master.chunk["document_id"],
                        "source_chunk_id": master.chunk["chunk_id"],
                        "source_names": {key: fields[key] for key in
                                         ("RPRSNT_RAWMTRL_NM", "RAWMTRL_NCKNM", "RAWMTRL_NM", "APLC_RAWMTRL_NM")
                                         if fields.get(key)}})
        return out


def build(report: Path, product_input: Path, output: Path, manifest: Path,
          *, quotas: dict[str, int] = DEFAULT_QUOTAS, seed: int = 20261204) -> dict:
    report_bytes = report.read_bytes()
    product_bytes = product_input.read_bytes()
    rows = [json.loads(line) for line in report_bytes.decode("utf-8").splitlines()]
    selected, sampled = select_rows(rows, quotas, seed=seed)
    products = {}
    for line in product_bytes.decode("utf-8").splitlines():
        record = json.loads(line)
        products[record["source"]["chunk_id"]] = next(
            (e.get("mention") for e in record.get("entities", []) if e.get("entity_type") == "Product"), None)
    search = CandidateSearch(MasterIndex.build())
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("w", encoding="utf-8") as handle:
        for number, row in enumerate(selected, 1):
            case = review_case(row, f"ER{number:04d}", search.candidates(row["raw_name"]),
                               products.get(row["product_chunk_id"]))
            handle.write(json.dumps(case, ensure_ascii=False) + "\n")
    summary = {"version": 1, "seed": seed, "population": len(rows), "sampled": len(selected),
               "population_by_stratum": dict(sorted(Counter(stratum(row) for row in rows).items())),
               "sampled_by_stratum": sampled,
               "source_report_sha256": sha256(report_bytes).hexdigest(),
               "product_input_sha256": sha256(product_bytes).hexdigest(),
               "review_file_sha256": sha256(output.read_bytes()).hexdigest(),
               "candidate_method": "character_2gram_top8_plus_recognition; no resolver output",
               "decision_values": ["MATCH", "NO_MATCH", "UNRESOLVED"],
               "note": "표본 층화 기준은 이 매니페스트에만 기록한다. 개별 로더 판정은 검토 파일에 포함하지 않는다."}
    manifest.parent.mkdir(parents=True, exist_ok=True)
    manifest.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--product-input", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--seed", type=int, default=20261204)
    args = parser.parse_args()
    print(json.dumps(build(args.report, args.product_input, args.output, args.manifest, seed=args.seed),
                     ensure_ascii=False))


if __name__ == "__main__":
    main()
