"""근거 부족 규칙 3번(적용 조건·예외 부족) 후보 — 검색 응답 필드만으로 판별한다.

정답(answer_key, evidenceIds, decision)은 이 모듈에서 읽지 않는다. 입력은 최초 검색 응답과
그 응답을 운영 경로(search_from_retrieval)로 바꾼 판정 입력 후보뿐이다.

| 규칙 | 판별 필드 | 부족 대상 |
| --- | --- | --- |
| R3a 참조 조항 미동반 | 판정 행(allowedCodes 있음) quote 안의 "「법명」 제N조"·"제N조" ↔ 결과 citation·documentTitle | LEGAL_PROVISION |
| R3b 호 머리행만 있음 | 판정 행 allowedCodes 개수(2개 이상=호 머리행), 같은 호의 목 행(1개) 존재 여부 | LEGAL_PROVISION |
| R3c 판정 행 호 분산 | 상위 3개 목 단위 판정 행의 allowedCodes 앞 숫자(호)가 3개 이상 | LEGAL_PROVISION |
| R3d 단서 조항 포함 | 상위 3개 판정 행 quote에 "다만"과 "제외"가 함께 있음 (예외 요건 확인 필요) | LEGAL_PROVISION |
"""
from __future__ import annotations

import re

REFERENCE = re.compile(r"(?:「([^」]+)」\s*)?제(\d+)조")
ARTICLE = re.compile(r"제(\d+)조")
TOP_N = 3


def fixed_results(response: dict, job_row: dict) -> list[dict]:
    """운영 경로와 같은 판정 입력 후보(allowed_codes 계산 포함)."""
    from src.model.build_finetune_data import make_job
    from src.supervisor.retrieval_evidence import search_from_retrieval

    return search_from_retrieval(response, make_job(job_row)).model_dump(mode="json")["results"]


def _norm(text: str) -> str:
    return re.sub(r"\s+", "", text or "")


def _ho(code: str) -> str:
    return code.split("-")[0]


def gap_rules(fixed: list[dict]) -> dict:
    legal = [f for f in fixed if f["evidence_type"] == "LEGAL_PROVISION"]
    judg = [f for f in legal if f["allowed_codes"]]

    # R3a: 판정 행이 다른 조항을 가리키는데 그 조항이 결과에 없다
    present: dict[str, set[str]] = {}
    for f in legal:
        m = ARTICLE.match(f["citation"] or "")
        if m:
            present.setdefault(_norm(f["document_title"]), set()).add(m.group(1))
    referenced = []
    for f in judg:
        for law, art in REFERENCE.findall(f["quote"] or ""):
            if law:
                hit = any(_norm(law) in title and art in arts for title, arts in present.items())
                name = f"{law} 제{art}조"
            else:
                hit = art in present.get(_norm(f["document_title"]), set())
                name = f"{f['document_title']} 제{art}조"
            if not hit and name not in referenced:
                referenced.append(name)

    # R3b: 호 머리행(허용 코드 2개 이상)이 있는데 같은 호의 목 단위 행(허용 코드 1개)이 없다
    item_hos = {_ho(f["allowed_codes"][0]) for f in judg if len(f["allowed_codes"]) == 1}
    head_only = sorted({_ho(c) for f in judg if len(f["allowed_codes"]) > 1 for c in f["allowed_codes"]} - item_hos)
    head_ids = [f["chunk_id"] for f in judg
                if len(f["allowed_codes"]) > 1 and _ho(f["allowed_codes"][0]) in head_only]

    # R3c: 상위 3개 목 단위 판정 행이 서로 다른 호 3개 이상으로 흩어져 있다
    top_items = [f for f in judg if len(f["allowed_codes"]) == 1][:TOP_N]
    spread = sorted({_ho(f["allowed_codes"][0]) for f in top_items})

    # R3d: 상위 3개 판정 행 중 단서(다만 … 제외) 조항이 있다
    provisos = [f["result_id"] for f in judg[:TOP_N] if "다만" in (f["quote"] or "") and "제외" in (f["quote"] or "")]

    return {
        "R3a": {"fire": bool(referenced), "referenced": referenced, "target": "LEGAL_PROVISION"},
        "R3b": {"fire": bool(head_only), "headOnlyHo": head_only, "headChunkIds": head_ids,
                "target": "LEGAL_PROVISION"},
        "R3c": {"fire": len(spread) >= 3, "hoSpread": spread, "target": "LEGAL_PROVISION"},
        "R3d": {"fire": bool(provisos), "provisoRows": provisos, "target": "LEGAL_PROVISION"},
        "counts": {"legal": len(legal), "judgment": len(judg)},
    }
