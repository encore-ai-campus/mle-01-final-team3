"""개체 정규화 기준 + 적용 헬퍼.

목표: 같은 실세계 개체가 같은 그래프 노드가 되도록 canonical 키/정규값을 일관되게 만든다.
단, 설계 원칙 "같은 명칭이 다른 문서에 나온다고 자동 병합하지 않는다"를 지킨다.

정규화 기준
1) canonical 키(entity_id):
   - 공식 ID가 있으면 그것으로 전역 키 (정부 발급 고유번호 기반 병합은 안전):
     Company=LCNS_NO, Product=PRDLST_REPORT_NO, Ingredient/FunctionalClaim=기능성원료 인정번호,
     ViolationType=시행령 별표1 코드, LegalProvision=(법령명,조,항,호,목).
   - 공식 ID가 없으면 출처 기반 지역 키(doc:chunk:idx). 교차 문서 자동 병합 금지.
2) normalized_value: 공백·개행 정리, 따옴표/스마트따옴표 정규화, 앞뒤 구두점 정리.
3) 병합 후보: 공식 ID 없는 개체는 merge_candidate_key(정규 명칭)를 attribute 로 남겨,
   후속 엔티티 해소/사람 검토가 묶을 수 있게 한다(노드 ID를 교차 문서로 충돌시키지 않음).
4) ViolationType(R2): 키=시행령 별표1 코드, 코드 앞 숫자=법 제8조1항 호(DEFINED_BY 전제),
   폐기는 삭제 금지 → status/deprecated_on 속성.
"""
from __future__ import annotations

import re

_SMART = {"‘": "'", "’": "'", "‛": "'", "`": "'", "´": "'",
          "“": '"', "”": '"'}
_WS = re.compile(r"\s+")

# 법령명 별칭 → 표준명
LAW_ALIASES = {
    "식품표시광고법": "식품 등의 표시·광고에 관한 법률",
    "식품등의표시광고에관한법률": "식품 등의 표시·광고에 관한 법률",
    "식품 등의 표시광고에 관한 법률": "식품 등의 표시·광고에 관한 법률",
    "식품등의 표시·광고에 관한 법률": "식품 등의 표시·광고에 관한 법률",
    "축산물위생관리법": "축산물 위생관리법",
    "건강기능식품에관한법률": "건강기능식품에 관한 법률",
}

VIOLATION_CODE_SYSTEM = "시행령 별표1"
# 별표1 코드 → 법 조항. 확인①: 코드 앞 숫자 = 법 제8조1항 호.
_LAW_CODE_RE = re.compile(r"^법(\d+)-(\d+)-(\d+)$")           # 법8-1-10 → 8조1항10호
_PLAIN_CODE_RE = re.compile(r"^(\d+)(?:-([가-힣]))?$")        # 3, 5-아, 7-나
FOOD_LABEL_LAW = "식품 등의 표시·광고에 관한 법률"


def clean_text(s: str | None) -> str | None:
    if s is None:
        return None
    for a, b in _SMART.items():
        s = s.replace(a, b)
    s = _WS.sub(" ", s).strip()
    s = s.strip(" '\"·")
    return s or None


def canonical_law_name(name: str | None) -> str | None:
    if not name:
        return None
    n = _WS.sub(" ", name).strip()
    key = n.replace(" ", "")
    return LAW_ALIASES.get(key, LAW_ALIASES.get(n, n))


def canonical_id(entity_type: str, *, official_id=None, source_scope_key=None, normalized=None):
    """(entity_id, identity_scope) 반환. identity_scope ∈ {'official','source_local'}."""
    prefix = entity_type.lower()
    if official_id:
        return f"{prefix}:{official_id}", "official"
    key = source_scope_key or (normalized or "x")
    return f"{prefix}:{key}", "source_local"


def merge_candidate_key(entity_type: str, normalized: str | None) -> str | None:
    """공식 ID 없는 개체의 병합 후보 그룹 키(사람 검토용). 노드 ID 로는 쓰지 않는다."""
    if not normalized:
        return None
    norm = _WS.sub("", normalized).casefold()
    return f"{entity_type.lower()}|{norm}"


def violation_code_to_citation(code: str) -> dict | None:
    """별표1 코드 → 법 제8조1항 호 인용 dict. 'DEFINED_BY' 생성용."""
    code = (code or "").strip()
    m = _LAW_CODE_RE.match(code)
    if m:
        return {"law_name": FOOD_LABEL_LAW, "article": int(m.group(1)), "article_sub": None,
                "paragraph": int(m.group(2)), "item": int(m.group(3)), "subitem": None}
    m = _PLAIN_CODE_RE.match(code)
    if m:
        return {"law_name": FOOD_LABEL_LAW, "article": 8, "article_sub": None,
                "paragraph": 1, "item": int(m.group(1)),
                "subitem": m.group(2)}  # 별표1 목(아/나)은 참고용
    return None
