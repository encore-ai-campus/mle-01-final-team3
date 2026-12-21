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
    rows = DS.build(AS_OF, registry=reg, out=out, overrides=tmp_path / "no_overrides.csv")
    assert [r["status"] for r in rows] == ["past", "not_applicable"]
    assert DS.load_status(out) == {"x1": "past", "x2": "not_applicable"}
    assert all(r["as_of"] == "2026-12-01" for r in rows)


OVERRIDE_HEADER = "﻿" + ",".join(DS.OVERRIDE_FIELDS) + "\n"


def _registry(tmp_path):
    reg = tmp_path / "registry.csv"
    reg.write_text("﻿document_id,source_path,title\n"
                   f"law1,{P}law/어떤 법률.json,A\n"
                   f"old1,{P}02_일반식품/법령_고시/현재/옛 고시.json,B\n", encoding="utf-8")
    return reg


def test_build_keeps_human_approved_validity(tmp_path):
    overrides = tmp_path / "overrides.csv"
    overrides.write_text(OVERRIDE_HEADER
                         + "law1,current,manual:law.go.kr 2026-12-21,2025-09-19,,True,,법률 제1호,https://www.law.go.kr\n"
                         + "old1,past,manual:law.go.kr 2026-12-21,2024-01-01,2026-01-01,True,law1,고시 제2호,\n",
                         encoding="utf-8")
    out = tmp_path / "status.csv"
    rows = {r["document_id"]: r for r in DS.build(AS_OF, registry=_registry(tmp_path), out=out, overrides=overrides)}

    assert (rows["law1"]["status"], rows["law1"]["basis"], rows["law1"]["validity_verified"]) == (
        "current", "manual:law.go.kr 2026-12-21", True)
    assert (rows["law1"]["effective_from"], rows["law1"]["effective_date"], rows["law1"]["note"]) == (
        "2025-09-19", "2025-09-19", "법률 제1호")
    assert (rows["old1"]["status"], rows["old1"]["superseded_by"]) == ("past", "law1")
    saved = DS.load_temporal_metadata(out)
    assert DS.temporal_status(saved["law1"], "2026-12-21") == "IN_FORCE"
    assert DS.temporal_status(saved["old1"], "2026-12-21") == "EXPIRED"


def test_build_without_override_leaves_validity_unverified(tmp_path):
    out = tmp_path / "status.csv"
    rows = DS.build(AS_OF, registry=_registry(tmp_path), out=out, overrides=tmp_path / "missing.csv")
    assert all(r["validity_verified"] is False for r in rows)


def test_override_for_unknown_document_is_rejected(tmp_path):
    overrides = tmp_path / "overrides.csv"
    overrides.write_text(OVERRIDE_HEADER + "typo,current,manual:law.go.kr,2025-01-01,,True,,,\n", encoding="utf-8")
    try:
        DS.build(AS_OF, registry=_registry(tmp_path), out=tmp_path / "status.csv", overrides=overrides)
    except ValueError as exc:
        assert "typo" in str(exc)
    else:
        raise AssertionError("등록부에 없는 문서의 검수 행은 거부해야 한다")


def test_override_rows_are_validated(tmp_path):
    bad_rows = [
        "law1,current,manual,2025-01-01,,yes,,,\n",          # True/False 가 아님
        "law1,current,,2025-01-01,,True,,,\n",               # basis 없음
        "law1,current,manual,2025.1.1,,True,,,\n",           # 날짜 형식
        "law1,current,manual,2025-01-01,2024-01-01,True,,,\n",  # 종료일이 시작일보다 앞
    ]
    for line in bad_rows:
        path = tmp_path / "overrides.csv"
        path.write_text(OVERRIDE_HEADER + line, encoding="utf-8")
        try:
            DS.load_validity_overrides(path)
        except ValueError:
            continue
        raise AssertionError(f"잘못된 검수 행을 받아들였다: {line!r}")


def test_repository_overrides_file_is_valid():
    approved = DS.load_validity_overrides()
    assert approved and all(row["validity_verified"] in ("True", "False") for row in approved.values())
