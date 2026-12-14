"""판정 모델 입력의 근거를 위반 코드별로 묶는다 (실험 옵션 grouped, 운영 기본값에는 쓰이지 않는다).

평평한 근거 목록은 그대로 두고, 그 위에 요약을 덧붙인다. 요약은 근거 ID만 가리키므로 근거 내용이 두 번
들어가지 않고, 응답 스키마(narrow_schema)도 평평한 목록에서 만들어져 바뀌지 않는다.

- codeCandidates: 그 코드 하나만 허용하는 구체 근거가 있는 코드만 코드별로 묶는다
- broadOnly: 구체 근거가 없는 코드는 근거별로 한 번만 적는다 (법 제8조 제1항 제5호처럼 코드 11개를 함께 허용하는
  호가 코드마다 반복되면 후보가 행당 평균 11개, 입력이 1.47배로 늘었다: v13 64건 실측)

codeCandidates의 코드 하나마다:
- annexRows / lawItems / otherLaws: 그 코드를 허용하는 법령을 구조(별표 행, 법 조·항·호)로 나눈 ID
- specificIds: 그 코드 하나만 허용하는 근거(별표1 목 행 등). 여러 코드를 함께 허용하는 머리행·법 호와 구분한다
- twoStep: 별표 행과 법 조항의 호가 둘 다 있다 (별표1 행 ↔ 법 제8조 제1항 호)
정렬: 두 단계가 갖춰진 코드 → 검색 순서. 정답 라벨은 쓰지 않는다.
"""
from __future__ import annotations

import re

_ANNEX = re.compile(r"^B\d+$")
_ARTICLE = re.compile(r"^A\d+$")
_ITEM = re.compile(r"^I\d+$")


def hop_kind(evidence_id: str) -> str:
    """근거 ID를 문서 해시가 아니라 구조 조각(B001, A008:P001:I005)으로 나눈다."""
    if evidence_id.startswith("case:"):
        return "CASE"
    parts = evidence_id.split(":")
    if any(_ANNEX.match(part) for part in parts):
        return "ANNEX_ROW"
    if any(_ARTICLE.match(part) for part in parts):
        return "ARTICLE_ITEM" if any(_ITEM.match(part) for part in parts) else "ARTICLE"
    return "OTHER"


def group_by_code(evidence: list[dict]) -> dict:
    """model_messages가 만든 evidence 목록(id·kind·reference·allowedCodes)을 묶어 codeCandidates·broadOnly를 돌려준다.

    narrow_schema와 같은 기준(조문 위치가 있는 LAW)만 쓴다. 두 목록의 코드를 합치면 모델이 고를 수 있는 코드와 같다.
    """
    laws = [item for item in evidence if item.get("kind") == "LAW" and item.get("reference")]
    groups: dict[str, dict] = {}
    for rank, item in enumerate(laws):
        codes = list(dict.fromkeys(item.get("allowedCodes") or []))
        kind = hop_kind(item["id"])
        slot = {"ANNEX_ROW": "annexRows", "ARTICLE_ITEM": "lawItems"}.get(kind, "otherLaws")
        for code in codes:
            group = groups.setdefault(code, {"code": code, "specificIds": [], "annexRows": [], "lawItems": [],
                                             "otherLaws": [], "_rank": rank})
            if item["id"] not in group[slot]:
                group[slot].append(item["id"])
            if len(codes) == 1 and item["id"] not in group["specificIds"]:
                group["specificIds"].append(item["id"])
    specific = [group for group in groups.values() if group["specificIds"]]
    ordered = sorted(specific, key=lambda group: (not (group["annexRows"] and group["lawItems"]), group["_rank"]))
    candidates = [{"code": group["code"], "specificIds": group["specificIds"],
                   "twoStep": bool(group["annexRows"] and group["lawItems"]), "annexRows": group["annexRows"],
                   "lawItems": group["lawItems"], "otherLaws": group["otherLaws"]} for group in ordered]
    covered = {group["code"] for group in specific}
    broad, seen = [], set()
    for item in laws:
        rest = [code for code in dict.fromkeys(item.get("allowedCodes") or []) if code not in covered]
        if rest and item["id"] not in seen:
            seen.add(item["id"])
            broad.append({"id": item["id"], "codes": rest})
    return {"codeCandidates": candidates, "broadOnly": broad}


GROUPED_HEADER = "\n\n[코드별 근거 묶음 안내]\n"
GROUPED_INSTRUCTION = (
    "codeCandidates는 그 코드 하나만 가리키는 구체 근거(specificIds)가 있는 코드를 묶은 목록이고, "
    "broadOnly는 여러 코드를 함께 허용하는 넓은 근거만 있는 코드입니다. 근거 내용은 evidence에만 있습니다. "
    "twoStep은 별표 행과 법 조항의 호가 함께 있다는 뜻입니다. "
    "codeCandidates 앞쪽부터 구체 근거 내용이 광고 주장에 실제로 해당하는지 확인하세요. "
    "broadOnly의 코드는 광고 주장이 그 근거 내용에 분명히 해당할 때만 고르고, 해당하는 코드가 없으면 적합으로 판정하세요."
)
