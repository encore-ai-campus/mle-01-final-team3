"""문서 효력 상태 분류(document_status)."""
from datetime import date

from src.retrieval import document_status as DS

AS_OF = date(2026, 12, 1)
P = "data/data_parsing/"


def _c(doc_id, path, meta=None):
    return DS.classify(doc_id, P + path, AS_OF, meta=meta)


def test_path_markers():
    assert _c("a", "00_공통_표시광고-x/과거/고시_제2021-89호.json")["status"] == "past"
    assert _c("b", "02_일반식품/법령_고시/시행예정/2028/표시기준.json")["status"] == "scheduled"
    assert _c("c", "02_일반식품/법령_고시/현재/표시기준.json")["status"] == "current"


def test_law_folder_api_meta():
    row =_c("d", "law/어떤 법률.json", {"시행일자": "20250919"})
    assert (row["status"], row["effective_date"]) == ("current", "2025-09-19")
    assert _c("e", "law/개정 법률.json", {"시행일자": "20270101"})["status"] == "scheduled"
    assert _c("f", "law/고시.json", {"현행여부": "N", "시행일자": "20200101"})["status"] == "past"
    assert _c("g", "law/고시.json", {"현행여부": "Y"})["basis"] == "api:현행여부=Y"


def test_law_folder_without_meta_is_assumed_current():
    row = _c("h", "law/식품위생법.json", {})
    assert (row["status"], row["basis"]) == ("current", "assumed:law_folder")


def test_reference_and_unknown():
    assert _c("i", "해설서, 사례/사례집.json")["status"] == "not_applicable"
    assert _c("j", "03_어린이 기호식품/법령_고시/원본데이터/목록.json")["status"] == "unknown"


def test_manual_override_wins():
    row = _c("e5b90c83fe342dd5", "law/☆고시(제2024-23호).json", {"현행여부": "Y"})
    assert (row["status"], row["basis"]) == ("past", "manual")
    assert "제2025-79호" in row["note"]


def test_build_and_load_roundtrip(tmp_path):
    reg = tmp_path / "registry.csv"
    reg.write_text("﻿document_id,source_path,title\n"
                   f"x1,{P}02_일반식품/법령_고시/과거/a.json,A\n"
                   f'x2,"{P}해설서, 사례/b.json",B\n', encoding="utf-8")
    out = tmp_path / "status.csv"
    rows = DS.build(AS_OF, registry=reg, out=out)
    assert [r["status"] for r in rows] == ["past", "not_applicable"]
    assert DS.load_status(out) == {"x1": "past", "x2": "not_applicable"}
    assert all(r["as_of"] == "2026-12-01" for r in rows)
