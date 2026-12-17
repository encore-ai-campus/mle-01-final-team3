import csv
import json

from scripts import audit_report_evidence as audit

CHUNK = {"chunk_id": "DOC1:PG009:S0090", "document_id": "DOC1", "article": 8, "article_sub": None,
         "text": "제8조(부당한 표시 또는 광고행위의 금지) 누구든지 식품등의 명칭ㆍ제조방법을\n표시ㆍ광고하여서는 아니 된다.",
         "source_page": 9, "source_span": "제8조 / 원본 줄 1-2"}


def _source(**over):
    base = {"title": "식품 등의 표시ㆍ광고에 관한 법률", "reference": "제8조 / 원본 줄 1-2", "chunkId": CHUNK["chunk_id"],
            "documentId": "DOC1", "lawText": CHUNK["text"], "sourcePage": 9, "sourceSpan": "제8조 / 원본 줄 1-2"}
    return {**base, **over}


def _find(chunk_id):
    return CHUNK if chunk_id == CHUNK["chunk_id"] else None


def test_matching_source_has_no_issues():
    assert audit.check_source(_source(), CHUNK) == []


def test_spacing_and_middle_dot_differences_still_match():
    assert audit.check_source(_source(lawText="명칭·제조방법을 표시·광고하여서는"), CHUNK) == []


def test_each_mismatch_is_reported():
    names = lambda src, chunk=CHUNK: [n for n, _, _ in audit.check_source(src, chunk)]
    assert names(_source(chunkId="")) == ["CHUNK_ID_MISSING"]
    assert names(_source(), None) == ["CHUNK_NOT_FOUND"]
    assert names(_source(documentId="DOC2")) == ["DOCUMENT_MISMATCH"]
    assert names(_source(lawText="")) == ["TEXT_MISSING"]
    assert names(_source(lawText="건강기능식품으로 오인")) == ["TEXT_NOT_IN_SOURCE"]
    assert names(_source(reference="제9조", sourceSpan=None)) == ["ARTICLE_MISMATCH"]
    assert names(_source(sourceSpan="page 3, lines 1-2")) == ["SPAN_MISMATCH"]
    assert names(_source(sourcePage=10)) == ["PAGE_MISMATCH"]


def test_audit_reports_lists_every_source_and_only_mismatches(tmp_path):
    report = {"runId": "run-1", "reviewId": "rev-1", "version": 1, "findings": [
        {"text": "혈압을 낮춰 줍니다", "decision": "UNSUITABLE", "violationCode": "1-나",
         "sources": [_source(), _source(chunkId="DOC1:PG999:S9999")]}]}
    evidence, mismatches = audit.audit_reports([report], find=_find)
    assert [r["result"] for r in evidence] == ["일치", "불일치"]
    assert evidence[0]["lawName"] == "식품 등의 표시ㆍ광고에 관한 법률" and evidence[0]["chunkId"] == CHUNK["chunk_id"]
    assert [(m["check"], m["chunkId"]) for m in mismatches] == [("CHUNK_NOT_FOUND", "DOC1:PG999:S9999")]

    summary = audit.write_outputs(tmp_path, evidence, mismatches, 1)
    assert summary == {"reports": 1, "evidence": 2, "matched": 1, "mismatched": 1,
                       "mismatchesByCheck": {"CHUNK_NOT_FOUND": 1}}
    with (tmp_path / "mismatches.csv").open(encoding="utf-8-sig") as fh:
        assert [row["check"] for row in csv.DictReader(fh)] == ["CHUNK_NOT_FOUND"]


def test_load_json_reports_accepts_object_list_and_jsonl(tmp_path):
    one = {"runId": "a", "findings": []}
    for name, body in (("o.json", json.dumps(one)), ("l.json", json.dumps([one, one])),
                       ("r.jsonl", json.dumps(one) + "\n" + json.dumps(one) + "\n")):
        (tmp_path / name).write_text(body, encoding="utf-8")
    assert len(audit.load_json_reports(tmp_path / "o.json")) == 1
    assert len(audit.load_json_reports(tmp_path / "l.json")) == 2
    assert len(audit.load_json_reports(tmp_path / "r.jsonl")) == 2
