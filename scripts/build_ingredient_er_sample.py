"""실제 건강기능식품 제품 청크 앞 300건을 규칙 추출해 원료 ER 입력을 재현한다."""

import argparse
from hashlib import sha256
import json
from pathlib import Path

from src.data_chunking import chunk_store
from src.data_extraction import structured_mapper

PRODUCT_DOCUMENT = "DOC-6A72EB6512"


def build(output: Path, limit: int = 300) -> dict:
    if limit < 1:
        raise ValueError("limit must be positive")
    output.parent.mkdir(parents=True, exist_ok=True)
    count = 0
    with output.open("w", encoding="utf-8") as handle:
        for chunk in chunk_store.iter_chunks(document_id=PRODUCT_DOCUMENT, limit=limit):
            record = structured_mapper.extract(chunk)
            if record:
                handle.write(json.dumps(record, ensure_ascii=False) + "\n")
                count += 1
    return {"document_id": PRODUCT_DOCUMENT, "requested_chunks": limit, "records": count,
            "sha256": sha256(output.read_bytes()).hexdigest(), "output": str(output)}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--limit", type=int, default=300)
    args = parser.parse_args()
    print(json.dumps(build(args.output, args.limit), ensure_ascii=False))


if __name__ == "__main__":
    main()
