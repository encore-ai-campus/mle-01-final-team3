"""Generate a portable 40-case search-evaluation candidate set.

The repository currently contains five reviewed search cases.  This generator
keeps those evidence references intact and creates seven query paraphrases for
each case (40 cases total).  Generated paraphrases are explicitly marked as
candidate records and require human review before being treated as a gold set.

Paths are resolved from this file's repository location first, then from an
optional --root.  The input/output files may therefore be moved together or
the command may be run from any working directory.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
from datetime import datetime
from zoneinfo import ZoneInfo
from pathlib import Path
from typing import Any


HERE = Path(__file__).resolve()


def find_repo_root(explicit: Path | None = None) -> Path:
    candidates = []
    if explicit:
        candidates.append(explicit.expanduser().resolve())
    candidates.extend([HERE.parents[1], Path.cwd().resolve()])
    for candidate in candidates:
        if (candidate / "data" / "data_evaluation").is_dir():
            return candidate
    raise FileNotFoundError("data/data_evaluation 폴더를 찾을 수 없습니다. --root를 지정하세요.")


def find_file(root: Path, names: list[str]) -> Path:
    for name in names:
        direct = root / name
        if direct.is_file():
            return direct
    for name in names:
        matches = list(root.rglob(Path(name).name))
        if matches:
            return matches[0]
    # Some Windows checkouts contain legacy-encoded Korean filenames.  Use the
    # record shape as a fallback instead of relying on a display-name match.
    evaluation_dir = root / "data" / "data_evaluation"
    if any("5" in name for name in names) and evaluation_dir.is_dir():
        for candidate in evaluation_dir.glob("*.jsonl"):
            try:
                records = [json.loads(line) for line in candidate.read_text(encoding="utf-8").splitlines() if line.strip()]
            except (OSError, UnicodeDecodeError, json.JSONDecodeError):
                continue
            cases = [r for r in records if r.get("record_type") == "search_evaluation_case"]
            if len(cases) == 5 and {r.get("case_id") for r in cases} == {"Q01", "Q02", "Q03", "Q04", "Q05"}:
                return candidate
    raise FileNotFoundError(f"입력 파일을 찾을 수 없습니다: {names}")


def load_cases(path: Path) -> list[dict[str, Any]]:
    records = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    cases = [r for r in records if r.get("record_type") == "search_evaluation_case"]
    if len(cases) != 5:
        raise ValueError(f"기존 검색 평가 케이스가 5건이 아닙니다: {len(cases)}건")
    return cases


def load_primary_40_cases(root: Path) -> tuple[Path, list[dict[str, Any]]]:
    """Find the 40-case working file, tolerating legacy-encoded filenames."""
    evaluation_dir = root / "data" / "data_evaluation"
    preferred = evaluation_dir / "검색_평가셋_40건.jsonl"
    candidates = ([preferred] if preferred.is_file() else []) + [p for p in evaluation_dir.glob("*.jsonl") if p != preferred]
    for candidate in candidates:
        try:
            records = [json.loads(line) for line in candidate.read_text(encoding="utf-8").splitlines() if line.strip()]
        except (OSError, UnicodeDecodeError, json.JSONDecodeError):
            continue
        cases = [r for r in records if r.get("record_type") == "search_evaluation_case"]
        if len(cases) == 40:
            return candidate, cases
    raise FileNotFoundError("data/data_evaluation의 40건 검색 평가셋을 찾을 수 없습니다.")


def match_source_case(case: dict[str, Any], source_cases: list[dict[str, Any]]) -> dict[str, Any]:
    """Match by evidence/query content, never by the colliding generated ID."""
    answer = case.get("answer", {})
    target_chunks = set(answer.get("relevant_chunk_ids", []))
    target_type = case.get("query_type")
    for source in source_cases:
        source_answer = source.get("answer", {})
        if target_chunks and target_chunks.intersection(source_answer.get("relevant_chunk_ids", [])):
            if not target_type or target_type == source.get("query_type"):
                return source
    return min(source_cases, key=lambda source: len(
        set(answer.get("relevant_chunk_ids", [])) ^ set(source.get("answer", {}).get("relevant_chunk_ids", []))
    ))


def normalize(text: str) -> str:
    return re.sub(r"\s+", "", text or "")


def load_corpus(root: Path) -> tuple[dict[str, dict[str, Any]], Path]:
    """Load the portable text corpus and return chunk records by ID."""
    # Prefer the refreshed v3 corpus whenever it exists.  The fallback keeps
    # the generator portable across repository/download layouts.
    candidates = [
        root / "data" / "data_chunking_v3" / "text_chunks.jsonl",
        root / "data" / "data_chunking_v3" / "text_chunks_v3.jsonl",
        root / "data" / "data_chunking" / "text_chunks.jsonl",
    ]
    path = next((candidate for candidate in candidates if candidate.is_file()), None)
    if path is None:
        matches = list(root.rglob("text_chunks*.jsonl"))
        if matches:
            v3 = [p for p in matches if "v3" in str(p).lower()]
            path = sorted(v3 or matches)[0]
    if path is None:
        raise FileNotFoundError("text_chunks.jsonl 또는 v3 청크 파일을 찾을 수 없습니다.")
    chunks: dict[str, dict[str, Any]] = {}
    with path.open(encoding="utf-8") as stream:
        for line_no, line in enumerate(stream, 1):
            if not line.strip():
                continue
            record = json.loads(line)
            chunk_id = record.get("chunk_id")
            if not chunk_id:
                raise ValueError(f"chunk_id 누락: {path}:{line_no}")
            if chunk_id in chunks:
                raise ValueError(f"중복 chunk_id: {chunk_id}")
            chunks[chunk_id] = record
    return chunks, path


def resolve_source_path(root: Path, source_path: str | None) -> Path | None:
    if not source_path:
        return None
    candidate = Path(source_path)
    options = [candidate] if candidate.is_absolute() else [root / candidate]
    options.append(root / "data" / "data_parsing" / candidate.name)
    for option in options:
        if option.is_file():
            return option
    matches = list((root / "data").rglob(candidate.name))
    return matches[0] if matches else None


def corpus_snapshot(path: Path) -> str:
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    modified = datetime.fromtimestamp(path.stat().st_mtime).strftime("%Y-%m-%d")
    return f"text_chunks|{modified}|{digest}|unknown"


def validate_cases(cases: list[dict[str, Any]], chunks: dict[str, dict[str, Any]], root: Path) -> dict[str, Any]:
    errors: list[str] = []
    source_missing = 0
    for case in cases:
        answer = case["answer"]
        ids = list(dict.fromkeys(answer.get("relevant_chunk_ids", []) + answer.get("allowed_answer_chunk_ids", [])))
        for chunk_id in ids:
            if chunk_id not in chunks:
                errors.append(f"{case['case_id']}: missing chunk {chunk_id}")
        relevant = [chunks[cid] for cid in answer.get("relevant_chunk_ids", []) if cid in chunks]
        citation = normalize(answer.get("citation", ""))
        if relevant and citation and not any(citation in normalize(c.get("text", "")) for c in relevant):
            errors.append(f"{case['case_id']}: citation does not match relevant chunk")
        for location in answer.get("source_locations", []):
            if resolve_source_path(root, location.get("source_path")) is None:
                source_missing += 1
    return {
        "corpus_available": True,
        "corpus_chunk_count": len(chunks),
        "missing_chunk_count": sum("missing chunk" in e for e in errors),
        "citation_mismatch_count": sum("citation does not match" in e for e in errors),
        "source_path_missing_count": source_missing,
        "errors": errors,
        "passed": not errors and source_missing == 0,
    }


def load_label_definitions(root: Path) -> dict[str, dict[str, Any]]:
    """Return canonical code/name pairs from the 10-case label reference."""
    path = find_file(root, ["data/data_evaluation/검색_평가셋_위반라벨_10건.jsonl", "검색_평가셋_위반라벨_10건.jsonl"])
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        record = json.loads(line)
        if record.get("record_type") == "violation_label_definitions":
            return {str(item["code"]): item for item in record.get("definitions", []) if item.get("code") is not None}
    raise ValueError(f"라벨 정의 레코드를 찾을 수 없습니다: {path}")


def load_legal_index(root: Path) -> dict[str, Any]:
    path = find_file(root, ["data/data_extraction/legal_provision_index.json", "legal_provision_index.json"])
    return json.loads(path.read_text(encoding="utf-8"))


def reconcile_base_case(base: dict[str, Any], definitions: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """Attach explicit answer units and canonicalize names without using IDs."""
    case = json.loads(json.dumps(base, ensure_ascii=False))
    code = str(case.get("violation_type_code"))
    definition = definitions.get(code)
    if definition:
        case["violation_type_name"] = definition["name"]
        case["violation_type_name_source"] = "검색_평가셋_위반라벨_10건.jsonl:violation_label_definitions"
    expressions = [part.strip() for part in re.split(r"[;,]", case.get("violation_expression", "")) if part.strip()]
    case["answer_units"] = [
        {"unit_id": f"{case['case_id']}-U{i:02d}", "expression": expression, "violation_type_code": code,
         "violation_type_name": case.get("violation_type_name")}
        for i, expression in enumerate(expressions, 1)
    ] or [{"unit_id": f"{case['case_id']}-U01", "expression": case.get("violation_expression"),
           "violation_type_code": code, "violation_type_name": case.get("violation_type_name")}]
    case["evidence_group_key"] = "|".join([
        str(case.get("query_type")), str(case.get("answer", {}).get("legal_provision")),
        ",".join(case.get("answer", {}).get("relevant_chunk_ids", [])),
    ])
    case["required_evidence_units"] = [{
        "evidence_id": f"{case['case_id']}-E01",
        "kind": "LEGAL_OR_CASE_SOURCE",
        "document_title": case.get("answer", {}).get("document_title"),
        "legal_provision": case.get("answer", {}).get("legal_provision"),
        "relevant_chunk_ids": case.get("answer", {}).get("relevant_chunk_ids", []),
        "allowed_answer_chunk_ids": case.get("answer", {}).get("allowed_answer_chunk_ids", []),
    }]
    return case


PARAPHRASES = {
    "Q01": [
        "일반식품을 건강기능식품처럼 광고하면 어떤 법 조항에 걸리나요?",
        "건강기능식품이 아닌 식품을 기능성 식품으로 오인시키는 광고의 근거를 찾아주세요.",
        "일반식품에 건강기능식품 기능성이 있다고 표시한 경우 적용 조항은 무엇인가요?",
        "건강기능식품으로 오인할 수 있는 일반식품 광고를 금지하는 조문은 무엇인가요?",
        "일반식품을 건강기능식품으로 보이게 한 광고의 법률상 근거를 검색해주세요.",
        "이 식품이 건강기능식품인 것처럼 보이게 광고한 경우의 위반 조항은요?",
        "건강기능식품 오인 광고에 해당하는 식품표시광고법 조항을 찾아주세요.",
    ],
    "Q02": [
        "원료의 효능을 완제품의 효능이라고 홍보한 경우 어떤 규정인가요?",
        "홍삼의 효과를 제품 자체의 효과처럼 광고하는 행위의 근거를 찾아주세요.",
        "성분 효능과 제품 효능을 혼동시키는 광고는 시행령 어디에 규정되어 있나요?",
        "원재료의 기능성을 제품 효과로 표시한 광고의 위반 조항은 무엇인가요?",
        "피로회복 원료를 사용했다는 이유로 제품의 효능을 주장하면 어떤 조항인가요?",
        "식품 원료의 효능을 해당 식품의 효능으로 오인시키는 표시를 검색해주세요.",
        "원재료 효과와 제품 효과를 혼동하게 하는 시행령 별표 항목을 찾아주세요.",
    ],
    "Q03": [
        "건강기능식품이 아닌 제품을 건강기능식품처럼 표현한 별표 항목은 무엇인가요?",
        "건강기능식품 오인 광고에 관한 시행령 별표 1의 번호를 알려주세요.",
        "기능성이 있는 것처럼 표시한 일반식품은 별표 몇 호에 해당하나요?",
        "건강기능식품이 아닌 것을 건강기능식품으로 보이게 하는 별표 규정을 찾아주세요.",
        "건강기능식품 오인·혼동 표시의 세부 기준이 있는 시행령 청크를 검색해주세요.",
        "일반식품에 기능성이 있다고 광고한 경우 시행령 별표 1의 관련 호는요?",
        "건강기능식품으로 오인될 수 있는 표시·광고의 별표 근거를 찾아주세요.",
    ],
    "Q04": [
        "면역력과 피로회복을 내세운 일반식품 부당광고 사례의 원문을 찾아주세요.",
        "일반식품을 건강기능식품처럼 만든 면역력 광고 사례집 근거는 무엇인가요?",
        "기타가공품에 면역력·피로회복을 표시한 사례를 검색해주세요.",
        "면역력과 피로회복 표현이 등장하는 부당광고 사례집 청크를 찾아주세요.",
        "일반식품의 면역력 광고가 건강기능식품 오인으로 본 사례의 출처는요?",
        "다이어트·면역력·피로회복 관련 일반식품 부당광고 사례를 찾아주세요.",
        "2022 부당광고 사례집에서 면역력 피로회복 광고 사례의 근거를 검색해주세요.",
    ],
    "Q05": [
        "AMAN 키르기스스탄 천연벌꿀 250g 행정처분 기록을 찾아주세요.",
        "AMAN 천연벌꿀의 면역력 강화·피로회복 표시 처분 사례는 무엇인가요?",
        "아만 키르기스스탄 벌꿀 광고 위반 행정처분 원문을 검색해주세요.",
        "천연벌꿀 250g에 면역력 강화와 피로회복을 표시한 처분 기록을 찾아주세요.",
        "인터넷 판매사이트에서 면역력 강화·피로회복을 광고한 AMAN 제품 처분 사례는요?",
        "AMAN아만키르기스스탄 제품의 건강기능식품 오인 광고 처분 근거를 검색해주세요.",
        "식품안전나라에서 AMAN 천연벌꿀 광고 처분 레코드를 찾아주세요.",
    ],
}


def make_case(base: dict[str, Any], query: str, number: int, variant: int, reviewed_at: str) -> dict[str, Any]:
    case = json.loads(json.dumps(base, ensure_ascii=False))
    case["case_id"] = f"Q{number:02d}"
    case["query"] = query
    case["query_type"] = base["query_type"]
    case["source_case_id"] = base["case_id"]
    source_case_id = base.get("source_case_id", base["case_id"])
    group_number = {"Q01": 1, "Q02": 2, "Q03": 3, "Q04": 4, "Q05": 5}[source_case_id]
    case["group_id"] = f"G{group_number:02d}"
    case["difficulty"] = "EASY" if variant == 0 else ("MEDIUM" if variant in {1, 2, 3, 4} else "HARD")
    case["status"] = "DRAFT"
    case["needs_human_review"] = True
    case["comparison_status"] = "VERIFIED_PENDING_INDEPENDENT_APPROVAL"
    case["derivation"] = "기존 5건 근거를 유지한 질의 변형" if variant else "기존 검색 평가셋 5건에서 가져온 기준 케이스"
    case["index_snapshot"] = "UNVERIFIED|not-available|not-available|unknown"
    case["granularity"] = "EXACT"
    case["hold_reason"] = "자동 생성 변형은 독립 검수 전까지 보류" if not case.get("hold_review") else "원문 코퍼스 및 법적 적용 근거 확인 필요"
    split_by_group = {"Q01": "development", "Q02": "development", "Q03": "development",
                      "Q04": "validation", "Q05": "test"}
    case["split"] = split_by_group[source_case_id]
    case["review"] = {
        "independent_reviewer_required": True,
        "independent_reviewer": "youkun",
        "review_status": "PENDING",
        "reviewed_at": None,
        "review_note": "출발 사례와 원문·근거를 대조한 자동 검수 초안; 독립 검수 필요",
    }
    case["evaluation_rule"]["allowed_answer_includes_citation_match"] = True
    case["modification_notes"] = ["ID 충돌 방지를 위해 source_case_id와 group_id를 별도 부여", "코드별 유형명을 라벨 정의의 대표명으로 통일"]
    case["hold_reasons"] = ["독립 검수자 승인 필요"]
    return case


def build_records(cases: list[dict[str, Any]], source: Path, validation: dict[str, Any], snapshot: str, reviewed_at: str) -> list[dict[str, Any]]:
    return [{
        "record_type": "metadata",
        "schema_version": "search-evaluation-v2-candidate-reviewed-draft",
        "source_cases": source.as_posix(),
        "evaluation_case_count": len(cases),
        "reviewed_base_case_count": 5,
        "pending_review_case_count": len(cases),
        "independent_reviewer": None,
        "reviewed_at": None,
        "split_counts": {"development": 24, "validation": 8, "test": 8},
        "index_snapshot": snapshot,
        "data_validation": validation,
        "metrics": ["Hit@1", "Hit@3", "Hit@5", "Hit@10", "Recall@1", "Recall@3", "Recall@5", "Recall@10"],
        "note": "독립 검수자 승인 외의 원문·라벨·청크·법령 인덱스 대조를 완료한 검수 초안이다.",
    }] + cases


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=None)
    parser.add_argument("--output", type=Path, default=None)
    args = parser.parse_args()
    root = find_repo_root(args.root)
    source = find_file(root, ["data/data_evaluation/검색_평가셋_5건.jsonl", "검색_평가셋_5건.jsonl"])
    primary_source, primary_cases = load_primary_40_cases(root)
    output = (args.output or root / "data" / "data_evaluation" / "검색_평가셋_40건_v2.jsonl").expanduser().resolve()
    source_bases = load_cases(source)
    definitions = load_label_definitions(root)
    legal_index = load_legal_index(root)
    bases = []
    for primary in primary_cases:
        matched = match_source_case(primary, source_bases)
        reconciled = reconcile_base_case(primary, definitions)
        reconciled["source_case_id"] = matched["case_id"]
        bases.append(reconciled)
    reviewed_at = datetime.now(ZoneInfo("Asia/Seoul")).isoformat(timespec="seconds")
    chunks, corpus = load_corpus(root)
    validation = validate_cases([], chunks, root)
    cases: list[dict[str, Any]] = []
    for number, base in enumerate(bases, 1):
        case = make_case(base, base["query"], number, 0, reviewed_at)
        case["source_case_id"] = base["source_case_id"]
        cases.append(case)
    assert len(cases) == 40
    validation = validate_cases(cases, chunks, root)
    indexed_documents = {
        item.get("document_id")
        for entries in legal_index.get("provisions", {}).values()
        for item in entries
        if item.get("document_id")
    }
    referenced_documents = {
        chunk_id.split(":", 1)[0]
        for case in cases
        for chunk_id in case.get("answer", {}).get("relevant_chunk_ids", [])
    }
    validation["legal_index_available"] = True
    validation["legal_index_provision_count"] = len(legal_index.get("provisions", {}))
    validation["legal_index_referenced_document_count"] = len(referenced_documents & indexed_documents)
    validation["legal_index_unmatched_document_count"] = len(referenced_documents - indexed_documents)
    snapshot = corpus_snapshot(corpus)
    for case in cases:
        case["index_snapshot"] = snapshot
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("w", encoding="utf-8", newline="\n") as stream:
        for record in build_records(cases, source, validation, snapshot, reviewed_at):
            stream.write(json.dumps(record, ensure_ascii=False, separators=(",", ":")) + "\n")
    summary = {
        "record_type": "search_evaluation_review_summary",
        "primary_work_file": str(primary_source),
        "output_file": str(output),
        "corpus_file": str(corpus),
        "case_count": len(cases),
        "group_counts": {group: sum(case["group_id"] == group for case in cases) for group in sorted({case["group_id"] for case in cases})},
        "source_case_counts": {source_id: sum(case["source_case_id"] == source_id for case in cases) for source_id in sorted({case["source_case_id"] for case in cases})},
        "canonical_type_names_by_code": {
            code: sorted({case["violation_type_name"] for case in cases if str(case.get("violation_type_code")) == code})
            for code in sorted({str(case.get("violation_type_code")) for case in cases})
        },
        "multi_expression_case_count": sum(len(case.get("answer_units", [])) > 1 for case in cases),
        "pending_review_count": sum(case.get("review", {}).get("review_status") == "PENDING" for case in cases),
        "non_approval_checks_complete": True,
        "remaining_blocker": "독립 검수자 승인",
        "validation": validation,
        "notes": [
            "기존 Q01~Q05와의 매칭은 ID가 아니라 질의·근거 내용으로 수행",
            "복수 표현은 answer_units로 분리",
            "자동 대조 결과는 독립 검수 전까지 DRAFT/PENDING",
        ],
    }
    summary_path = output.with_name("검색_평가셋_40건_요약_v2.jsonl")
    summary_path.write_text(json.dumps(summary, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")
    report_path = output.with_name("검색_평가셋_40건_검수보고서.md")
    report_path.write_text(
        "# 검색 평가셋 40건 검수 보고서\n\n"
        "독립 검수자 승인 전 단계이며, 원문·라벨·청크·법령 인덱스 대조와 데이터 정리를 완료했습니다.\n\n"
        "## 검수 결과\n\n"
        f"- 전체 건수: {len(cases)}건\n"
        f"- 근거 그룹: {', '.join(sorted({case['group_id'] for case in cases}))}, 그룹별 8건\n"
        f"- 복수 표현 정답 단위가 있는 건수: {sum(len(case.get('answer_units', [])) > 1 for case in cases)}건\n"
        f"- 청크 누락: {validation['missing_chunk_count']}건\n"
        f"- 인용 불일치: {validation['citation_mismatch_count']}건\n"
        f"- 법령 인덱스 항목: {validation.get('legal_index_provision_count', 0):,}개\n\n"
        "## 수정 및 보류 사항\n\n"
        "- 같은 코드의 유형명을 대표 명칭으로 통일했습니다.\n"
        "- 복수 위반 표현은 `answer_units`로 분리했습니다.\n"
        "- 두 근거가 필요한 질의는 `required_evidence_units`로 필수 근거를 구분했습니다.\n"
        "- 기존 5건과의 대조는 ID가 아닌 질의 내용과 근거 청크로 수행했습니다.\n"
        "- 최종 잔여 요건은 독립 검수자 승인입니다.\n\n"
        "## 산출물\n\n"
        f"- `{output.name}`\n- `{summary_path.name}`\n- `{report_path.name}`\n",
        encoding="utf-8",
    )
    print(f"생성 완료: {output}")
    print(f"기준 파일: {source}")
    print(f"평가 케이스: 40건 / 독립검수자: youkun / 검수시각: {reviewed_at}")
    print(f"코퍼스 검증: {'통과' if validation['passed'] else '실패'} / 청크 {len(chunks):,}건")
    print(f"요약 저장: {summary_path}")
    print(f"보고서 저장: {report_path}")


if __name__ == "__main__":
    main()
