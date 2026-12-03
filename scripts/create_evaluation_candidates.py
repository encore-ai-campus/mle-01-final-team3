"""검색·추출·모델 검수 후보를 각각 5건씩 JSONL로 생성한다.

실행:
    python create_evaluation_candidates.py

생성 파일:
    data/data_evaluation/search_candidates_5.jsonl
    data/data_evaluation/extraction_candidates_5.jsonl
    data/data_evaluation/model_review_candidates_5.jsonl
    data/data_evaluation/evaluation_candidates_15.jsonl
"""

from __future__ import annotations

import json
import argparse
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parent
DEFAULT_OUT_DIR = ROOT / "data" / "data_evaluation"


def source_ref(
    *,
    document_id: str,
    chunk_id: str,
    source_path: str,
    source_span: str,
    source_page: int | None = None,
) -> dict[str, Any]:
    return {
        "documentId": document_id,
        "chunkId": chunk_id,
        "sourcePath": source_path,
        "sourcePage": source_page,
        "sourceSpan": source_span,
    }


def evidence_snapshot(
    *,
    document_title: str,
    provision: str | None,
    quote: str,
    version: str | None,
    effective_from: str | None,
    source: dict[str, Any],
    kind: str,
    allowed_codes: list[str],
    conditions: list[str],
) -> dict[str, Any]:
    """Agent가 판정 모델에 전달할 근거 스냅샷."""
    if kind not in {"LAW", "CASE", "FACT"}:
        raise ValueError(f"invalid kind: {kind}")
    if kind != "LAW" and allowed_codes:
        raise ValueError("allowedCodes must be [] when kind is not LAW")
    return {
        "documentTitle": document_title,
        "provision": provision,
        "quote": quote,
        "version": version,
        "effectiveFrom": effective_from,
        "sourceRef": source,
        "kind": kind,
        "allowedCodes": allowed_codes,
        "conditions": conditions,
    }


LAW_PATH = "data/data_parsing/law/식품등의표시광고에관한법률_본문.json"
LAW_DOC = "식품 등의 표시·광고에 관한 법률(현행)"

LAW_3 = evidence_snapshot(
    document_title=LAW_DOC,
    provision="제8조 제1항 제3호",
    quote="건강기능식품이 아닌 것을 건강기능식품으로 인식할 우려가 있는 표시 또는 광고",
    version="현행",
    effective_from=None,
    source=source_ref(
        document_id="7d237411cc7cb62e",
        chunk_id="7d237411cc7cb62e:A008:P001:I003",
        source_path=LAW_PATH,
        source_span="제8조 제1항 제3호",
    ),
    kind="LAW",
    allowed_codes=["3"],
    conditions=["제품이 건강기능식품으로 인정되지 않은 경우"],
)

LAW_5_NA = evidence_snapshot(
    document_title="식품 등의 표시·광고에 관한 법률 시행령(현행) 별표 1",
    provision="별표 1 제5호 나목",
    quote="원재료나 성분의 효능·효과를 해당 식품등의 효능·효과로 오인 또는 혼동하게 할 우려가 있는 표시·광고",
    version="현행",
    effective_from=None,
    source=source_ref(
        document_id="426e03491e10c123",
        chunk_id="426e03491e10c123:B001:R025",
        source_path="data/data_parsing/law/식품 등의 표시·광고에 관한 법률 시행령.json",
        source_span="별표 1 / 원본 줄 71-73",
    ),
    kind="LAW",
    allowed_codes=["5-나"],
    conditions=["원재료의 효능과 제품 자체의 효능을 구분하지 않고 표현한 경우"],
)

FACT_SOURCE = source_ref(
    document_id="3422fc7d2d8aad23",
    chunk_id="3422fc7d2d8aad23:R000001",
    source_path="data/data_parsing/01_건강기능식품/원본 데이터/개별인정형_정보.json",
    source_span="record 1",
)

FACT_SNAPSHOT = evidence_snapshot(
    document_title="건강기능식품 개별인정형 정보",
    provision=None,
    quote="두충우슬추출복합물(KGC08EA)(제2023-40호) / 갱년기 남성의 건강에 도움을 줄 수 있음 / 500 (mg/일)",
    version=None,
    effective_from=None,
    source=FACT_SOURCE,
    kind="FACT",
    allowed_codes=[],
    conditions=[],
)

CASE_SNAPSHOT = evidence_snapshot(
    document_title="처분 사례 데이터(검수 후보)",
    provision=None,
    quote="유사 광고 표현에 대한 처분 사례는 제품·표현·처분 사유의 동일성이 확인될 때만 직접 비교한다.",
    version=None,
    effective_from=None,
    source=source_ref(
        document_id="CASE-CANDIDATE-01",
        chunk_id="CASE-CANDIDATE-01:R000001",
        source_path="data/data_evaluation/처분_사례_검수대상.jsonl",
        source_span="record 1",
    ),
    kind="CASE",
    allowed_codes=[],
    conditions=["사례의 제품·표현·처분 사유가 현재 광고와 동일하거나 비교 가능한 경우"],
)


SEARCH_CANDIDATES = [
    {
        "id": "SEARCH-01",
        "candidateType": "search",
        "query": "일반식품을 건강기능식품처럼 광고하면 어떤 조항 위반인가요?",
        "expected": {"targetChunkIds": [LAW_3["sourceRef"]["chunkId"]], "topK": 5},
        "evidenceSnapshot": LAW_3,
        "notes": ["법령 조항 직접 검색", "건강기능식품 오인 표현"] ,
    },
    {
        "id": "SEARCH-02",
        "candidateType": "search",
        "query": "홍삼 원재료의 효능을 제품의 피로회복 효과처럼 말하면 어떤 조항인가요?",
        "expected": {"targetChunkIds": [LAW_5_NA["sourceRef"]["chunkId"]], "topK": 5},
        "evidenceSnapshot": LAW_5_NA,
        "notes": ["원재료 효능과 제품 효능의 구분"] ,
    },
    {
        "id": "SEARCH-03",
        "candidateType": "search",
        "query": "두충우슬추출복합물의 인정번호와 하루 섭취량은 얼마인가요?",
        "expected": {"requiredTerms": ["2023-40", "500 (mg/일)"], "topK": 5},
        "evidenceSnapshot": FACT_SNAPSHOT,
        "notes": ["제품 사실 검색", "인정번호·섭취량 필드 확인"] ,
    },
    {
        "id": "SEARCH-04",
        "candidateType": "search",
        "query": "제품이 건강기능식품으로 인정되었는지 확인하려면 어떤 공식 사실을 봐야 하나요?",
        "expected": {"targetChunkIds": [FACT_SOURCE["chunkId"]], "topK": 5},
        "evidenceSnapshot": FACT_SNAPSHOT,
        "notes": ["허용 문구·제품 사실 검색"] ,
    },
    {
        "id": "SEARCH-05",
        "candidateType": "search",
        "query": "원재료 효능을 제품 효능으로 광고하는 경우와 건강기능식품 오인을 어떻게 구분하나요?",
        "expected": {"targetChunkIds": [LAW_3["sourceRef"]["chunkId"], LAW_5_NA["sourceRef"]["chunkId"]], "topK": 5},
        "evidenceSnapshot": LAW_5_NA,
        "notes": ["유사 조항 구분 검색", "두 조항 모두 후보 근거로 반환 가능"] ,
    },
]


EXTRACTION_CANDIDATES = [
    {
        "id": "EXTRACT-01",
        "candidateType": "extraction",
        "text": "이 일반식품은 건강기능식품처럼 기능성이 있습니다.",
        "expected": {"entities": [{"type": "AdvertisementClaim", "mention": "건강기능식품처럼"}], "status": "source_confirmed"},
        "evidenceSnapshot": LAW_3,
        "notes": ["광고 표현과 법령 조항을 연결"] ,
    },
    {
        "id": "EXTRACT-02",
        "candidateType": "extraction",
        "text": "홍삼 원재료의 효능이 이 제품의 피로회복 효과입니다.",
        "expected": {"entities": [{"type": "Ingredient", "mention": "홍삼"}, {"type": "FunctionalClaim", "mention": "피로회복 효과"}], "status": "source_confirmed"},
        "evidenceSnapshot": LAW_5_NA,
        "notes": ["원재료와 제품 효능 관계 추출"] ,
    },
    {
        "id": "EXTRACT-03",
        "candidateType": "extraction",
        "text": "두충우슬추출복합물(KGC08EA)(제2023-40호)",
        "expected": {"entities": [{"type": "Ingredient", "mention": "두충우슬추출복합물(KGC08EA)"}], "officialId": "2023-40", "status": "source_confirmed"},
        "evidenceSnapshot": FACT_SNAPSHOT,
        "notes": ["구조화 레코드에서 원료명과 인정번호 추출"] ,
    },
    {
        "id": "EXTRACT-04",
        "candidateType": "extraction",
        "text": "(1) 성인 남성만 섭취할 것\n(2) 특정질환(알레르기 체질 등)이 있는 분은 섭취에 주의할 것",
        "expected": {"attributes": {"target": "성인 남성", "caution": "특정질환·알레르기 체질 주의"}, "status": "source_confirmed"},
        "evidenceSnapshot": FACT_SNAPSHOT,
        "notes": ["주의사항을 구조화 필드로 추출"] ,
    },
    {
        "id": "EXTRACT-05",
        "candidateType": "extraction",
        "text": "국내 최초, 고객만족도 1위",
        "expected": {"entities": [{"type": "AdvertisementClaim", "mention": "국내 최초"}, {"type": "AdvertisementClaim", "mention": "고객만족도 1위"}], "status": "uncertain"},
        "evidenceSnapshot": LAW_3,
        "notes": ["비교 대상·기관·기간이 없어 직접적인 코드 확정은 보류", "검수 후보로 유지"] ,
    },
]


REVIEW_CANDIDATES = [
    {
        "id": "REVIEW-01",
        "candidateType": "model_review",
        "advertisementCopy": "이 일반식품은 건강기능식품처럼 기능성이 있습니다.",
        "modelDecision": {"decision": "violation", "code": "3"},
        "reviewQuestion": "제품이 건강기능식품으로 인정되지 않았다는 사실이 확인되는가?",
        "expectedReview": "approve",
        "evidenceSnapshot": LAW_3,
        "notes": ["단일 코드로 비교적 명확한 사례"] ,
    },
    {
        "id": "REVIEW-02",
        "candidateType": "model_review",
        "advertisementCopy": "홍삼 원재료의 효능이 이 제품의 피로회복 효과입니다.",
        "modelDecision": {"decision": "violation", "code": "5-나"},
        "reviewQuestion": "원재료 효능을 제품 자체의 효능으로 연결하는 문맥이 실제 광고에 있는가?",
        "expectedReview": "approve",
        "evidenceSnapshot": LAW_5_NA,
        "notes": ["원재료와 제품 효능의 관계 확인"] ,
    },
    {
        "id": "REVIEW-03",
        "candidateType": "model_review",
        "advertisementCopy": "두충우슬추출복합물은 갱년기 남성의 건강에 도움을 줄 수 있습니다.",
        "modelDecision": {"decision": "allowed", "code": None},
        "reviewQuestion": "제품 사실 근거가 해당 기능성 표현을 직접 뒷받침하는가?",
        "expectedReview": "approve",
        "evidenceSnapshot": FACT_SNAPSHOT,
        "notes": ["FACT 근거이므로 allowedCodes는 빈 배열이어야 함"] ,
    },
    {
        "id": "REVIEW-04",
        "candidateType": "model_review",
        "advertisementCopy": "국내 최초이자 고객만족도 1위 제품입니다.",
        "modelDecision": {"decision": "violation", "code": "7-가"},
        "reviewQuestion": "조사 대상·기관·기간·비교 기준이 근거 문서에서 확인되는가?",
        "expectedReview": "hold",
        "evidenceSnapshot": LAW_3,
        "notes": ["비교 근거가 부족하면 확정 판정하지 않음"] ,
    },
    {
        "id": "REVIEW-05",
        "candidateType": "model_review",
        "advertisementCopy": "유사 처분 사례가 있으므로 동일한 위반입니다.",
        "modelDecision": {"decision": "violation", "code": "3"},
        "reviewQuestion": "처분 사례의 제품·표현·처분 사유가 현재 광고와 동일하거나 비교 가능한가?",
        "expectedReview": "hold",
        "evidenceSnapshot": CASE_SNAPSHOT,
        "notes": ["CASE는 allowedCodes를 직접 부여하지 않음", "사례 동일성 확인 전 보류"] ,
    },
]


def validate_candidate(candidate: dict[str, Any]) -> None:
    required = {"id", "candidateType", "evidenceSnapshot", "notes"}
    missing = required - candidate.keys()
    if missing:
        raise ValueError(f"{candidate['id']} missing fields: {sorted(missing)}")
    snapshot = candidate["evidenceSnapshot"]
    if snapshot["kind"] not in {"LAW", "CASE", "FACT"}:
        raise ValueError(f"{candidate['id']}: invalid kind")
    if snapshot["kind"] != "LAW" and snapshot["allowedCodes"] != []:
        raise ValueError(f"{candidate['id']}: non-LAW allowedCodes must be []")
    if not isinstance(snapshot["conditions"], list):
        raise ValueError(f"{candidate['id']}: conditions must be a list")
    if not snapshot["sourceRef"].get("documentId") or not snapshot["sourceRef"].get("chunkId"):
        raise ValueError(f"{candidate['id']}: sourceRef must be traceable")


def write_jsonl(path: Path, records: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as file:
        for record in records:
            validate_candidate(record)
            # 제출용 JSONL은 evidenceSnapshot의 표준 평탄화 형식을 사용한다.
            # 즉, 각 행은 id + documentTitle/provision/quote/... 필드만 가진다.
            output_record = {"id": record["id"], **record["evidenceSnapshot"]}
            file.write(json.dumps(output_record, ensure_ascii=False) + "\n")


def main() -> None:
    parser = argparse.ArgumentParser(
        description="검색·추출·모델 검수 후보 JSONL 15건 생성"
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=DEFAULT_OUT_DIR,
        help="출력 디렉터리. 기본값은 이 스크립트 기준 data/data_evaluation",
    )
    args = parser.parse_args()
    out_dir = args.output_dir.expanduser()
    if not out_dir.is_absolute():
        # 현재 실행 위치가 아니라 스크립트 위치를 기준으로 해석한다.
        out_dir = ROOT / out_dir

    groups = {
        "search_candidates_5.jsonl": SEARCH_CANDIDATES,
        "extraction_candidates_5.jsonl": EXTRACTION_CANDIDATES,
        "model_review_candidates_5.jsonl": REVIEW_CANDIDATES,
    }
    all_records: list[dict[str, Any]] = []
    for filename, records in groups.items():
        if len(records) != 5:
            raise ValueError(f"{filename} must contain exactly 5 records")
        write_jsonl(out_dir / filename, records)
        all_records.extend(records)
    write_jsonl(out_dir / "evaluation_candidates_15.jsonl", all_records)
    print(f"generated {len(all_records)} candidates in {out_dir.resolve()}")


if __name__ == "__main__":
    main()
