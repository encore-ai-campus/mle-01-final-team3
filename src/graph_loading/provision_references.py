"""조항 간 인용 관계 REFERENCES를 법령 청크 원문에서 규칙으로 만들고 Neo4j에 적재한다.

배경: 시행령 별표 1 제4호 다목·라목은 "제2조 각 호의 사항을 …"처럼 같은 시행령의 제2조를 가리킨다.
검색이 4-다를 찾아도 제2조가 따라오지 않았다(docs/experiments/search_first_stage_diagnosis_2026-12-06.md §9).

규칙 (LLM 없음)
- 대상: 법령 범위 문서(출처 경로 data/data_parsing/law/)의 청크.
- 패턴: "제N조(의M) 각 호" — 같은 문서 안 인용만. 바로 앞에 「법령명」이나 "법 "이 있으면 다른 법 인용이라 버린다.
- 목적지: 같은 문서에서 출처 위치(source_span)가 "제N조(의M) 제K호"인 호 청크 전부(목 청크 제외).
  호 청크가 없으면 만들지 않는다. 자기 자신은 가리키지 않는다.
- 관계: (LegalProvision {provision_id: 인용한 청크})-[:REFERENCES {citation, rule_version}]->(LegalProvision {호 청크})
  노드 키는 extraction_loader와 같은 provision_id(= 청크 ID). 없는 노드는 만들되 속성은 ON CREATE로만 쓴다.
  두 조항은 기존 LegalDocument에 PART_OF로 연결한다.

사용:
  python -m src.graph_loading.provision_references --dry-run
  python -m src.graph_loading.provision_references --target local --database core
"""
from __future__ import annotations

import argparse
from collections import defaultdict
import json
import re
from pathlib import Path
from typing import Iterable

from src.data_chunking import chunk_store as CS

RULE_VERSION = "provision-references-v1"
LOAD_SOURCE = "provision_references"
_LAW_FOLDER = "data/data_parsing/law/"
_EACH_ITEM = re.compile(r"제\s*(\d+)\s*조(?:\s*의\s*(\d+))?\s*각\s*호")
_OTHER_LAW = re.compile(r"(?:」|법)\s*$")
_ITEM_SPAN = re.compile(r"^제(\d+)조(?:의(\d+))?\s*제(\d+)호$")


def _article(number: str, sub: str | None) -> str:
    return f"{number}의{sub}" if sub else number


def extract_references(chunks: Iterable[dict]) -> list[dict]:
    """청크 목록 → [{origin, target, citation, document_id}] (같은 문서 '제N조 각 호' 인용만)."""
    chunks = [c for c in chunks if (c.get("source_path") or "").replace("\\", "/").startswith(_LAW_FOLDER)]
    items: dict[tuple[str, str], list[str]] = defaultdict(list)
    for c in chunks:
        match = _ITEM_SPAN.match((c.get("source_span") or "").strip())
        if match:
            items[(c["document_id"], _article(match.group(1), match.group(2)))].append(c["chunk_id"])
    out, seen = [], set()
    for c in chunks:
        text = c.get("text") or ""
        for match in _EACH_ITEM.finditer(text):
            if _OTHER_LAW.search(text[max(0, match.start() - 3):match.start()]):
                continue
            article = _article(match.group(1), match.group(2))
            for target in sorted(items.get((c["document_id"], article), [])):
                if target != c["chunk_id"] and (c["chunk_id"], target) not in seen:
                    seen.add((c["chunk_id"], target))
                    out.append({"origin": c["chunk_id"], "target": target, "document_id": c["document_id"],
                                "citation": f"제{article}조 각 호"})
    return out


LOAD_QUERY = """
UNWIND $rows AS row
MATCH (ld:LegalDocument {source_id: row.document_id})
MERGE (a:LegalProvision {provision_id: row.origin})
  ON CREATE SET a.source_chunk_id = row.origin, a.document_id = row.document_id,
                a.source_document_id = row.document_id, a.load_source = $load_source
MERGE (b:LegalProvision {provision_id: row.target})
  ON CREATE SET b.source_chunk_id = row.target, b.document_id = row.document_id,
                b.source_document_id = row.document_id, b.load_source = $load_source
MERGE (a)-[:PART_OF]->(ld)
MERGE (b)-[:PART_OF]->(ld)
MERGE (a)-[r:REFERENCES]->(b)
SET r.citation = row.citation, r.rule_version = $rule_version, r.load_source = $load_source
RETURN count(r) AS c
"""


def load(rows: list[dict], session) -> int:
    written = session.run(LOAD_QUERY, rows=rows, rule_version=RULE_VERSION, load_source=LOAD_SOURCE).single()["c"]
    if written != len(rows):
        raise ValueError(f"missing LegalDocument or skipped reference rows: {written}/{len(rows)}")
    return written


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--chunks", type=Path, default=CS.TEXT_PATH)
    p.add_argument("--target", choices=["local", "aura"], default="local")
    p.add_argument("--database", help="기본: 대상의 .env 데이터베이스")
    p.add_argument("--dry-run", action="store_true", help="적재하지 않고 추출 결과만 출력")
    a = p.parse_args(argv)
    with a.chunks.open(encoding="utf-8") as fh:
        rows = extract_references(json.loads(line) for line in fh)
    summary = {"ruleVersion": RULE_VERSION, "references": len(rows),
               "origins": sorted({r["origin"] for r in rows}), "targets": sorted({r["target"] for r in rows})}
    if not a.dry_run:
        from src.graph_loading.extraction_loader import connect
        driver, default_db = connect(a.target)
        with driver, driver.session(database=a.database or default_db) as session:
            summary["loaded"] = session.execute_write(lambda tx: load(rows, tx))
            summary["database"] = a.database or default_db
            summary["target"] = a.target
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
