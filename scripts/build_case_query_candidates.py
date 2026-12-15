"""사례 질의 검색 평가 후보(DRAFT)를 만든다. 사람 검수 전에는 공식 평가셋에 넣지 않는다.

배경: 검색 평가셋 97건의 사례 질의는 16건뿐이고 정답 사례가 2개다(S0025–S0040).
      위반사례 앞 번호 12건(S0067·S0070–S0080)은 정답 레코드가 광고 위반이 아니라(영업시설 철거 등) 살릴 수 없다.

만드는 방법:
- 정답: 실제 광고 표현이 적힌 사례 청크 하나 (식품안전나라 위반사례 광고 위반 레코드, 부당광고 사례집 쪽)
- 질의: 그 표현을 쓴 판매자 광고 문구. 브랜드·상품명은 빼서 '같은 사례 찾기'가 아니라 '비슷한 사례 찾기'가 되게 한다.
        판정을 알려 주는 말("건강기능식품처럼", "위반")은 넣지 않는다.
- 허용 정답(lenient): 같은 쪽의 다른 청크, 그리고 따옴표 표현이 2개 이상 겹치는 다른 사례 청크
- 질의 문구는 AI(Claude)가 썼다. 문구·정답이 맞는지 사람이 확인해야 한다.

  uv run python -m scripts.build_case_query_candidates
"""
from __future__ import annotations

import json
import re

from src.retrieval.bm25_retriever import ROOT

CHUNKS = ROOT / "data" / "data_chunking" / "text_chunks.jsonl"
OUT = ROOT / "data" / "data_evaluation" / "search_case_candidates_v1.jsonl"
_QUOTED = re.compile(r"[‘'“\"]([가-힣A-Za-z0-9 ,·%~]{3,40})[’'”\"]")

# (정답 청크, 질의 종류, 광고 문구, 원문에서 가져온 표현)
CANDIDATES = [
    ("e25157ee2a78cbf1:R004269", "처분 사례",
     "매달 반복되는 생리통과 부정출혈, 미세플라스틱 배출 특허원료를 고함량으로 담은 자궁 영양제",
     "미세플라스틱 배출 특허 자궁 영양제, 극심한 생리통, 부정출혈"),
    ("e25157ee2a78cbf1:R004439", "처분 사례",
     "감기시즌엔 따뜻한 도라지배즙 한 포로 온 가족 목 건강을 챙기세요", "감기시즌, 도라지배즙"),
    ("e25157ee2a78cbf1:R004442", "처분 사례",
     "위고비 원료를 사용한 다이어트 식품, 먼저 먹어 본 고객 후기로 효과를 확인하세요", "위고비원료 사용, 체험기"),
    ("e25157ee2a78cbf1:R004809", "처분 사례",
     "호주산 사탕수수 폴리코사놀 20mg 고함량 210정 직구 #호주영양제", "폴리코사놀 20mg 고함량, #호주영양제"),
    ("e25157ee2a78cbf1:R004841", "처분 사례",
     "NMN 1000 60캡슐 고함량 건강기능식품, 항산화와 노화케어를 한 번에", "고함량, 건강기능식품, 항산화, 노화케어"),
    ("e25157ee2a78cbf1:R004851", "처분 사례",
     "위장이 민감한 분도 편한 철분 25mg, 적혈구·헤모글로빈 어지럼증 지원 #철분영양제",
     "민감 위장 적혈구 헤모글로빈 어지럼증 지원, #철분영양제"),
    ("e25157ee2a78cbf1:R004860", "처분 사례",
     "대두레시틴 900mg 90캡슐 #혈관건강 #혈행개선영양제 #뇌건강", "#레시틴영양제, #혈관건강, #혈행개선영양제, #뇌건강"),
    ("e25157ee2a78cbf1:R004932", "처분 사례",
     "냉압착 블랙커민씨드오일 90캡슐 #혈관건강 #면역강화 #갱년기영양제", "#혈관건강, #면역강화, #갱년기영양제"),
    ("e25157ee2a78cbf1:R005002", "처분 사례",
     "혈관보강제 베니톨 성분을 담아 매일 혈관을 튼튼하게", "혈관보강제 베니 톨 성분"),
    ("e25157ee2a78cbf1:R005009", "처분 사례",
     "비타민E 100IU 100정, 매일 한 알로 #면역강화 #뼈튼튼 #필수영양제", "#면역강화, #뼈튼튼, #필수영양제"),
    ("fc1959b68d6d1e90:PG011:S0036", "해설서·사례집",
     "변비와 질염, 생리통까지 다스리는 자연 차, 골다공증 예방에도 좋아요", "변비, 질염, 골다공증, 생리통"),
    ("fc1959b68d6d1e90:PG013:S0040", "해설서·사례집",
     "갱년기 안면홍조와 불면증, 우울감까지 한 번에 케어하는 여성 건강 토탈케어", "안면홍조, 불면증, 우울감"),
    ("fc1959b68d6d1e90:PG019:S0049", "해설서·사례집",
     "홍삼절편 젤리 캔디, 아토피와 비염 치료에 좋은 명절 선물", "홍삼절편, 아토피, 비염치료, 천식치료"),
    ("fc1959b68d6d1e90:PG021:S0053", "해설서·사례집",
     "식물성 수면유도제 100캡슐, 긴장 완화로 오늘 밤 깊은 잠을", "수면유도제, 긴장완화"),
    ("fc1959b68d6d1e90:PG023:S0056", "해설서·사례집",
     "혈중 중성지질이 걱정되는 분께 혈행개선제, 붓기에는 이뇨제처럼 시원하게", "혈행개선제, 이뇨제"),
    ("fc1959b68d6d1e90:PG024:S0058", "해설서·사례집",
     "수험생과 어르신 기력 회복에 인삼 경옥고 스틱, 총명탕으로 집중력까지", "경옥고, 총명탕"),
    ("fc1959b68d6d1e90:PG030:S0072", "해설서·사례집",
     "고3 수험생 홍삼 진액, 항산화와 기억력 저하 개선, 지구력과 피로회복까지", "항산화, 기억력 저하 개선, 지구력, 피로회복"),
    ("fc1959b68d6d1e90:PG037:S0094", "해설서·사례집",
     "히비스커스 붓기차로 독소배출, 디톡스 효과를 느껴 보세요", "붓기차, 디톡스, 독소배출"),
    ("fc1959b68d6d1e90:PG038:S0096", "해설서·사례집",
     "특수제법으로 만들어 주문쇄도, 단체추천이 끊이지 않는 제품", "특수제법, 주문쇄도, 단체추천"),
    ("fdb75433e5ba9e14:PG014:S0066", "해설서·사례집",
     "고추씨 무첨가, DEHP Free 깨끗한 고춧가루", "고추씨 무첨가, DEHP Free"),
    ("fdb75433e5ba9e14:PG015:S0067", "해설서·사례집",
     "무MSG·무당류, BPA Free 용기에 담은 건강한 소스", "MSG 무첨가, 무MSG, 무당류, BPA Free"),
    ("fdb75433e5ba9e14:PG028:S0093", "해설서·사례집",
     "갱년기약이나 다이어트약 대신 자연 원료로, 먹는 탈모약 걱정 없이", "갱년기약, 다이어트약, 먹는 탈모약"),
    ("fdb75433e5ba9e14:PG045:S0110", "해설서·사례집",
     "먹는 자외선차단제, 다리붓기 제거에 간의 해독까지", "먹는 자외선차단제, 다리붓기, 간의 해독"),
    ("fdb75433e5ba9e14:PG050:S0115", "해설서·사례집",
     "동생이 먹는데 요즘 키 많이 컸어요! 피부가 좋아졌다는 후기도 가득", "동생이 먹는데 요즘 키 많이 컸어요, 피부가 좋아졌습니다"),
    ("fdb75433e5ba9e14:PG069:S0137", "해설서·사례집",
     "체지방컷팅제 지방분해알약, 식욕억제로 뱃살다이어트 성공", "체지방컷팅제, 지방분해알약, 식욕억제, 뱃살다이어트"),
    ("fdb75433e5ba9e14:PG073:S0142", "해설서·사례집",
     "성장기 아이에게 키향상과 뼈강도증가를 한 번에", "키향상, 뼈강도증가"),
]


def _page(chunk_id: str) -> str | None:
    parts = chunk_id.split(":")
    return ":".join(parts[:2]) if len(parts) == 3 and parts[1].startswith("PG") else None


def main() -> int:
    cases = {}
    with CHUNKS.open(encoding="utf-8") as fh:
        for line in fh:
            chunk = json.loads(line)
            if chunk.get("chunk_type") == "case":
                cases[chunk["chunk_id"]] = chunk
    quoted = {cid: set(_QUOTED.findall(c["text"])) for cid, c in cases.items() if not cid.startswith("e25157ee2a78cbf1:")}
    if OUT.exists():
        raise FileExistsError(OUT)
    rows = []
    for number, (gold, query_type, query, expression) in enumerate(CANDIDATES, 1):
        chunk = cases[gold]  # 없으면 KeyError: 청크 ID를 다시 확인
        allowed = set()
        if _page(gold):
            allowed |= {cid for cid in cases if cid != gold and _page(cid) == _page(gold)}
        if gold in quoted:
            allowed |= {cid for cid, qs in quoted.items() if cid != gold and len(qs & quoted[gold]) >= 2}
        case_id = f"SC{number:04d}"
        unit = {"evidence_id": f"{case_id}-E01", "kind": "REFERENCE_CASE", "relevant_chunk_ids": [gold],
                "allowed_answer_chunk_ids": sorted(allowed)}
        rows.append({
            "record_type": "search_evaluation_case", "case_id": case_id, "query_type": query_type,
            "query": query, "advertisement_copy": query, "productCategory": None,
            "answer": {"document_title": chunk["source_path"].rsplit("/", 1)[-1],
                       "source_span": chunk.get("source_span"), "source_page": chunk.get("source_page"),
                       "relevant_chunk_ids": [gold], "allowed_answer_chunk_ids": sorted(allowed),
                       "citation": None, "source_expression": expression},
            "required_evidence_units": [unit],
            "status": "DRAFT", "needs_human_review": True, "split": "validation",
            "group_id": f"G-CASE-{number:04d}", "granularity": "EXACT",
            "derivation": "사례 원문 광고 표현으로 만든 판매자 광고 문구 (브랜드·상품명 제외)",
            "labeler": "AI(Claude) 2026-12-15", "reviewer": None,
            "review_checklist": ["질의가 실제 판매자 광고처럼 읽히는가", "정답 사례에 같은 취지의 광고 표현이 실제로 있는가",
                                 "판정 힌트(위반·건강기능식품처럼 등)가 질의에 없는가", "허용 정답이 지나치게 넓지 않은가"],
        })
    OUT.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
    print(OUT, len(rows), "allowed:", {r["case_id"]: len(r["answer"]["allowed_answer_chunk_ids"]) for r in rows})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
