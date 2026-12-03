"""안내서 1~8호 문구의 호간 유사도 95분위수로 예시 임계값을 정한다."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np

from src.data_chunking import chunk_store as CS
from src.retrieval.annex_examples import extract
from src.retrieval.embedder import SentenceTransformerEmbedder


def calibrate(by_item: dict[int, list[dict]], embedder) -> dict:
    rows = [(item, p["phrase"]) for item, phrases in sorted(by_item.items()) if item <= 8 for p in phrases]
    vectors = embedder.encode_documents([phrase for _, phrase in rows])
    similarity = vectors @ vectors.T
    same, other = [], []
    for i, (item, _) in enumerate(rows):
        same_values = [float(similarity[i, j]) for j, (other_item, _) in enumerate(rows)
                       if j != i and other_item == item]
        other_values = [float(similarity[i, j]) for j, (other_item, _) in enumerate(rows)
                        if other_item != item]
        if same_values:
            same.append(max(same_values))
        if other_values:
            other.append(max(other_values))
    threshold = float(np.percentile(other, 95))
    median = float(np.median(same))
    return {"phrase_count": len(rows), "same_item_count": len(same), "other_item_count": len(other),
            "same_item_median": median, "other_item_p95": threshold,
            "usable": median >= threshold}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=Path("tmp/annex1_recall/example_threshold.json"))
    args = parser.parse_args(argv)
    chunks = [json.loads(line) for line in CS.TEXT_PATH.open(encoding="utf-8")]
    by_item, _, _ = extract(chunks)
    result = calibrate(by_item, SentenceTransformerEmbedder())
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result["usable"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
