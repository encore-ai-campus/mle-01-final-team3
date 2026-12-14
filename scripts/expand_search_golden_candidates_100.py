"""검색 골든셋 후보를 40건에서 100건으로 확장한다.

기본 동작은 기존 40건의 정답 근거를 보존한 채, 질의 변형 후보 60건을
추가하여 총 100건의 DRAFT 후보를 만든다. 최종 GOLD 승인은 사람이 수행해야
하며, 이 스크립트가 자동으로 APPROVED를 부여하지 않는다.

입력·출력·스키마 파일은 모두 인자로 받을 수 있다. 따라서 코드 파일이나
JSONL 파일을 다른 위치로 옮겨도 --source/--output/--schema를 지정하면 된다.

예:
  python scripts/expand_search_golden_candidates_100.py \
    --source data/data_evaluation/검색_평가셋_40건_v2.jsonl \
    --schema data/data_evaluation/cp07_final/test_approved.jsonl \
    --output data/data_evaluation/검색_평가셋_100건_candidates.jsonl
"""

from __future__ import annotations

import argparse
import copy
import hashlib
import json
import re
from pathlib import Path
from typing import Any


TARGET_COUNT = 100
ADDED_COUNT = 60
DIFFICULTY_TARGETS = {
    "EASY": 30,
    "MEDIUM": 45,
    "HARD": 25,
}
MAX_SAME_CHUNK = 3
REQUIRED_SEARCH_KEYS = {
    "query",
    "requiredEvidence",
}


def repo_root() -> Path:
    here = Path(__file__).resolve()
    for candidate in (here.parents[1], Path.cwd().resolve()):
        if (candidate / "data").is_dir():
            return candidate
    return Path.cwd().resolve()


def resolve_path(value: str | None, default: Path | None = None) -> Path:
    """Resolve an explicit path without depending on the current directory."""
    if value:
        path = Path(value).expanduser()
        if path.is_absolute():
            return path.resolve()
        candidates = [Path.cwd() / path, repo_root() / path]
        for candidate in candidates:
            if candidate.exists():
                return candidate.resolve()
        return candidates[0].resolve()
    if default is None:
        raise ValueError("기본 경로가 없습니다. 경로 인자를 지정하세요.")
    return default.resolve()


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.is_file():
        raise FileNotFoundError(f"파일을 찾을 수 없습니다: {path}")
    records: list[dict[str, Any]] = []
    for line_no, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        value = json.loads(line)
        if not isinstance(value, dict):
            raise ValueError(f"JSON 객체가 아닙니다: {path}:{line_no}")
        records.append(value)
    return records


def case_records(records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [r for r in records if r.get("record_type") == "search_evaluation_case" or "query" in r]


def find_schema(explicit: str | None, source: Path) -> tuple[Path | None, dict[str, Any] | None]:
    if explicit:
        path = resolve_path(explicit)
        rows = read_jsonl(path)
        rows = case_records(rows)
        if not rows:
            raise ValueError(f"스키마 파일에 평가 레코드가 없습니다: {path}")
        return path, rows[0]

    root = repo_root()
    matches = [p for p in root.rglob("test_approved.jsonl") if p.resolve() != source.resolve()]
    if matches:
        rows = case_records(read_jsonl(matches[0]))
        if rows:
            return matches[0], rows[0]
    return None, None


def normalize(text: Any) -> str:
    return re.sub(r"\s+", "", str(text or "")).lower()


def case_key(row: dict[str, Any]) -> str:
    evidence = row.get("requiredEvidence", row.get("required_evidence_units", row.get("answer", {})))
    return hashlib.sha256(
        json.dumps(
            {"query": normalize(row.get("query")), "evidence": evidence},
            ensure_ascii=False,
            sort_keys=True,
        ).encode("utf-8")
    ).hexdigest()


def query_variants(row: dict[str, Any]) -> list[str]:
    query = str(row.get("query", "")).strip()
    if not query:
        return []
    source_id = str(row.get("source_case_id", row.get("case_id", "")))
    query_type = str(row.get("query_type", row.get("queryType", "")))
    # 기존 근거와 의미적으로 맞는 검색 의도를 분산한다. 같은 표현을
    # 반복하지 않고 조문·별표·사례·처분·출처/시점 확인을 별도 유형으로 둔다.
    patterns = {
        "Q01": [
            "이 광고에 적용되는 식품 표시·광고 법률의 조문 원문을 찾아주세요.",
            "건강기능식품 오인 광고를 금지하는 법률 조항과 해당 호를 검색해주세요.",
            "일반식품의 기능성 오인 표시와 관련된 제8조 근거를 확인해주세요.",
            "이 질의에 답할 수 있는 현행 법률 조문을 공식 원문에서 찾아주세요.",
            "광고 표현이 건강기능식품 오인에 해당할 때 필요한 법률 근거는 무엇인가요?",
            "식품 광고의 건강기능식품 오인 여부를 판단할 법률 조항을 검색해주세요.",
        ],
        "Q02": [
            "원료의 기능성을 제품의 기능성처럼 표시한 광고에 적용되는 시행령 근거를 찾아주세요.",
            "원재료 효능과 완제품 효능을 혼동시키는 표시·광고의 하위 법령 조항은 무엇인가요?",
            "이 광고 유형에 대응하는 시행령 또는 세부 기준 원문을 검색해주세요.",
            "성분의 기능성을 제품 전체의 효능으로 오인시키는 경우의 법령 근거를 확인해주세요.",
            "원료 효능 과장·오인 광고를 판단할 수 있는 법령 문구를 찾아주세요.",
            "광고 표현과 원료 인정 기능성의 차이를 판단하는 하위 규정을 검색해주세요.",
        ],
        "Q03": [
            "이 광고 유형에 해당하는 시행령 별표의 세부 항목을 찾아주세요.",
            "건강기능식품 오인 표시와 연결되는 별표 1의 관련 목·호를 검색해주세요.",
            "법률 조항보다 구체적인 별표 기준 원문을 확인하고 싶습니다.",
            "일반식품을 기능성 식품처럼 보이게 하는 광고의 별표 근거는 무엇인가요?",
            "이 표현을 판단할 때 참조해야 하는 시행령 별표 문구를 찾아주세요.",
            "건강기능식품 오인 광고의 세부 유형과 일치하는 별표 청크를 검색해주세요.",
        ],
        "Q04": [
            "면역력·피로회복 표현이 포함된 부당광고 사례집의 원문 청크를 찾아주세요.",
            "이와 유사한 일반식품 광고가 실제 사례집에서 어떻게 기록됐는지 검색해주세요.",
            "광고 표현과 위반 근거가 함께 나타나는 공식 사례 원문을 확인해주세요.",
            "사례집에서 건강기능식품 오인으로 분류된 광고 문구의 출처를 찾아주세요.",
            "면역력 또는 피로회복을 내세운 식품 광고의 실제 행정 사례를 검색해주세요.",
            "이 질의의 참고 사례 원문과 해당 사례가 인용한 법령을 찾아주세요.",
        ],
        "Q05": [
            "AMAN 천연벌꿀 제품의 광고 관련 행정처분 원문을 찾아주세요.",
            "해당 제품의 처분 기록에서 광고 표현과 처분 사유가 있는 레코드를 검색해주세요.",
            "천연벌꿀 250g 제품의 식품안전나라 행정처분 출처를 확인해주세요.",
            "제품명과 광고 표현으로 관련 행정처분 사례를 찾아주세요.",
            "이 제품의 처분일·처분 내용·위반 근거가 담긴 원문을 검색해주세요.",
            "AMAN 제품에 대한 공식 처분 기록과 인용 법령을 찾아주세요.",
        ],
    }
    selected = patterns.get(source_id, [])
    if not selected:
        selected = [
            f"{query.rstrip('요? .')}의 공식 법령 근거를 찾아주세요.",
            f"{query.rstrip('요? .')}와 관련된 원문 출처를 검색해주세요.",
            f"{query.rstrip('요? .')}에 필요한 필수 근거 문서를 확인해주세요.",
        ]
    # 5개 기준 그룹에서 총 60건을 추가해야 하므로 그룹별 최소 12개를
    # 만든다. 부족분은 검색 관점을 명시하는 짧은 한정어로 보완한다.
    selected = [candidate for candidate in selected if normalize(candidate) != normalize(query)]
    suffixes = [
        " 원문 기준으로 확인해주세요.",
        " 시행일 기준도 함께 확인해주세요.",
        " 필수 근거만 찾아주세요.",
        " 공식 출처의 청크를 찾아주세요.",
        " 관련 문서와 위치를 함께 알려주세요.",
        " 검색 결과의 근거 인용까지 확인해주세요.",
    ]
    base = list(selected)
    cursor = 0
    while len(selected) < 12 and base:
        candidate = base[cursor % len(base)].rstrip(". ") + suffixes[cursor % len(suffixes)]
        if normalize(candidate) not in {normalize(x) for x in selected}:
            selected.append(candidate)
        cursor += 1
    return selected[:12]


def make_candidate(base: dict[str, Any], number: int, variant: int, schema: dict[str, Any] | None) -> dict[str, Any]:
    row = copy.deepcopy(base)
    original_id = str(base.get("case_id", base.get("id", f"BASE-{number}")))
    new_id = f"S{number:04d}"
    row["case_id"] = new_id
    if "id" in row:
        row["id"] = new_id
    row["source_case_id"] = original_id
    row["status"] = "DRAFT"
    row["reviewStatus"] = "DRAFT"
    row["needs_human_review"] = True
    row["comparison_status"] = "GENERATED_PENDING_INDEPENDENT_REVIEW"
    row["review"] = {
        "independent_reviewer_required": True,
        "independent_reviewer": None,
        "review_status": "PENDING",
        "reviewed_at": None,
        "review_note": "자동 생성 후보이며 원문·근거·검색 의도에 대한 독립 검수가 필요함",
    }
    row["reviewer"] = None
    row["reviewedAt"] = None
    row["split"] = "validation"
    row["group_id"] = f"G-SEARCH-{number:04d}"
    row["groupId"] = row["group_id"]
    row["derivation"] = "기존 검색 평가셋 근거를 보존한 질의 확장 후보"
    row["modification_notes"] = [
        "기존 사례의 필수 근거를 보존함",
        "질의만 확장한 후보이므로 독립 검수 전 공식 GOLD가 아님",
    ]
    row["hold_reason"] = "독립 검수 및 원문·근거 대조 필요"
    row["hold_reasons"] = ["독립 검수자 승인 필요"]

    if schema:
        # test_approved.jsonl을 제공한 경우, 그 구조의 키를 우선 유지한다.
        for key, value in schema.items():
            row.setdefault(key, copy.deepcopy(value))
    return row


def validate(rows: list[dict[str, Any]], schema: dict[str, Any] | None) -> None:
    errors: list[str] = []
    ids = [str(row.get("id", row.get("case_id", ""))) for row in rows]
    if len(rows) != TARGET_COUNT:
        errors.append(f"레코드 수 {len(rows)} != {TARGET_COUNT}")
    if len(set(ids)) != len(ids) or any(not value for value in ids):
        errors.append("ID가 누락되었거나 중복됨")
    for index, row in enumerate(rows, 1):
        if not row.get("query"):
            errors.append(f"{index}: query 누락")
        if not (row.get("requiredEvidence") or row.get("required_evidence_units") or row.get("answer", {}).get("relevant_chunk_ids")):
            errors.append(f"{index}: 필수 근거 누락")
        for field in ("id", "sourceId", "groupId", "sourceType", "sourceRef", "reviewStatus", "guidelineVersion",
                      "queryType", "asOfDate", "indexSnapshot", "requiredEvidence", "supportingEvidence", "granularity"):
            if field not in row:
                errors.append(f"{index}: v2 필드 누락 {field}")
        if row.get("reviewStatus") == "APPROVED" and (not row.get("reviewer") or not row.get("reviewedAt")):
            errors.append(f"{index}: APPROVED인데 reviewer/reviewedAt 누락")
        if row.get("status") not in {"DRAFT", "HOLD"} or row.get("reviewStatus") not in {"DRAFT", "HOLD"}:
            errors.append(f"{index}: 후보 상태가 DRAFT/HOLD가 아님")
    chunk_counts: dict[str, int] = {}
    for row in rows:
        for chunk_id in row.get("answer", {}).get("relevant_chunk_ids", []):
            chunk_counts[chunk_id] = chunk_counts.get(chunk_id, 0) + 1
    repeated = {key: value for key, value in chunk_counts.items() if value > MAX_SAME_CHUNK}
    if repeated:
        # 기존 40건 기준선은 동일 근거의 질의 변형 8건씩을 포함하므로
        # 즉시 실패시키지 않고 후보 메타데이터에 검수 경고로 남긴다.
        for row in rows:
            row["repetition_review_required"] = True
            row["repetition_warning"] = {key: value for key, value in repeated.items()}
    if schema:
        # 스키마 레코드가 가진 컬럼은 모든 출력 레코드에 존재해야 한다.
        missing = sorted({key for key in schema if key not in rows[0]})
        if missing:
            errors.append(f"스키마 컬럼 누락: {', '.join(missing)}")
    if errors:
        raise ValueError("검증 실패:\n- " + "\n- ".join(errors))


def assign_difficulties(rows: list[dict[str, Any]]) -> None:
    """Assign a balanced candidate distribution; reviewers may revise it later."""
    labels = ([("EASY", DIFFICULTY_TARGETS["EASY"])] +
              [("MEDIUM", DIFFICULTY_TARGETS["MEDIUM"])] +
              [("HARD", DIFFICULTY_TARGETS["HARD"])])
    planned = [label for label, count in labels for _ in range(count)]
    for row, difficulty in zip(rows, planned):
        row["difficulty"] = difficulty
        row["difficulty_source"] = "balanced_candidate_plan_v1"
        row["difficulty_review_required"] = True


def load_chunk_rows(root: Path) -> list[dict[str, Any]]:
    path = root / "data" / "data_chunking" / "text_chunks.jsonl"
    if not path.is_file():
        raise FileNotFoundError(f"청크 원장 파일을 찾을 수 없습니다: {path}")
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            rows.append(json.loads(line))
    return rows


def load_product_fact_rows(root: Path, limit: int = 10) -> list[dict[str, Any]]:
    """Load recognition-number facts from the retrieval product-fact records."""
    rows: list[dict[str, Any]] = []
    for document_id in ("3422fc7d2d8aad23", "389128677e1eb090"):
        path = root / "data" / "data_chunking" / "records" / f"{document_id}.jsonl"
        if not path.is_file():
            continue
        for line in path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            chunk = json.loads(line)
            try:
                fields = json.loads(chunk.get("text", "{}"))
            except json.JSONDecodeError:
                continue
            raw_number = str(fields.get("HF_FNCLTY_MTRAL_RCOGN_NO") or "").strip()
            match = re.fullmatch(r"(?:New\s*)?(\d{4})\s*-\s*(\d+)\s*호?", raw_number, re.I)
            number = f"{match.group(1)}-{int(match.group(2))}" if match else ""
            if number in {"2007-10", "2007-11", "2007-13", "2007-7", "2008-52", "2010-40", "2019-11", "2019-2"}:
                continue
            claim = str(fields.get("PRIMARY_FNCLTY") or fields.get("FNCLTY_CN") or "").strip()
            name = str(fields.get("RAWMTRL_NM") or fields.get("APLC_RAWMTRL_NM") or "").strip()
            if number and claim and name:
                rows.append({"chunk": chunk, "recognitionNo": number, "claim": claim, "name": name})
    unique = {row["chunk"]["chunk_id"]: row for row in rows}
    return list(unique.values())[:limit]


def build_new_source_candidates(root: Path, existing: list[dict[str, Any]], count: int) -> list[dict[str, Any]]:
    """Select genuinely new law/appendix/case chunks instead of only paraphrasing."""
    chunks = load_chunk_rows(root)
    existing_ids = {
        cid for row in existing for cid in row.get("answer", {}).get("relevant_chunk_ids", [])
    }
    buckets = {
        "LAW_ARTICLE": ["article", "paragraph"],
        "DECREE_APPENDIX": ["appendix", "item", "subitem"],
        "CASE": ["case"],
    }
    source_count = max(0, count - 20)
    targets = {"LAW_ARTICLE": source_count // 3, "DECREE_APPENDIX": source_count // 3,
               "CASE": source_count - 2 * (source_count // 3)}
    selected: list[dict[str, Any]] = []
    used_docs: set[str] = set()
    for kind, types in buckets.items():
        pool = [c for c in chunks if c.get("chunk_type") in types
                and c.get("chunk_id") not in existing_ids
                and str(c.get("text", "")).strip()
                and len(str(c.get("text", "")).strip()) >= 12]
        # 문서가 한 종류로 쏠리지 않도록 문서별 첫 후보를 우선 선택한다.
        pool.sort(key=lambda c: (c.get("document_id", ""), c.get("chunk_id", "")))
        chosen = []
        for row in pool:
            if row.get("document_id") not in used_docs:
                chosen.append(row)
                used_docs.add(row.get("document_id"))
            if len(chosen) >= targets[kind]:
                break
        if len(chosen) < targets[kind]:
            chosen.extend([x for x in pool if x not in chosen][:targets[kind] - len(chosen)])
        for chunk in chosen:
            selected.append({"kind": kind, "chunk": chunk})
    selected = selected[:count]
    out = []
    for offset, item in enumerate(selected, 1):
        chunk = item["chunk"]
        kind = item["kind"]
        cid = chunk["chunk_id"]
        text = " ".join(str(chunk.get("text", "")).split())
        excerpt = text[:80] + ("…" if len(text) > 80 else "")
        # 한 문장을 반복 생성하지 않고, v2의 질의 의도·근거 범위를
        # 유지하면서 검색자가 실제로 입력할 법한 표현을 순환시킨다.
        query_templates = {
            "LAW_ARTICLE": [
                "이 청크가 근거로 삼는 법률의 조문 번호와 원문을 찾아주세요.",
                "해당 표시·광고 행위에 적용되는 법 조항을 검색해주세요.",
                "법령 원문에서 이 사안의 금지·제한 근거가 되는 부분을 찾아주세요.",
                "이 질의에 답할 때 인용해야 할 현행 법률 조문은 무엇인가요?",
                "관련 법률의 정확한 조·항·호와 근거 문구를 확인해주세요.",
                "표시 또는 광고 기준의 법적 근거가 있는 조문을 찾아주세요.",
            ],
            "DECREE_APPENDIX": [
                "이 사안과 관련된 시행령 또는 별표의 세부 기준 원문을 찾아주세요.",
                "법령의 하위 기준에서 해당 표시·광고 요건이 적힌 항목을 검색해주세요.",
                "관련 별표의 품목·표현 기준과 정확한 위치를 알려주세요.",
                "시행령·시행규칙·별표 중 이 판단에 필요한 세부 근거를 찾아주세요.",
                "해당 기준이 있는 별표 번호와 원문을 확인해주세요.",
                "상위 법률을 구체화하는 하위 규정의 관련 항목을 검색해주세요.",
            ],
            "CASE": [
                "이 청크에 해당하는 처분 사례의 원문과 출처를 찾아주세요.",
                "유사한 식품 표시·광고 처분 사례가 있으면 원문 근거를 검색해주세요.",
                "행정처분 또는 사례 문서에서 관련 판단 부분을 찾아주세요.",
                "이 사안과 연결되는 공개 처분 사례의 문서와 청크를 확인해주세요.",
                "사례 원문에서 위반 사실과 처분 근거가 적힌 부분을 찾아주세요.",
                "관련 사건·처분 기록의 정확한 출처와 원문 위치를 알려주세요.",
            ],
        }
        query_types = {"LAW_ARTICLE": "법령 조문", "DECREE_APPENDIX": "시행령·별표", "CASE": "처분·사례 원문"}
        query_template = query_templates[kind][(offset - 1) % len(query_templates[kind])]
        document_hint = Path(str(chunk.get("source_path", ""))).stem or str(chunk.get("document_id", "공개 원문"))
        locator_hint = str(chunk.get("source_span") or "해당 위치")
        query = f"문서 '{document_hint}', 위치 단서 '{locator_hint}'를 바탕으로 {query_template}"
        # 신규 CASE 구간(현재 출력 기준 67~80번)은 내부 데이터 용어가 아니라
        # 실제 사용자가 처분 사례를 찾을 때 사용할 법한 자연어로 구성한다.
        if kind == "CASE":
            natural_case_queries = [
                "최근 식품 표시·광고 위반으로 처분된 사례를 찾아주세요.",
                "온라인에서 식품을 광고하다가 행정처분된 사례가 있나요?",
                "건강기능식품을 잘못 광고해 문제가 된 실제 사례를 보여주세요.",
                "식품 광고 위반 사례에서 어떤 처분을 받았는지 알려주세요.",
                "식품 표시를 잘못해서 적발된 행정처분 사례를 검색해주세요.",
                "소비자를 오인시킬 수 있는 식품 광고로 처분된 사례가 궁금합니다.",
                "식품 광고 관련 행정처분 원문과 처분 결과를 찾아주세요.",
                "인터넷 식품 판매·광고와 관련된 처분 사례를 확인해주세요.",
                "건강기능식품 표시·광고 위반으로 적발된 사례를 찾아주세요.",
                "식품 표시나 광고 기준을 어겨 처분받은 사업자 사례가 있나요?",
                "최근 공개된 식품 표시·광고 처분 사례의 위반 내용이 궁금합니다.",
                "식품 광고를 법에 맞지 않게 해서 제재받은 사례를 보여주세요.",
                "식품 표시·광고 관련 행정처분 결정문 원문을 검색해주세요.",
                "비슷한 식품 광고를 해도 되는지 판단할 수 있는 처분 사례를 찾아주세요.",
            ]
            case_hint = ""
            try:
                case_fields = json.loads(str(chunk.get("text", "{}")))
                decision_date = str(case_fields.get("DSPS_DCSNDT") or "")[:4]
                industry = str(case_fields.get("INDUTY_CD_NM") or "").strip()
                if decision_date.isdigit():
                    case_hint = f"{decision_date}년 {industry or '식품 분야'} 처분 사례 중 "
            except json.JSONDecodeError:
                pass
            query = case_hint + natural_case_queries[(offset - 27) % len(natural_case_queries)]
        evidence_item = {
            "evidence_id": f"{cid}-E01",
            "kind": kind,
            "document_title": Path(str(chunk.get("source_path", ""))).name or chunk.get("document_id"),
            "title": Path(str(chunk.get("source_path", ""))).name or chunk.get("document_id"),
            "provision_or_locator": chunk.get("source_span"),
            "quote": text,
            "relevant_chunk_ids": [cid],
            "sourceRef": {
                "pathOrUrl": "data/data_chunking/text_chunks.jsonl",
                "documentId": chunk.get("document_id"),
                "chunkId": cid,
                "locator": chunk.get("source_span"),
            },
        }
        out.append({
            "record_type": "search_evaluation_case",
            "case_id": f"SNEW{offset:03d}",
            "source_case_id": f"CORPUS-{kind}-{offset:03d}",
            "query_type": query_types[kind],
            "query": query,
            "advertisement_copy": None,
            "violation_expression": None,
            "answer": {
                "document_title": Path(str(chunk.get("source_path", ""))).name or chunk.get("document_id"),
                "legal_provision": chunk.get("source_span"),
                "citation": text,
                "source_locations": [{
                    "chunk_id": cid,
                    "source_page": chunk.get("source_page"),
                    "source_span": chunk.get("source_span"),
                    "source_path": "data/data_chunking/text_chunks.jsonl",
                }],
                "relevant_chunk_ids": [cid],
                "allowed_answer_chunk_ids": [],
            },
            "requiredEvidence": [evidence_item],
            "supportingEvidence": [],
            "evidence_summary": text[:300],
            "expected_search_result": f"{cid} 청크를 상위 검색 결과에 반환",
            "evaluation_rule": {"hit_definition": "필수 chunk_id가 top-k에 포함되면 hit", "metrics": ["Hit@1", "Hit@5", "Hit@10", "Recall@5"]},
            "group_id": f"G-NEW-{kind}-{offset:03d}",
            "difficulty": "HARD" if kind == "CASE" else ("MEDIUM" if kind == "DECREE_APPENDIX" else "EASY"),
            "status": "DRAFT",
            "reviewStatus": "DRAFT",
            "needs_human_review": True,
            "review": {"independent_reviewer_required": True, "review_status": "PENDING", "reviewed_at": None, "review_note": "신규 원문 근거 후보. 독립 검수 필요."},
            "index_snapshot": "UNVERIFIED|not-available|not-available|unknown",
            "granularity": "EXACT",
            "hold_reason": "신규 원문·검색 의도·청크 매핑 독립 검수 필요",
            "source_type": kind,
        })
    facts = load_product_fact_rows(root, limit=10)
    product_queries = [
        "인정번호 {no}에 해당하는 원료의 공식 기능성 내용을 찾아주세요.",
        "인정번호 {no}의 제품·원료명과 인정된 기능성을 확인해주세요.",
        "이 인정번호 {no}가 어떤 건강기능식품 기능성을 의미하는지 검색해주세요.",
        "인정번호 {no}에 기록된 기능성 및 원료 사실을 원문에서 찾아주세요.",
        "{no} 인정 제품의 공식 기능성 문구와 출처를 알려주세요.",
    ]
    multi_queries = [
        "인정번호 {no}의 기능성 사실과 이를 뒷받침하는 법령 근거를 함께 찾아주세요.",
        "{no} 제품 사실에 적용할 법적 기준과 원료 기능성 원문을 함께 검색해주세요.",
        "인정번호 {no}의 공식 기능성과 관련 법령 조항을 각각 확인해주세요.",
        "제품 사실과 표시·광고 판단에 필요한 법령 근거를 복수 출처로 찾아주세요.",
        "{no}의 원료 기능성 기록과 관련 규정 원문을 연결해 검색해주세요.",
    ]
    law = next((x for x in chunks if x.get("chunk_type") in {"article", "paragraph"}
                and x.get("chunk_id") not in existing_ids), None)
    for i, fact in enumerate(facts, 1):
        chunk = fact["chunk"]
        cid = chunk["chunk_id"]
        ref = {"pathOrUrl": "data/data_chunking/records/" + Path(str(chunk.get("source_path", ""))).name,
               "documentId": chunk.get("document_id"), "chunkId": cid, "locator": chunk.get("source_span")}
        ev = {"evidence_id": f"{cid}-FACT", "kind": "PRODUCT_FACT", "document_title": Path(str(chunk.get("source_path", ""))).name,
              "provision_or_locator": chunk.get("source_span"), "quote": fact["claim"], "relevant_chunk_ids": [cid], "sourceRef": ref}
        base = {"record_type": "search_evaluation_case", "case_id": f"SFACT{i:03d}", "source_case_id": f"PRODUCT-FACT-{i:03d}",
                "query_type": "제품 사실", "queryType": "PRODUCT_FACT", "queryIntent": "LOOKUP_PRODUCT_FACT",
                "queryPerspective": "PRODUCT", "evidenceShape": "PRODUCT_FACT_ONLY",
                "query": product_queries[(i - 1) % len(product_queries)].format(no=fact["recognitionNo"]),
                "productCategory": "HEALTH_FUNCTIONAL_FOOD", "recognitionNo": fact["recognitionNo"],
                "answer": {"document_title": ev["document_title"], "citation": fact["recognitionNo"], "source_locations": [ref], "relevant_chunk_ids": [cid], "allowed_answer_chunk_ids": []},
                "requiredEvidence": [ev], "supportingEvidence": [], "group_id": f"G-PRODUCT-{i:03d}", "source_type": "PRODUCT_FACT",
                "status": "DRAFT", "reviewStatus": "DRAFT", "needs_human_review": True,
                "review": {"independent_reviewer_required": True, "review_status": "PENDING", "reviewed_at": None, "review_note": "제품 사실·인정번호·원료 기능성 독립 검수 필요."},
                "sourceDiversity": "PRODUCT_FACT_RECORD", "generationMethod": "PRODUCT_FACT_RECORD_LOOKUP",
                "index_snapshot": "UNVERIFIED|not-available|not-available|unknown", "granularity": "EXACT"}
        out.append(base)
        if law is not None:
            lcid = law["chunk_id"]
            lref = {"pathOrUrl": "data/data_chunking/text_chunks.jsonl", "documentId": law.get("document_id"), "chunkId": lcid, "locator": law.get("source_span")}
            lev = {"evidence_id": f"{lcid}-LAW", "kind": "LAW", "document_title": Path(str(law.get("source_path", ""))).name,
                   "provision_or_locator": law.get("source_span"), "quote": law.get("text"), "relevant_chunk_ids": [lcid], "sourceRef": lref}
            multi = copy.deepcopy(base)
            multi.update({"case_id": f"SMULTI{i:03d}", "source_case_id": f"MULTI-EVIDENCE-{i:03d}", "query_type": "복수 근거 검색",
                          "queryType": "MULTI_EVIDENCE", "queryIntent": "COMBINE_REQUIRED_EVIDENCE", "queryPerspective": "PRODUCT_AND_LEGAL",
                          "evidenceShape": "PRODUCT_AND_LAW", "requiresMultipleEvidence": True,
                          "query": multi_queries[(i - 1) % len(multi_queries)].format(no=fact["recognitionNo"]),
                          "group_id": f"G-MULTI-{i:03d}", "source_type": "MULTI_EVIDENCE", "sourceDiversity": "PRODUCT_AND_LAW",
                          "generationMethod": "PRODUCT_FACT_PLUS_LAW_COMBINATION"})
            multi["answer"]["document_title"] = "제품 사실 및 법령 원문"
            multi["answer"]["source_locations"] = [ref, lref]
            multi["answer"]["relevant_chunk_ids"] = [cid, lcid]
            multi["requiredEvidence"] = [ev, lev]
            multi["review"]["review_note"] = "제품 사실과 법령 근거의 결합 필요성을 독립 검수."
            out.append(multi)
    return out[:count]


def add_query_metadata(rows: list[dict[str, Any]]) -> None:
    """Add query type, intent, evidence shape and provenance dimensions."""
    for index, row in enumerate(rows):
        source_type = row.get("source_type")
        if source_type == "CASE":
            values = ("CASE_ORIGINAL", "LOCATE_CASE_SOURCE", "CASE_ORIGINAL", "CASE_ONLY")
        elif source_type == "DECREE_APPENDIX":
            values = ("APPENDIX", "LOCATE_SPECIFIC_RULE", "LEGAL_PROVISION", "LAW_AND_APPENDIX")
        elif source_type == "LAW_ARTICLE":
            values = ("LAW_ARTICLE", "LOCATE_PROVISION", "LEGAL_PROVISION", "LAW_ONLY")
        else:
            values = (("LAW_ARTICLE", "APPENDIX", "CASE_ORIGINAL", "SOURCE_TRACE")[index % 4],
                      ("LOCATE_PROVISION", "LOCATE_SPECIFIC_RULE", "LOCATE_CASE_SOURCE", "TRACE_SOURCE")[index % 4],
                      "ADVERTISEMENT" if row.get("advertisement_copy") else "LEGAL_PROVISION",
                      ("LAW_ONLY", "LAW_AND_APPENDIX", "CASE_ONLY", "SOURCE_ONLY")[index % 4])
        row["queryType"] = row.get("queryType", values[0])
        row["queryIntent"] = row.get("queryIntent", values[1])
        row["queryPerspective"] = row.get("queryPerspective", values[2])
        row["evidenceShape"] = row.get("evidenceShape", values[3])
        row["requiresMultipleEvidence"] = bool(row.get("requiresMultipleEvidence", False))
        row["requiresDateReasoning"] = bool(row.get("requiresDateReasoning", values[0] == "SOURCE_TRACE"))
        row["sourceDiversity"] = row.get("sourceDiversity", "NEW_DOCUMENT" if source_type else "EXISTING_BASELINE")
        row["generationMethod"] = row.get("generationMethod", "CORPUS_CHUNK_TEMPLATE_PLUS_REVIEW" if source_type else "EXISTING_REVIEWED_BASELINE")
        row["difficulty_review_required"] = True


def apply_hold_gates(rows: list[dict[str, Any]]) -> None:
    for row in rows:
        answer = row.get("answer", {})
        evidence = row.get("requiredEvidence") or row.get("required_evidence_units") or answer.get("source_locations", [])
        reasons = list(row.get("hold_reasons") or [])
        if not answer.get("relevant_chunk_ids") or not evidence:
            reasons.append("필수 근거 또는 relevant_chunk_ids 누락")
        if row.get("indexSnapshot", "").startswith("UNVERIFIED") and row.get("datasetRole") == "NEW_CANDIDATE":
            reasons.append("인덱스 스냅샷 미확정: 실제 색인에서 relevantChunkIds 재확인 필요")
        if row.get("evaluationType") == "MULTI_EVIDENCE":
            if len(row.get("requiredEvidence", [])) < 2:
                reasons.append("MULTI_EVIDENCE인데 필수 근거가 2개 미만")
            reasons.append("복수 근거가 실제로 모두 필요한지 독립 검수 필요")
        if row.get("queryType") == "CASE" and row.get("queryPerspective") in {"ADVERTISEMENT", "ADVERTISEMENT_AND_LEGAL"}:
            if not row.get("advertisement_copy") or not row.get("productCategory"):
                reasons.append("광고 기반 사례 질의의 advertisement_copy/productCategory 확인 필요")
        if reasons:
            row["status"] = "HOLD"
            row["reviewStatus"] = "HOLD"
            row["hold_reason"] = "; ".join(dict.fromkeys(reasons))
            row["hold_reasons"] = list(dict.fromkeys(reasons))


def normalize_v2_record(row: dict[str, Any], position: int) -> None:
    """Project legacy/generated records onto the common golden-set v2 contract."""
    answer = row.setdefault("answer", {})
    case_id = str(row.get("id") or row.get("case_id") or f"S{position:04d}")
    row["id"] = case_id
    row["case_id"] = case_id
    group = str(row.get("groupId") or row.get("group_id") or f"G-SEARCH-{position:04d}")
    row["groupId"] = group
    row["group_id"] = group
    chunk_ids = list(dict.fromkeys(answer.get("relevant_chunk_ids", [])))
    locations = answer.get("source_locations", [])
    first = locations[0] if locations else {}
    source_ref = {
        "pathOrUrl": first.get("source_path") or first.get("pathOrUrl") or "data/data_chunking/text_chunks.jsonl",
        "documentId": first.get("document_id") or first.get("documentId") or (chunk_ids[0].split(":", 1)[0] if chunk_ids else None),
        "chunkId": first.get("chunk_id") or first.get("chunkId") or (chunk_ids[0] if chunk_ids else None),
        "locator": first.get("source_span") or first.get("locator"),
        "documentVersion": first.get("document_version") or first.get("documentVersion"),
    }
    if not source_ref["chunkId"] and chunk_ids:
        source_ref["chunkId"] = chunk_ids[0]
    if not source_ref["documentId"] and source_ref["chunkId"]:
        source_ref["documentId"] = str(source_ref["chunkId"]).split(":", 1)[0]
    if not source_ref["locator"]:
        source_ref["locator"] = answer.get("legal_provision") or answer.get("source_span")
    row["sourceId"] = row.get("sourceId") or (f"{source_ref['documentId']}#{source_ref['chunkId']}" if source_ref["chunkId"] else case_id)
    row["sourceType"] = row.get("sourceType") or ("PUBLIC_DOCUMENT" if row.get("source_type") != "PRODUCT_FACT" else "PUBLIC_PRODUCT_FACT")
    row["sourceRef"] = source_ref
    is_baseline = row.get("sourceDiversity") == "EXISTING_BASELINE" or row.get("generationMethod") == "EXISTING_REVIEWED_BASELINE"
    row["datasetRole"] = "BASELINE" if is_baseline else "NEW_CANDIDATE"
    row["releaseRole"] = row["datasetRole"]
    row["reviewStatus"] = row.get("reviewStatus") or row.get("status") or "DRAFT"
    row["status"] = row["reviewStatus"]
    row["labeler"] = row.get("labeler")
    row["reviewer"] = row.get("reviewer")
    row["reviewedAt"] = row.get("reviewedAt")
    row["guidelineVersion"] = "v2.0"
    type_map = {"LAW_ARTICLE": "LAW", "DECREE_ARTICLE": "DECREE_APPENDIX", "APPENDIX": "DECREE_APPENDIX",
                "CASE_ORIGINAL": "CASE", "PRODUCT_FACT": "PRODUCT_FACT", "MULTI_EVIDENCE": "PRODUCT_FACT"}
    original_source = str(row.get("source_case_id", ""))
    if is_baseline and original_source in {"Q01", "Q02"}:
        canonical_type = "LAW"
    elif is_baseline and original_source == "Q03":
        canonical_type = "DECREE_APPENDIX"
    elif is_baseline and original_source in {"Q04", "Q05"}:
        canonical_type = "CASE"
    else:
        canonical_type = type_map.get(row.get("queryType"), row.get("queryType") or "LAW")
    row["queryType"] = canonical_type
    row["evaluationType"] = row.get("queryType") if row.get("queryType") != "PRODUCT_FACT" else row.get("queryType")
    if row.get("evidenceShape") == "PRODUCT_AND_LAW" or row.get("requiresMultipleEvidence"):
        row["evaluationType"] = "MULTI_EVIDENCE"
    row["productCategory"] = row.get("productCategory")
    row["asOfDate"] = row.get("asOfDate")
    row["indexSnapshot"] = row.get("indexSnapshot") or row.get("index_snapshot") or "UNVERIFIED|not-available|not-available|unknown"
    row["granularity"] = row.get("granularity") or "EXACT"
    normalized_evidence = []
    source_evidence = row.get("requiredEvidence") or row.get("required_evidence_units") or []
    if not source_evidence and locations:
        source_evidence = locations
    for n, item in enumerate(source_evidence, 1):
        ref = item.get("sourceRef") or item
        ids = item.get("relevantChunkIds") or item.get("relevant_chunk_ids") or item.get("chunk_ids") or []
        if not ids and (ref.get("chunkId") or ref.get("chunk_id")):
            ids = [ref.get("chunkId") or ref.get("chunk_id")]
        normalized_evidence.append({
            "id": item.get("id") or item.get("evidence_id") or f"{case_id}-E{n:02d}",
            "kind": item.get("kind") or "LAW",
            "documentTitle": item.get("documentTitle") or item.get("document_title") or answer.get("document_title"),
            "provisionOrLocator": item.get("provisionOrLocator") or item.get("provision_or_locator") or item.get("legal_provision") or answer.get("legal_provision"),
            "version": item.get("version"),
            "effectiveFrom": item.get("effectiveFrom") or item.get("effective_from"),
            "quote": item.get("quote") or item.get("citation") or answer.get("citation") or "",
            "sourceRef": {
                "pathOrUrl": ref.get("pathOrUrl") or ref.get("source_path") or "data/data_chunking/text_chunks.jsonl",
                "documentId": ref.get("documentId") or ref.get("document_id") or (ids[0].split(":", 1)[0] if ids else None),
                "chunkId": ref.get("chunkId") or ref.get("chunk_id") or (ids[0] if ids else None),
                "locator": ref.get("locator") or ref.get("source_span"),
                "documentVersion": ref.get("documentVersion") or ref.get("document_version"),
            },
            "relevantChunkIds": list(dict.fromkeys(ids)),
            "acceptableChunkIds": list(dict.fromkeys(item.get("acceptableChunkIds") or item.get("allowed_answer_chunk_ids") or [])),
        })
    row["requiredEvidence"] = normalized_evidence
    row["supportingEvidence"] = row.get("supportingEvidence") or []
    row["v2Normalization"] = "common_평가_골든셋_라벨링_기준_v2"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", help="기존 40건 JSONL 경로")
    parser.add_argument("--schema", help="test_approved.jsonl 경로. 생략 시 자동 탐색")
    parser.add_argument("--output", help="100건 후보 JSONL 출력 경로")
    args = parser.parse_args()

    root = repo_root()
    source = resolve_path(
        args.source,
        root / "data" / "data_evaluation" / "검색_평가셋_40건_v2.jsonl",
    )
    output = resolve_path(
        args.output,
        root / "data" / "data_evaluation" / "검색_평가셋_100건_candidates.jsonl",
    )
    schema_path, schema = find_schema(args.schema, source)
    source_rows = case_records(read_jsonl(source))
    if len(source_rows) != 40:
        raise ValueError(f"기존 검색 평가셋은 40건이어야 합니다: {len(source_rows)}건")

    seen = {case_key(row) for row in source_rows}
    rows = [copy.deepcopy(row) for row in source_rows]
    for index, row in enumerate(rows, 1):
        row["case_id"] = f"S{index:04d}"
        row["id"] = row.get("id", row["case_id"])
        row["source_case_id"] = row.get("source_case_id", row.get("case_id"))
        row["status"] = "DRAFT"
        row["reviewStatus"] = "DRAFT"
        row["needs_human_review"] = True

    # 기존 40건은 기준선으로 보존하고, 신규 60건은 청크 원장에서 실제로
    # 다른 법령·별표·처분 사례 원문을 선별한다.
    new_source_rows = build_new_source_candidates(root, source_rows, TARGET_COUNT - len(rows))
    for offset, candidate in enumerate(new_source_rows, 41):
        candidate["id"] = f"S{offset:04d}"
        candidate["case_id"] = candidate["id"]
        candidate["source_case_id"] = candidate.get("source_case_id", candidate["id"])
        candidate["group_id"] = f"G-NEW-{offset:04d}"
        candidate["groupId"] = candidate["group_id"]
        candidate = make_candidate(candidate, offset, offset - 41, schema)
        rows.append(candidate)
    if len(rows) < TARGET_COUNT:
        raise RuntimeError("질의 변형만으로 100건을 만들 수 없습니다. --source에 신규 사례를 추가하세요.")

    # 기존 40건도 후보 릴리스의 상태·스키마를 통일한다.
    for row in rows[:40]:
        if schema:
            for key, value in schema.items():
                row.setdefault(key, copy.deepcopy(value))
        row["status"] = "DRAFT"
        row["reviewStatus"] = "DRAFT"
        row["needs_human_review"] = True
        row["reviewer"] = None
        row["reviewedAt"] = None
        row["split"] = "validation"

    add_query_metadata(rows)
    for position, row in enumerate(rows, 1):
        normalize_v2_record(row, position)
    apply_hold_gates(rows)
    assign_difficulties(rows)
    validate(rows, schema)
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("w", encoding="utf-8", newline="\n") as stream:
        for row in rows:
            stream.write(json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n")

    summary = {
        "record_type": "search_golden_candidate_generation_summary",
        "schema": "test_approved.jsonl compatible fields when supplied",
        "source": str(source),
        "schema_source": str(schema_path) if schema_path else None,
        "output": str(output),
        "candidate_count": len(rows),
        "existing_count": 40,
        "generated_count": len(rows) - 40,
        "difficulty_counts": {label: sum(row.get("difficulty") == label for row in rows)
                               for label in DIFFICULTY_TARGETS},
        "query_type_counts": {label: sum(row.get("queryType") == label for row in rows)
                               for label in ["LAW_ARTICLE", "DECREE_ARTICLE", "APPENDIX", "CASE_ORIGINAL", "PRODUCT_FACT", "SOURCE_TRACE", "MULTI_EVIDENCE"]},
        "status": "DRAFT",
        "independent_review_required": True,
        "note": "자동 생성 후보이며 사람 검수 전에는 GOLD/공식 점수로 사용할 수 없음",
    }
    summary_path = output.with_name(output.stem + "_summary.json")
    summary_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"생성 완료: {output}")
    print(f"후보 수: {len(rows)}건 (기존 40건 + 신규 {len(rows) - 40}건)")
    print(f"스키마: {schema_path if schema_path else 'test_approved.jsonl 미발견; 기존 레코드 구조 사용'}")
    print(f"요약: {summary_path}")


if __name__ == "__main__":
    main()
