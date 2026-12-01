"""검색 평가셋 5건과 라벨 기준 Markdown을 생성한다.

이 파일은 현재 작업 디렉터리에 의존하지 않는다. 기본 경로는 이 파일의 위치에서
두 단계 위를 저장소 루트로 계산하고, 필요하면 --root로 명시할 수 있다.
검색 시스템 자체를 실행하지 않고, 원문 청크에서 확인한 정답 근거와 기대 검색
결과를 고정된 평가 레코드로 만든다. 따라서 검색 평가셋과 골든셋을 혼동하지 않는다.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any


# 검색 평가셋은 법령/고시의 서로 다른 위반 유형을 고르게 포함한다.
# `relevant_chunk_ids`는 검색 결과가 반드시 찾아야 하는 근거 청크이며,
# `supporting_chunk_ids`는 함께 노출되면 좋은 보조 근거 청크이다.
CASES: list[dict[str, Any]] = [
    # PDF 지침의 권장 구성(법령 2, 고시·별표 1, 해설서·사례집 1, 처분 사례 1)을 따른다.
    {
        "case_id": "Q01", "query": "일반식품을 건강기능식품으로 인식하게 하는 광고는 어떤 조항 위반인가요?",
        "query_type": "법령 조문", "ad_copy": "이 일반식품은 건강기능식품처럼 기능성이 있습니다.",
        "violation_expression": "건강기능식품처럼", "violation_type_code": "3",
        "violation_type_name": "건강기능식품이 아닌 것을 건강기능식품으로 오인",
        "legal_provision": "「식품 등의 표시·광고에 관한 법률」 제8조제1항제3호",
        "document_title": "식품 등의 표시·광고에 관한 법률(현행)",
        "citation": "3. 건강기능식품이 아닌 것을 건강기능식품으로 인식할 우려가 있는 표시 또는 광고",
        "hold_review": False, "relevant_chunk_ids": ["7d237411cc7cb62e:A008:P001:I003"],
        "supporting_chunk_ids": ["7d237411cc7cb62e:A008:P001"],
        "evidence": "법률 제8조제1항제3호가 건강기능식품이 아닌 것을 건강기능식품으로 인식할 우려가 있는 표시 또는 광고를 금지한다.",
        "expected": "법률 본문 제8조제1항제3호와 해당 호의 원문 인용을 상위 5개에 반환",
    },
    {
        "case_id": "Q02", "query": "원재료의 효능을 제품의 효능처럼 광고하면 식품표시광고법상 어떤 조항인가요?",
        "query_type": "법령 조문", "ad_copy": "홍삼 원재료의 효능이 이 제품의 피로회복 효과입니다.",
        "violation_expression": "피로회복 효과", "violation_type_code": "5-나",
        "violation_type_name": "원재료 효능을 제품 효능으로 오인시키는 소비자 기만",
        "legal_provision": "「식품 등의 표시·광고에 관한 법률 시행령」 별표 1 제5호 나목(법 제8조제1항제5호 관련)",
        "document_title": "식품 등의 표시·광고에 관한 법률 시행령(현행) 별표 1",
        "hold_review": False, "relevant_chunk_ids": ["426e03491e10c123:B001:R025"],
        "supporting_chunk_ids": ["7d237411cc7cb62e:A008:P001:I005", "7d237411cc7cb62e:A008:P001"],
        "evidence": "시행령 별표 1 제5호 나목이 원재료 효능을 해당 식품의 효능으로 오인하게 하는 표시·광고를 규정한다.",
        "expected": "시행령 별표 1 제5호 나목 행 청크를 상위 5개에 반환",
    },
    {
        "case_id": "Q03", "query": "건강기능식품이 아닌 제품을 건강기능식품으로 광고하면 시행령 별표의 몇 호인가요?",
        "query_type": "고시·별표", "ad_copy": "건강기능식품 인증 제품처럼 보이는 도안과 문구입니다.",
        "violation_expression": "건강기능식품", "violation_type_code": "3",
        "violation_type_name": "건강기능식품 오인·혼동",
        "legal_provision": "「식품 등의 표시·광고에 관한 법률 시행령」 별표 1 제3호",
        "document_title": "식품 등의 표시·광고에 관한 법률 시행령(현행) 별표 1",
        "citation": "별표 1 부당한 표시 또는 광고의 구체적 내용 제3호(건강기능식품이 아닌 것을 건강기능식품으로 인식할 우려가 있는 표시 또는 광고)",
        "hold_review": False, "relevant_chunk_ids": ["426e03491e10c123:B001:R012"],
        "supporting_chunk_ids": ["426e03491e10c123:B001", "7d237411cc7cb62e:A008:P001:I003"],
        "evidence": "시행령 별표 1은 법 제8조제1항 각 호의 부당광고 유형을 세부 코드로 나눈다.",
        "expected": "현행 시행령 별표 1 제3호 행 청크를 상위 5개에 반환",
    },
    {
        "case_id": "Q04", "query": "일반식품에 면역력·피로회복을 표시해 건강기능식품으로 오인하게 한 사례의 근거는 무엇인가요?",
        "query_type": "해설서·사례집", "ad_copy": "기타가공품에 '면역력''피로회복'으로 광고해 일반식품을 건강기능식품으로 만드는 광고",
        "violation_expression": "면역력; 피로회복", "violation_type_code": "3",
        "violation_type_name": "건강기능식품 오인 사례",
        "legal_provision": "「식품 등의 표시·광고에 관한 법률 시행령」 별표 1 제3호",
        "document_title": "2022 온라인 식품·건강기능식품·의약외품·화장품 분야 부당광고 사례집",
        "citation": "'면역력''피로회복'으로 기타가공품에 과채주스에 '다이어트 체중감량' 등으로 광고해 일반식품을 건강기능식품으로 만드는 광고",
        "hold_review": False, "relevant_chunk_ids": ["fc1959b68d6d1e90:PG026:S0064"],
        "supporting_chunk_ids": ["426e03491e10c123:B001"],
        "evidence": "사례집 원문에서 일반식품을 건강기능식품으로 만드는 광고와 면역력·피로회복 표현이 확인된다.",
        "expected": "사례집 page 26 lines 20-82의 원문 청크와 시행령 별표 1 제3호 근거를 상위 10개에 반환",
    },
    {
        "case_id": "Q05", "query": "AMAN아만키르기스스탄 천연벌꿀 250g의 면역력 강화·피로회복 광고 처분 사례를 찾아주세요.",
        "query_type": "처분 사례", "ad_copy": "'AMAN아만키르기스스탄 천연벌꿀 250g' 제품에 대해 인터넷 판매사이트에서 '면역력 강화, 피로회복' 등을 표시",
        "violation_expression": "면역력 강화; 피로회복", "violation_type_code": "3",
        "violation_type_name": "건강기능식품 오인·혼동 처분",
        "legal_provision": "식품 등의 표시·광고에 관한 법률 제8조제1항제3호",
        "document_title": "식품관련법 위반사례(식품안전나라) 행정처분 사례",
        "citation": "(20260414)○「식품 등의 표시·광고에 관한 법률」제8조제1항제3호에 따라 누구든지 식품등의 명칭ㆍ제조방법ㆍ성분 등 대통령령으로 정하는 사항에 관하여 건강기능식품이 아닌 것을 건강기능식품으로 인식할 우려가 있는 표시 또는 광고를 하여서는 아니 되나, - 상기 영업자는 수입식품등을 수입판매 하면서 ’AMAN아만키르기스스탄 천연벌꿀 250g’ 제품에 대해 인터넷 판매사이트에서   ’면역력 강화, 피로회복 ’ 등을 표시 하여 건강기능식품이 아닌 것을 건강기능식품으로 인식할 우려가 있는 광고를 한 사실이 있음",
        "hold_review": False, "relevant_chunk_ids": ["e25157ee2a78cbf1:R005006"],
        "supporting_chunk_ids": ["7d237411cc7cb62e:A008:P001:I003"],
        "evidence": "처분 레코드 원문에 제품명, 광고 표현, 법률 제8조제1항제3호 위반 사유가 함께 기록되어 있다.",
        "expected": "처분 레코드와 제8조제1항제3호 근거를 상위 5개에 반환",
    },
]

# PDF 지침의 표본 형식에 맞춘 10개 표현 표본이다. 한 광고 문구에 표현이
# 여러 개면 표현마다 한 행으로 분리하고, 별표 코드 대응이 불충분하면
# 유형 코드를 비워 두고 판단 보류 사유를 명시한다.
LABEL_SAMPLES: list[dict[str, str]] = [
    {"id":"L01","source":"Q01 법률 본문 / 7d237411cc7cb62e:A008:P001:I003","ad":"이 일반식품은 건강기능식품처럼 기능성이 있습니다.","expression":"건강기능식품처럼","code":"3","name":"건강기능식품 오인","quote":"건강기능식품이 아닌 것을 건강기능식품으로 인식할 우려가 있는 표시 또는 광고","hold":"아니오","reason":"—"},
    {"id":"L02","source":"Q02 시행령 별표 1 / 426e03491e10c123:B001:R025","ad":"홍삼 원재료의 효능이 이 제품의 피로회복 효과입니다.","expression":"피로회복 효과","code":"5-나","name":"원재료 효능을 제품 효능으로 오인","quote":"가축이 먹는 사료나 물에 첨가한 성분의 효능ㆍ효과 또는 식품등을 가공할 때 사용한 원재료나 성분의 효능ㆍ효과를 해당 식품등의 효능ㆍ효과로 오인 또는 혼동하게 할 우려가 있는 표시ㆍ광고","hold":"아니오","reason":"—"},
    {"id":"L03","source":"Q03 시행령 별표 1 / 426e03491e10c123:B001:R012","ad":"건강기능식품 인증 제품처럼 보이는 도안과 문구입니다.","expression":"건강기능식품","code":"3","name":"건강기능식품 오인","quote":"3. 건강기능식품이 아닌 것을 건강기능식품으로 인식할 우려가 있는 표시 또는 광고: 「건강기능식품에 관한 법률」 제3조제2호에 따른 기능성이 있는 것으로 표현하는 표시ㆍ광고.","hold":"아니오","reason":"—"},
    {"id":"L04","source":"Q04 사례집 / fc1959b68d6d1e90:PG026:S0064","ad":"기타가공품에 면역력·피로회복으로 광고해 일반식품을 건강기능식품으로 만드는 광고","expression":"면역력","code":"3","name":"건강기능식품 오인 사례","quote":"'면역력''피로회복'으로 기타가공품에 과채주스에 '다이어트 체중감량' 등으로 광고해 일반식품을 건강기능식품으로 만드는 광고","hold":"아니오","reason":"—"},
    {"id":"L05","source":"Q04 사례집 / fc1959b68d6d1e90:PG026:S0064","ad":"기타가공품에 면역력·피로회복으로 광고해 일반식품을 건강기능식품으로 만드는 광고","expression":"피로회복","code":"3","name":"건강기능식품 오인 사례","quote":"'면역력''피로회복'으로 기타가공품에 과채주스에 '다이어트 체중감량' 등으로 광고해 일반식품을 건강기능식품으로 만드는 광고","hold":"아니오","reason":"—"},
    {"id":"L06","source":"Q05 처분 사례 / e25157ee2a78cbf1:R005006","ad":"AMAN아만키르기스스탄 천연벌꿀 250g 제품에 면역력 강화, 피로회복을 표시","expression":"면역력 강화","code":"3","name":"건강기능식품 오인 처분","quote":"'AMAN아만키르기스스탄 천연벌꿀 250g' 제품에 대해 인터넷 판매사이트에서   '면역력 강화, 피로회복 ' 등을 표시","hold":"아니오","reason":"—"},
    {"id":"L07","source":"Q05 처분 사례 / e25157ee2a78cbf1:R005006","ad":"AMAN아만키르기스스탄 천연벌꿀 250g 제품에 면역력 강화, 피로회복을 표시","expression":"피로회복","code":"3","name":"건강기능식품 오인 처분","quote":"'AMAN아만키르기스스탄 천연벌꿀 250g' 제품에 대해 인터넷 판매사이트에서   '면역력 강화, 피로회복 ' 등을 표시","hold":"아니오","reason":"—"},
    {"id":"L08","source":"data/data_chunking / bb51bc2a5017baec:PG001:S0006","ad":"면류에 보존료 무첨가라고 표시","expression":"보존료 무첨가","code":"5-카","name":"금지된 식품첨가물 부재 강조","quote":"면류, 김치, 만두피, 양념육류 및 포장육에 \"보존료 무첨가\", \"무보존료\" 등의 표시","hold":"아니오","reason":"—"},
    {"id":"L09","source":"data/data_chunking / bb51bc2a5017baec:PG003:S0014","ad":"국내 최초 개발, 고객만족도 1위 제품","expression":"고객만족도 1위","code":"7-가","name":"비교대상·기준 불명확 우월성 광고","quote":"조사대상, 조사기관, 기간 등을 명백히 명시하지 않고 \"고객만족도 1위\", \"국내판매 1위\" 등을 표시ㆍ광고하는 경우","hold":"아니오","reason":"—"},
    {"id":"L10","source":"시행령 별표 1 제5호 다목의 명시 표현 / 426e03491e10c123:B001:R026","ad":"단체추천","expression":"단체추천","code":"5-다","name":"추천 표현 등으로 소비자를 현혹","quote":"각종 감사장 또는 체험기 등을 이용하거나 \"한방(韓方)\", \"특수제법\", \"주문쇄도\", \"단체추천\" 또는 이와 유사한 표현으로 소비자를 현혹하는 표시ㆍ광고","hold":"아니오","reason":"—"},
]


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    default_root = Path(__file__).resolve().parents[1]
    parser.add_argument("--root", type=Path, default=default_root, help="저장소 루트 경로")
    parser.add_argument("--output", type=Path, default=None, help="생성할 Markdown 경로")
    parser.add_argument("--jsonl-output", type=Path, default=None,
                        help="생성할 검색 평가셋·라벨 JSONL 경로")
    parser.add_argument("--results", type=Path, default=None,
                        help="검색 결과 JSON 경로. {case_id: [chunk_id, ...]} 형식이면 Hit@k를 계산")
    return parser.parse_args()


def load_chunks(root: Path) -> dict[str, dict[str, Any]]:
    """실제 청크 JSONL을 읽어 chunk_id 기준으로 인덱싱하고 중복 ID를 방지한다."""
    path = root / "data" / "data_chunking" / "text_chunks.jsonl"
    index: dict[str, dict[str, Any]] = {}
    with path.open(encoding="utf-8") as stream:
        for line_number, line in enumerate(stream, 1):
            if not line.strip():
                continue
            record = json.loads(line)
            chunk_id = record["chunk_id"]
            if chunk_id in index:
                raise ValueError(f"중복 chunk_id: {chunk_id} (line {line_number})")
            index[chunk_id] = record
    return index


def md_escape(value: Any) -> str:
    """Markdown 표에서 깨지는 세로 막대와 줄바꿈을 안전하게 치환한다."""
    return str(value).replace("|", "\\|").replace("\n", " ")


def evaluate_search_results(case: dict[str, Any], ranked_chunk_ids: list[str], ks: tuple[int, ...] = (1, 3, 5, 10)) -> dict[str, float]:
    """한 질의의 순위 결과로 Hit@k와 Recall@k를 실제 계산한다.

    ranked_chunk_ids는 검색 시스템이 반환한 순서 그대로의 chunk_id 목록이다.
    정답 청크가 여러 개이면 Hit@k는 하나라도 맞으면 1, Recall@k는 맞힌 정답 수
    / 전체 정답 수로 계산한다. 중복 결과는 한 번만 센다.
    """
    relevant = set(case["relevant_chunk_ids"])
    results: dict[str, float] = {}
    for k in ks:
        top_k = set(ranked_chunk_ids[:k])
        results[f"Hit@{k}"] = float(bool(relevant & top_k))
        results[f"Recall@{k}"] = len(relevant & top_k) / len(relevant) if relevant else 0.0
    return results


def extract_evidence_excerpt(record_id: str, text: str) -> str:
    """정답 판정에 필요한 원문 구간만 추출한다.

    PDF 청크는 레이아웃 보존을 위해 많은 공백을 포함할 수 있으므로,
    인용문은 청크 전체가 아니라 관련 호·목 또는 위반 문장만 저장한다.
    추출된 문자열 자체는 원문을 변경하지 않으며, 비교 시에만 공백을 무시한다.
    """
    if record_id in {"Q01", "L01"}:
        start = text.find("건강기능식품이 아닌 것을 건강기능식품으로 인식할 우려가 있는")
        end = text.find("표시 또는 광고", start) + len("표시 또는 광고")
        return text[start:end] if start >= 0 and end > start else text
    if record_id in {"Q02", "L02"}:
        start = text.find("가축이 먹는 사료나 물에 첨가한 성분의 효능")
        end = text.find("표시ㆍ광고", start) + len("표시ㆍ광고")
        return text[start:end] if start >= 0 and end > start else text
    if record_id in {"Q03", "L03"}:
        start = text.find("3. 건강기능식품이 아닌 것을 건강기능식품으로 인식할 우려가 있는")
        # R012에는 제3호 본문과 예외 목록의 도입부가 있다. 판단 근거인 첫 문장을
        # 인용하고, 예외 각 목을 포함한 전체 제3호는 허용 정답인 부모 청크로 확인한다.
        end = text.find("표시ㆍ광고.", start) + len("표시ㆍ광고.")
        return text[start:end] if start >= 0 and end > start else text
    if record_id in {"Q04", "L04", "L05"}:
        start = text.find("'면역력''피로회복'으로")
        end = text.find("20211022", start)
        return text[start:end].rstrip() if start >= 0 and end > start else text
    if record_id in {"Q05", "L06", "L07"}:
        # 처분 레코드는 JSON 안의 VILTCN 값에서 제품명부터 처분 사유 끝까지 자른다.
        start = text.find("’AMAN아만키르기스스탄 천연벌꿀 250g’ 제품에 대해")
        end = text.find("사실이 있음", start) + len("사실이 있음")
        if start < 0:
            start = text.find("'AMAN아만키르기스스탄 천연벌꿀 250g' 제품에 대해")
        return text[start:end] if start >= 0 and end > start else text
    if record_id == "L08":
        start = text.find("나. 식품의약품안전처장이 고시한")
        end = text.find("다. \"환경호르몬\"", start)
        return text[start:end].rstrip() if start >= 0 and end > start else text
    if record_id == "L09":
        start = text.find("나. 자기자신이나 자기가 공급하는 식품등이")
        example = text.find("(예시) 조사대상", start)
        end = text.find("경우", example) + len("경우")
        return text[start:end] if start >= 0 and end > start else text
    if record_id == "L10":
        # 법령이 직접 열거한 표현을 표본으로 사용한다. 목 번호를 제외한 본문 인용.
        start = text.find("각종 감사장 또는 체험기")
        return text[start:] if start >= 0 else text
    return text[start:end].rstrip() if start >= 0 and end > start else text
    return text


def build_jsonl_records(chunks: dict[str, dict[str, Any]], source_path: Path) -> list[dict[str, Any]]:
    """PDF 확인 지침의 표와 작업 원칙을 JSONL 레코드로 변환한다.

    한 줄에 하나의 JSON 객체를 기록한다. `record_type`으로 검색 평가셋,
    라벨 정의, 라벨 표본, 골든셋 원칙을 구분하므로 줄 단위 스트리밍 처리와
    다른 평가 파이프라인의 부분 적재가 가능하다. 정답은 청크 ID만이 아니라
    문서명·조항·원문 인용문을 함께 보존한다.
    """
    records: list[dict[str, Any]] = [{
        "record_type": "metadata",
        "schema_version": "search-evaluation-v1",
        "source_chunks": str(source_path),
        "source_chunk_count": len(chunks),
        "evaluation_case_count": len(CASES),
        "label_sample_count": len(LABEL_SAMPLES),
        "metrics": ["Hit@1", "Hit@3", "Hit@5", "Hit@10", "Recall@1", "Recall@3", "Recall@5", "Recall@10"],
        "note": "검색 평가셋이며 골든셋이 아님. 정밀도·재현율·다건 평가는 골든셋 확정 후 수행한다.",
    }]
    for case in CASES:
        records.append({
            "record_type": "search_evaluation_case",
            "case_id": case["case_id"],
            "query_type": case["query_type"],
            "query": case["query"],
            "advertisement_copy": extract_evidence_excerpt(case["case_id"], chunks[case["relevant_chunk_ids"][0]]["text"]) if case["case_id"] == "Q05" else case["ad_copy"],
            "violation_expression": case["violation_expression"],
            "violation_type_code": case["violation_type_code"],
            "violation_type_name": case["violation_type_name"],
            "hold_review": case["hold_review"],
            "answer": {
                "document_title": case["document_title"],
                "legal_provision": case["legal_provision"],
                # 정답 청크의 근거 구간만 원문 그대로 보존한다.
                "citation": extract_evidence_excerpt(case["case_id"], chunks[case["relevant_chunk_ids"][0]]["text"]),
                "source_locations": [
                    {
                        "chunk_id": chunk_id,
                        "source_page": chunks[chunk_id].get("source_page"),
                        "source_span": chunks[chunk_id].get("source_span"),
                        "source_path": chunks[chunk_id].get("source_path"),
                    }
                    for chunk_id in case["relevant_chunk_ids"]
                ],
                "relevant_chunk_ids": case["relevant_chunk_ids"],
                "allowed_answer_chunk_ids": case["supporting_chunk_ids"],
            },
            "evidence_summary": case["evidence"],
            "expected_search_result": case["expected"],
            "evaluation_rule": {
                "hit_definition": "top-k에 정답 조항 청크가 있거나 청크 본문에 정답 인용문이 있으면 1",
                "whitespace_ignored_for_citation_match": True,
                "metrics": ["Hit@1", "Hit@3", "Hit@5", "Hit@10", "Recall@1", "Recall@3", "Recall@5", "Recall@10"],
            },
        })
    definitions = [
        {"code": "3", "name": "건강기능식품 오인", "definition": "건강기능식품이 아닌 것을 건강기능식품으로 인식하게 하는 표현·도안", "examples": ["건강기능식품", "건강기능식품처럼"], "hold_rule": "원문 또는 제품 지위가 불충분하면 보류"},
        {"code": "5-나", "name": "원재료 효능을 제품 효능으로 오인", "definition": "가공에 사용한 원재료·성분의 효능을 해당 식품 자체의 효능으로 오인 또는 혼동하게 하는 표시·광고", "include_examples": ["원재료의 효능이 제품의 피로회복 효과라고 주장"], "exclude_examples": ["원재료가 들어 있다는 사실만 표시"], "hold_rule": "원재료와 제품의 효능 관계가 원문에서 확인되지 않으면 보류"},
        {"code": "5-다", "name": "추천 표현 등으로 소비자를 현혹", "definition": "각종 감사장·체험기 또는 한방·특수제법·주문쇄도·단체추천 등의 표현으로 소비자를 현혹하는 표시·광고", "include_examples": ["단체추천"], "exclude_examples": ["소비자 현혹 맥락 없이 문헌 등에서 해당 용어를 단순 인용"], "hold_rule": "실제 광고의 소비자 현혹 맥락이 불충분하면 보류"},
        {"code": "5-카", "name": "금지된 식품첨가물 부재 강조", "definition": "사용이 금지된 식품첨가물이 함유되지 않았다는 점을 강조하여 해당 제품만 안전한 것처럼 오인하게 하는 표시·광고", "include_examples": ["보존료 무첨가, 무보존료"], "exclude_examples": ["법령상 허용된 소비자 정보 제공 목적의 성분 표시"], "hold_rule": "해당 식품 유형에서 사용 금지 성분인지 확인되지 않으면 보류"},
        {"code": "7-가", "name": "비교대상·기준 불명확 비교광고", "definition": "비교대상·비교기준 또는 비교방법이 명확하지 않은 우월성 비교 표시·광고", "include_examples": ["조사대상·기관·기간 없는 고객만족도 1위"], "exclude_examples": ["비교대상과 기준을 명확히 제시한 광고"], "hold_rule": "조사 대상·기관·기간·근거가 확인되면 재검토"},
        {"code": "7-나", "name": "사용하지 않은 원재료·성분 강조 비교오인", "definition": "사용하지 않은 원재료·성분을 강조하여 다른 업소 제품을 간접적으로 다르게 인식하게 하는 표시·광고", "include_examples": ["다른 제품과 달리 특정 성분을 사용하지 않았다고 강조"], "exclude_examples": ["원재료·성분 부재 강조와 무관한 국내 최초 주장"], "hold_rule": "실제로 사용하지 않은 원재료·성분을 강조했는지 확인되지 않으면 보류"},
        {"code": None, "name": "유형 미확정", "definition": "표현은 원문에서 확인되지만 OCR·문맥·제품 지위 또는 별표 코드 대응이 불충분해 코드 미부여", "examples": ["치매예방", "건망증", "국내 최초(별표 대응 미확정)"], "hold_rule": "원문 확인과 법적 근거 대조 전에는 코드 공란"},
    ]
    records.append({
        "record_type": "violation_label_definitions",
        "code_system": "식품 등의 표시·광고에 관한 법률 시행령 별표 1의 제8조제1항 호 번호",
        "unit_rule": "한 문구에 위반 표현이 여러 개면 표현마다 한 행(레코드)으로 분리",
        "evidence_rule": "근거 문서·조항과 원문 인용문을 함께 기록",
        "definitions": definitions,
    })
    for sample in LABEL_SAMPLES:
        sample_chunk_id = sample["source"].rsplit("/", 1)[-1].strip()
        source = chunks[sample_chunk_id]
        records.append({
            "record_type": "violation_label_sample",
            "sample_id": sample["id"],
            "source": {
                "description": sample["source"],
                "chunk_id": sample_chunk_id,
                "source_page": source.get("source_page"),
                "source_span": source.get("source_span"),
                "source_path": source.get("source_path"),
            },
            "advertisement_copy": extract_evidence_excerpt(sample["id"], source["text"]) if sample["id"] in {"L06", "L07"} else sample["ad"],
            "violation_expression": sample["expression"],
            "violation_type_code": sample["code"] or None,
            "violation_type_name": sample["name"],
            # 라벨 근거는 출처 청크의 관련 문장만 원문 그대로 기록한다.
            "evidence_quote": extract_evidence_excerpt(sample["id"], source["text"]),
            "hold_review": sample["hold"] == "예",
            "hold_reason": None if sample["reason"] == "—" else sample["reason"],
            "labeler": None,
        })
    records.append({
        "record_type": "golden_set_policy",
        "is_part_of_golden_set": False,
        "rules": [
            "원문을 보고 개체·관계를 독립 라벨링한다.",
            "추출 결과를 본 뒤 정답을 맞춰 적지 않는다.",
            "라벨 기준과 대상 표본을 먼저 확정한다.",
            "골든셋 확정 후 정밀도·재현율 및 다건 평가를 수행한다.",
        ],
    })
    return records


def write_jsonl(path: Path, records: list[dict[str, Any]]) -> None:
    """레코드 목록을 UTF-8 JSONL로 저장한다."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as stream:
        for record in records:
            stream.write(json.dumps(record, ensure_ascii=False, separators=(",", ":")) + "\n")


def render(cases: list[dict[str, Any]], chunks: dict[str, dict[str, Any]], source_path: Path) -> str:
    """평가셋, 라벨 정의, 표본, Hit@k 계산 규칙을 한 문서로 렌더링한다."""
    for case in cases:
        for chunk_id in case["relevant_chunk_ids"] + case["supporting_chunk_ids"]:
            if chunk_id not in chunks:
                raise KeyError(f"평가셋이 참조한 청크가 코퍼스에 없음: {chunk_id}")
    # 라벨 표본의 출처도 현재 코퍼스에 존재하는지 확인한다.
    for sample in LABEL_SAMPLES:
        sample_chunk_id = sample["source"].rsplit("/", 1)[-1].strip()
        if sample_chunk_id not in chunks:
            raise KeyError(f"라벨 표본이 참조한 청크가 코퍼스에 없음: {sample_chunk_id}")

    lines = [
        "# 검색 평가셋 5건 및 위반 라벨 기준",
        "",
        f"- 생성 스크립트: `{Path(__file__).as_posix()}`",
        f"- 근거 데이터: `{source_path.as_posix()}`",
        f"- 생성 시점에 읽은 청크 수: {len(chunks):,}건 (파일 수정 시각: {source_path.stat().st_mtime_ns})",
        "- 범위: 검색 평가셋 5건과 위반 표현 라벨 표본 10건",
        "- 구분: 이 문서는 골든셋이 아니다. 개체·관계 골든 라벨은 원문만 보고 별도로 확정한 뒤 평가한다.",
        "",
        "## 1. 검색 평가 방법",
        "",
        "각 질의의 정답은 청크 ID만으로 확정하지 않고 문서명·조항·원문 인용문으로 기록한다. 청크 ID는 현재 검색 인덱스에서의 참고 위치다.",
        "검색 시스템 결과의 chunk_id 목록을 순위순으로 넣어 다음을 계산한다.",
        "",
        "- Hit@k: 상위 k개 결과와 정답 근거 청크의 교집합이 하나 이상이면 1, 아니면 0",
        "- Recall@k: 정답 근거 청크 중 상위 k개에 포함된 비율",
        "- 실제 계산: `--results results.json`은 relevant_chunk_ids 기준의 엄격한 Hit@1/3/5/10 및 Recall@1/3/5/10을 출력한다. allowed_answer_chunk_ids와 인용문 일치까지 허용하는 평가는 scripts/run_retrieval_poc.py의 lenient 결과를 사용한다.",
        "- 적중 판정: 정답 조항 청크 또는 청크 본문에 정답 인용문이 있으면 적중. 인용문 비교 시 띄어쓰기는 무시한다.",
        "- 판 기준: 모든 법령·고시는 현행판을 우선하며, 별표 정답은 현재 코퍼스의 행 청크를 사용한다. 과거 고시의 예시와 현행 별표의 코드 대응이 불확실하면 판단을 보류한다.",
        "- L10은 시행령 별표 1 제5호 다목이 직접 열거한 “단체추천” 표현을 사용한 법령 예시 표본이다. 실제 광고 적발 사례가 아니며, 실제 적용에서는 소비자 현혹 맥락을 확인한다.",
        "",
        "## 2. 검색 평가셋",
        "",
        "| ID | 질의 유형 | 질의 | 정답 문서 | 정답 조항 | 원문 인용 | 광고 문구 | 위반 표현 | 유형 코드 | 판단 보류 | 정답 위치 | 허용 정답 | 기대 검색 결과 |",
        "|---|---|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for case in cases:
        excerpt = extract_evidence_excerpt(
            case["case_id"], chunks[case["relevant_chunk_ids"][0]]["text"]
        )
        advertisement = excerpt if case["case_id"] == "Q05" else case["ad_copy"]
        lines.append("| " + " | ".join([
            case["case_id"], case["query_type"], md_escape(case["query"]), md_escape(case["document_title"]),
            case["legal_provision"], md_escape(excerpt), md_escape(advertisement),
            case["violation_expression"], case["violation_type_code"] or "보류", "예" if case["hold_review"] else "아니오",
            "<br>".join(case["relevant_chunk_ids"]), "<br>".join(case["supporting_chunk_ids"]) or "없음",
            md_escape(case["expected"]),
        ]) + " |")

    lines += ["", "### 2.1 근거 위치 및 조항 연결", "", "| ID | 문서/청크 | 원문 위치 | 세부 조항 | 조항·근거 요약 |", "|---|---|---|---|---|"]
    for case in cases:
        for chunk_id in case["relevant_chunk_ids"]:
            chunk = chunks[chunk_id]
            lines.append("| " + " | ".join([
                case["case_id"], chunk_id, f"p.{chunk.get('source_page')} / {chunk.get('source_span')}", case["legal_provision"],
                md_escape(case["evidence"]),
            ]) + " |")

    lines += ["", "## 3. 위반 표현·유형 라벨 정의", "", "유형 코드는 식품 등의 표시·광고에 관한 법률 시행령 별표 1의 제8조제1항 호 번호를 사용한다. 조항만 보고 코드를 정하지 않고, 별표의 문구 내용에 따라 세부 코드를 선택한다.", "", "| 코드 | 유형 이름 | 정의·선택 기준 | 대표 예시 | 보류 기준 |", "|---|---|---|---|---|"]
    definitions = [
        ("3", "건강기능식품 오인", "건강기능식품이 아닌 것을 건강기능식품으로 인식하게 하는 표현·도안", "건강기능식품, 건강기능식품처럼", "원문 또는 제품 지위가 불충분하면 보류"),
        ("5-나", "원재료 효능을 제품 효능으로 오인", "가공에 사용한 원재료·성분의 효능을 해당 식품 자체의 효능으로 오인 또는 혼동하게 하는 표시·광고", "원재료 효능을 제품 피로회복 효과로 주장", "원재료와 제품의 효능 관계가 원문에서 확인되지 않으면 보류"),
        ("5-다", "추천 표현 등으로 소비자를 현혹", "각종 감사장·체험기 또는 한방·특수제법·주문쇄도·단체추천 등의 표현으로 소비자를 현혹하는 표시·광고", "단체추천", "실제 광고의 소비자 현혹 맥락이 불충분하면 보류"),
        ("5-카", "금지된 식품첨가물 부재 강조", "사용이 금지된 식품첨가물이 함유되지 않았다는 점을 강조하여 해당 제품만 안전한 것처럼 오인하게 하는 표시·광고", "보존료 무첨가, 무보존료", "해당 식품 유형에서 사용 금지 성분인지 확인되지 않으면 보류"),
        ("7-가", "비교대상·기준 불명확 비교광고", "비교대상·비교기준 또는 비교방법이 명확하지 않은 우월성 비교 표시·광고", "고객만족도 1위", "조사 대상·기관·기간·근거가 확인되면 재검토"),
        ("7-나", "사용하지 않은 원재료·성분 강조 비교오인", "사용하지 않은 원재료·성분을 강조하여 다른 업소 제품을 간접적으로 다르게 인식하게 하는 표시·광고", "다른 제품과 달리 특정 성분을 사용하지 않았다는 강조", "실제로 사용하지 않은 원재료·성분인지 확인되지 않으면 보류"),
        ("보류", "유형 미확정", "표현은 원문에서 확인되지만 OCR·문맥·제품 지위 또는 별표 코드 대응이 불충분해 코드 미부여", "치매예방, 건망증, 국내 최초(별표 대응 미확정)", "원문 확인과 법적 근거 대조 전에는 코드 공란"),
    ]
    for row in definitions:
        lines.append("| " + " | ".join(row) + " |")

    lines += ["", "## 4. 소규모 라벨 표본(10건)", "", "표현 단위는 한 문구에 표현이 여러 개면 표현마다 한 행으로 분리한다. 원문 표기는 따옴표·해시태그를 포함해 보존하고, 위반 표현 필드는 따옴표·해시태그를 제거한 표현 하나를 적는다.", "", "| 표본 ID | 출처 문서·위치 | 광고 문구 | 위반 표현 | 유형 코드 | 유형 이름 | 근거 인용문 | 판단 보류 | 보류 사유 |", "|---|---|---|---|---|---|---|---|---|"]
    for sample in LABEL_SAMPLES:
        source = chunks[sample["source"].rsplit("/", 1)[-1].strip()]
        excerpt = extract_evidence_excerpt(sample["id"], source["text"])
        lines.append("| " + " | ".join([
            sample["id"], md_escape(sample["source"]), md_escape(excerpt if sample["id"] in {"L06", "L07"} else sample["ad"]), md_escape(sample["expression"]),
            sample["code"] or "보류", md_escape(sample["name"]), md_escape(excerpt), sample["hold"], md_escape(sample["reason"]),
        ]) + " |")

    lines += ["", "## 5. 골든셋 운영 원칙", "", "1. 위 검색 평가셋의 기대 검색 결과를 보고 개체·관계를 정답으로 확정하지 않는다.", "2. 골든셋 대상 표본과 라벨 기준을 먼저 고정하고, 원문에서 개체·관계를 독립적으로 라벨링한다.", "3. 추출 결과를 본 뒤 정답을 맞춰 적지 않고, 라벨 확정 후 오류 분석에만 사용한다.", "4. 골든셋 확정 전에는 정밀도·재현율·다건 관계 평가를 산출하지 않는다.", ""]
    return "\n".join(lines)


def main() -> None:
    args = parse_args()
    root = args.root.resolve()
    output = (args.output or root / "docs" / "검색평가셋5건, 위반라벨 10건.md").resolve()
    jsonl_output = (args.jsonl_output or root / "data" / "data_evaluation" / "검색_평가셋_5건.jsonl").resolve()
    label_jsonl_output = jsonl_output.with_name("검색_평가셋_위반라벨_10건.jsonl")
    output.parent.mkdir(parents=True, exist_ok=True)
    source = root / "data" / "data_chunking" / "text_chunks.jsonl"
    chunks = load_chunks(root)
    output.write_text(render(CASES, chunks, source), encoding="utf-8")
    jsonl_records = build_jsonl_records(chunks, source)
    # 검색 문항과 라벨 작업물을 서로 다른 파일로 분리한다.
    search_records = [r for r in jsonl_records if r["record_type"] in {"metadata", "search_evaluation_case"}]
    label_records = [r for r in jsonl_records if r["record_type"] in {"metadata", "violation_label_definitions", "violation_label_sample", "golden_set_policy"}]
    write_jsonl(jsonl_output, search_records)
    write_jsonl(label_jsonl_output, label_records)
    print(f"생성 완료: {output}")
    print(f"JSONL 생성 완료: {jsonl_output}")
    print(f"라벨 JSONL 생성 완료: {label_jsonl_output}")
    print(f"평가 케이스: {len(CASES)}건 / 인덱싱 청크: {len(chunks)}건")
    if args.results:
        result_path = args.results.resolve()
        payload = json.loads(result_path.read_text(encoding="utf-8"))
        print("--- 검색 결과 평가 ---")
        for case in CASES:
            metrics = evaluate_search_results(case, payload.get(case["case_id"], []))
            formatted = ", ".join(f"{name}={value:.3f}" for name, value in metrics.items())
            print(f"{case['case_id']}: {formatted}")


if __name__ == "__main__":
    main()
