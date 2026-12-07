"""별표1 위반 유형 시드: 25개 코드, 법 조항 + 별표1 세부 근거, 키가 추출·적재 코드와 같은지."""
import importlib.util
from pathlib import Path

from src.data_extraction import legal_parser as L

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("seed", ROOT / "scripts" / "load_violation_type_seed_to_neo4j.py")
SEED = importlib.util.module_from_spec(spec)
spec.loader.exec_module(SEED)


def test_seed_rows_cover_all_codes_with_both_basis_levels():
    rows, docs, rule_version = SEED.build()
    assert rule_version == L.violation_rule_version()          # 추출 결과·평가 샘플과 같은 키
    # 2026-12-06: 백엔드 VIOLATION_CODES에 추가된 2-나·4-다·5-가·5-마·5-바·5-사 포함 31개
    assert len(rows) == 31 and {d["source_id"] for d in docs} == {SEED.LAW_DOC, SEED.DECREE_DOC}
    by_code = {r["violation"]["code"]: r for r in rows}
    for code, r in by_code.items():
        levels = {b["basis_level"]: b["provision"] for b in r["bases"]}
        item = r["violation"]["law_item"]
        assert levels["법 조항"]["provision_id"] == f"7d237411cc7cb62e:A008:P001:I{item:03d}"
        if item <= 8:
            annex = levels["시행령 별표1 세부"]
            assert annex["provision_id"].startswith("426e03491e10c123:B001:R")
            assert (annex["annex_item"], annex["annex_subitem"]) == (str(item), r["violation"]["mok"])
        else:
            assert "시행령 별표1 세부" not in levels                # 9·10호는 별표1 에 없다
    assert by_code["3"]["bases"][1]["provision"]["label"] == "시행령 별표1 제3호"
    assert by_code["4-다"]["bases"][1]["provision"]["provision_id"] == "426e03491e10c123:B001:R020"
    assert by_code["5-아"]["bases"][1]["provision"]["label"] == "시행령 별표1 제5호아목"
    assert sum(len(r["bases"]) for r in rows) == 60


def test_backend_code_flag_matches_backend_file():
    # 결정 1(9호 → 법8-1-9)은 합의됐지만 백엔드 반영 전일 수 있다 → 시드는 반영 여부를 속성으로 남긴다
    rows, _, _ = SEED.build()
    backend = SEED.backend_codes()
    assert len(backend) >= 24
    assert all(r["violation"]["in_backend_codes"] == (r["violation"]["code"] in backend) for r in rows)


def test_seed_bases_trace_to_source_chunks():
    # 결함 D4: 시드 근거가 원문 Chunk 까지 이어져야 한다(전수 적재 로더와 같은 Chunk·Document 키)
    rows, _, _ = SEED.build()
    for r in rows:
        for b in r["bases"]:
            chunk = b["chunk"]
            assert chunk["chunk_id"] == b["provision"]["provision_id"] == b["provision"]["source_chunk_id"]
            assert b["evidence"]["source_chunk_id"] == chunk["chunk_id"]
            assert chunk["document_id"] == b["document_id"] and chunk["chunk_id"].startswith(b["document_id"] + ":")
            assert chunk["law_name"] and chunk["effective_from"]
            assert b["document"]["source_path"]
    assert "MERGE (e)-[ci:CITES]->(c)" in SEED.LOAD and "MERGE (doc)-[:HAS_CHUNK]->(c)" in SEED.LOAD
