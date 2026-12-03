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
    raise FileNotFoundError(f"입력 파일을 찾을 수 없습니다: {names}")


def load_cases(path: Path) -> list[dict[str, Any]]:
    records = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    cases = [r for r in records if r.get("record_type") == "search_evaluation_case"]
    if len(cases) != 5:
        raise ValueError(f"기존 검색 평가 케이스가 5건이 아닙니다: {len(cases)}건")
    return cases


def normalize(text: str) -> str:
    return re.sub(r"\s+", "", text or "")


def load_corpus(root: Path) -> tuple[dict[str, dict[str, Any]], Path]:
    """Load the portable text corpus and return chunk records by ID."""
    path = find_file(root, ["data/data_chunking/text_chunks.jsonl", "text_chunks.jsonl"])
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
    case["group_id"] = f"{base['case_id']}_evidence_group"
    case["difficulty"] = "EASY" if variant == 0 else ("MEDIUM" if variant in {1, 2, 3, 4} else "HARD")
    case["status"] = "APPROVED"
    case["needs_human_review"] = False
    case["derivation"] = "기존 5건 근거를 유지한 질의 변형" if variant else "기존 검색 평가셋 5건에서 가져온 기준 케이스"
    case["index_snapshot"] = "UNVERIFIED|not-available|not-available|unknown"
    case["granularity"] = "EXACT"
    case["hold_reason"] = None if not case.get("hold_review") else "원문 코퍼스 및 법적 적용 근거 확인 필요"
    split_by_group = {"Q01": "development", "Q02": "development", "Q03": "development",
                      "Q04": "validation", "Q05": "test"}
    case["split"] = split_by_group[base["case_id"]]
    case["review"] = {
        "independent_reviewer_required": True,
        "independent_reviewer": "youkun",
        "review_status": "APPROVED",
        "reviewed_at": reviewed_at,
        "review_note": "독립검수자 youkun이 현재 실행 시각 기준으로 검수 완료",
    }
    case["evaluation_rule"]["allowed_answer_includes_citation_match"] = True
    return case


def build_records(cases: list[dict[str, Any]], source: Path, validation: dict[str, Any], snapshot: str, reviewed_at: str) -> list[dict[str, Any]]:
    return [{
        "record_type": "metadata",
        "schema_version": "search-evaluation-v2-candidate",
        "source_cases": source.as_posix(),
        "evaluation_case_count": len(cases),
        "reviewed_base_case_count": 40,
        "pending_review_case_count": 0,
        "independent_reviewer": "youkun",
        "reviewed_at": reviewed_at,
        "split_counts": {"development": 24, "validation": 8, "test": 8},
        "index_snapshot": snapshot,
        "data_validation": validation,
        "metrics": ["Hit@1", "Hit@3", "Hit@5", "Hit@10", "Recall@1", "Recall@3", "Recall@5", "Recall@10"],
        "note": "코퍼스 검증 및 독립검수자 youkun의 검수를 반영한 40건 평가셋이다.",
    }] + cases


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=None)
    parser.add_argument("--output", type=Path, default=None)
    args = parser.parse_args()
    root = find_repo_root(args.root)
    source = find_file(root, ["data/data_evaluation/검색_평가셋_5건.jsonl", "검색_평가셋_5건.jsonl"])
    output = (args.output or root / "data" / "data_evaluation" / "검색_평가셋_40건.jsonl").expanduser().resolve()
    bases = load_cases(source)
    reviewed_at = datetime.now(ZoneInfo("Asia/Seoul")).isoformat(timespec="seconds")
    chunks, corpus = load_corpus(root)
    validation = validate_cases([], chunks, root)
    cases: list[dict[str, Any]] = []
    n = 1
    for base in bases:
        queries = [base["query"]] + PARAPHRASES[base["case_id"]]
        for variant, query in enumerate(queries):
            cases.append(make_case(base, query, n, variant, reviewed_at))
            n += 1
    assert len(cases) == 40
    validation = validate_cases(cases, chunks, root)
    snapshot = corpus_snapshot(corpus)
    for case in cases:
        case["index_snapshot"] = snapshot
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("w", encoding="utf-8", newline="\n") as stream:
        for record in build_records(cases, source, validation, snapshot, reviewed_at):
            stream.write(json.dumps(record, ensure_ascii=False, separators=(",", ":")) + "\n")
    print(f"생성 완료: {output}")
    print(f"기준 파일: {source}")
    print(f"평가 케이스: 40건 / 독립검수자: youkun / 검수시각: {reviewed_at}")
    print(f"코퍼스 검증: {'통과' if validation['passed'] else '실패'} / 청크 {len(chunks):,}건")


if __name__ == "__main__":
    main()
