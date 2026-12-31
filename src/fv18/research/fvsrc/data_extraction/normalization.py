"""개체 정규화 기준 + 적용 헬퍼.

목표: 같은 실세계 개체가 같은 그래프 노드가 되도록 canonical 키/정규값을 일관되게 만든다.
단, 설계 원칙 "같은 명칭이 다른 문서에 나온다고 자동 병합하지 않는다"를 지킨다.

정규화 기준
1) 추출 키(entity_id) — 두 갈래:
   a. 전역 키(identity_scope="official", global_id): 식별 체계가 법·제도로 정해진 개체만.
      - ViolationType   = 시행령 별표1 코드 (R2)                       → violationtype:5-아
      - LegalProvision  = provision_id = document_id:chunk_id (스키마 v1.1, 버전별 원문 조항 청크)
                          → legalprovision:7d237411cc7cb62e:A008:P001:I005
        인용("식품위생법 제36조", 위반코드 5-아 → 법8조1항5호)은 citation_key(표준 법령명|조|조의|항|호|목)로
        provision_index 를 찾아 원문 조항에 연결한다. 코퍼스에 원문이 없는 법의 인용은 조항 노드를 만들지 않는다.
      - LegalDocument   = document_id (버전별 원문 문서)
      - Company         = 인허가번호 LCNS_NO (전수 확인: 번호 31,826개 모두 업소명 1개에 대응)
      - Product         = 품목제조보고번호 PRDLST_REPORT_NO (전수 확인: 문서 내 고유, 명칭 충돌 0)
      - Ingredient      = 기능성원료 인정번호(제2023-40호 → 2023-40 로 표기 통일)
        (FunctionalClaim 은 스키마 v1.1 '인정번호 단독키 금지' → 출처 범위 키, recognition_no 속성만 보존)
      → 같은 키는 문서·청크가 달라도 같은 그래프 노드로 MERGE 된다.
   b. 출처 범위 키(identity_scope="source_local", canonical_id): 그 밖의 모든 개체.
      entity_type + document_id + chunk_id + 청크 내 개체 위치. 공식 ID는 official_id 로만 보존.
2) normalized_value: 공백·개행 정리, 따옴표/스마트따옴표 정규화, 앞뒤 구두점 정리.
   - 법령명은 resolve_law_name 으로 엄격히 정한다. '법'·'같은 법'·'동법' 같은 지시어나 판독 불가 이름은 None.
3) 병합 후보: 공식 ID 없는 개체는 merge_candidate_key(정규 명칭)를 attribute 로 남겨,
   후속 엔티티 해소/사람 검토가 묶을 수 있게 한다(노드 ID를 교차 문서로 충돌시키지 않음).
4) ViolationType(R2): 키=시행령 별표1 코드, 코드 앞 숫자=법 제8조1항 호(DEFINED_BY 전제),
   폐기는 삭제 금지 → status/deprecated_on 속성.
"""
from __future__ import annotations

import re
from urllib.parse import quote

_SMART = {"‘": "'", "’": "'", "‛": "'", "`": "'", "´": "'",
          "“": '"', "”": '"'}
_WS = re.compile(r"\s+")

# 가운뎃점 변형(ㆍ U+318D, ・, ‧, •) → · (U+00B7). 레지스트리 제목과 원문 표기가 섞여 있다.
_MIDDOT = re.compile(r"[ㆍ・‧•∙\u2024]")  # \u2024 = ․(원 도트 리더, 처분 데이터에서 확인)

# 법령명 별칭 → 표준명. 키는 공백 제거·가운뎃점 통일 형태(_law_key)로 비교한다.
LAW_ALIASES = {
    "식품표시광고법": "식품 등의 표시·광고에 관한 법률",
    "식품등의표시광고에관한법률": "식품 등의 표시·광고에 관한 법률",
    "식품등의표시·광고에관한법률": "식품 등의 표시·광고에 관한 법률",
    "식품등의표시및광고에관한법률": "식품 등의 표시·광고에 관한 법률",  # 처분 데이터의 오기
    "축산물위생관리법": "축산물 위생관리법",
    "건강기능식품에관한법률": "건강기능식품에 관한 법률",
    "건강기능식품법": "건강기능식품에 관한 법률",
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


def _law_key(name: str) -> str:
    return _WS.sub("", _MIDDOT.sub("·", name))


def canonical_law_name(name: str | None) -> str | None:
    """법령명 표준형. 가운뎃점·공백 변형을 통일하고 별칭을 표준명으로 바꾼다."""
    if not name:
        return None
    n = _WS.sub(" ", _MIDDOT.sub("·", name)).strip().strip("「」")
    if not n:
        return None
    return LAW_ALIASES.get(_law_key(n), n)


# 단독으로는 어느 법인지 알 수 없는 지시어(앞 문맥 의존)
_LAW_REFERENTS = {"법", "같은법", "동법", "본법", "이법", "위법", "같은법률", "동법률"}
_LAW_TAIL_RE = re.compile(r"([가-힣·]+(?:법률|법))$")
_LAW_SUB_SUFFIX = ("시행령", "시행규칙")


def resolve_law_name(raw: str | None) -> str | None:
    """추출된 법령명 문자열에서 실제 법령명만 엄격히 골라 표준형으로 돌려준다. 모르면 None.

    - 별칭/표준명과 정확히 같으면 그대로 표준명
    - '… 시행령/시행규칙' 은 본법명을 풀고 접미사를 붙인다
    - 앞 문장 찌꺼기가 붙은 경우('… 이는 식품위생법') 마지막 '…법/…법률' 토큰만 쓴다
    - '법'·'같은 법'·'동법' 같은 지시어는 None (전역 키를 만들면 엉뚱한 노드로 병합된다)
    """
    n = canonical_law_name(raw)
    if not n:
        return None
    key = _law_key(n)
    if key in LAW_ALIASES:
        return LAW_ALIASES[key]
    if key in _LAW_REFERENTS:
        return None
    for suffix in _LAW_SUB_SUFFIX:
        if n.endswith(suffix) and n != suffix:
            base = resolve_law_name(n[: -len(suffix)])
            return f"{base} {suffix}" if base else None
    # 여러 단어 표준명(예: '건강기능식품에 관한 법률', '수입식품안전관리 특별법')은 끝부분 일치로 회수
    for alias_key, canonical in LAW_ALIASES.items():
        if key.endswith(alias_key) and len(alias_key) >= 4:
            return canonical
    for known in KNOWN_LAWS:
        if key.endswith(_law_key(known)):
            return known
    last = n.split(" ")[-1]
    m = _LAW_TAIL_RE.search(last)
    if not m:
        return None
    tok = m.group(1)
    if _law_key(tok) in _LAW_REFERENTS or len(tok) < 3:
        return None
    return LAW_ALIASES.get(_law_key(tok), tok)


# 띄어쓰기가 있는 표준 법령명(끝부분 일치용). 한 단어 법령명(식품위생법 등)은 마지막 토큰 규칙으로 충분하다.
KNOWN_LAWS = (
    "식품 등의 표시·광고에 관한 법률", "건강기능식품에 관한 법률", "축산물 위생관리법",
    "수입식품안전관리 특별법", "위생용품 관리법", "어린이 식생활안전관리 특별법",
    "표시·광고의 공정화에 관한 법률", "방문판매 등에 관한 법률",
    "식품등의 부당한 표시 또는 광고의 내용 기준", "건강기능식품의 표시기준", "건강기능식품의 기준 및 규격",
)


def is_law_referent(raw: str | None) -> bool:
    """'법'·'같은 법'·'동법'처럼 앞에 나온 법령을 가리키는 지시어로 끝나는가(앞 문장 찌꺼기 허용).

    마지막 한두 단어만 본다: '…할 때 같은 법' → True, '…방법' → False.
    """
    toks = _WS.sub(" ", _MIDDOT.sub("·", raw or "")).strip().split(" ")
    if not toks or not toks[-1]:
        return False
    tails = {toks[-1], "".join(toks[-2:])}
    return bool(tails & _LAW_REFERENTS)


def base_law_name(law: str | None) -> str | None:
    """'축산물 위생관리법 시행령' → '축산물 위생관리법'. 하위 법령 문맥의 '법'은 모법을 가리킨다."""
    if not law:
        return None
    for suffix in _LAW_SUB_SUFFIX:
        if law.endswith(" " + suffix):
            return law[: -len(suffix) - 1]
    return law


def normalize_recognition_no(raw) -> str | None:
    """기능성원료 인정번호 표기 통일: '제2023-40호', '기능성원료인정제2023-40호', '2023-40' → '2023-40'."""
    s = str(raw or "").strip()
    if not s:
        return None
    m = re.search(r"(\d{4})\s*-\s*(\d+)", s)
    return f"{m.group(1)}-{int(m.group(2))}" if m else _WS.sub("", s)


def canonical_id(entity_type: str, *, source_scope_key=None):
    """출처 범위가 포함된 결정론적 entity_id와 identity_scope를 반환한다.

    공식 식별자는 병합·검색용 메타데이터로만 보존하고 entity_id에는 사용하지 않는다.
    정규화 이름으로 ID를 만드는 fallback은 이름 충돌을 만들 수 있어 허용하지 않는다.
    """
    prefix = entity_type.lower()
    if not source_scope_key or not str(source_scope_key).strip():
        raise ValueError("source_scope_key is required for source-based entity_id")
    # source_scope_key() 가 각 부분을 이미 인코딩하므로 '%' 는 다시 인코딩하지 않는다(%253A 방지).
    key = quote(str(source_scope_key), safe=":!.-_~%")
    return f"{prefix}:{key}", "source_local"


# 전역 키를 허용하는 개체 타입. 여기 없는 타입은 global_id 를 쓸 수 없다.
GLOBAL_ID_TYPES = frozenset({
    "ViolationType", "LegalProvision", "LegalDocument",
    "Company", "Product", "Ingredient",
})


def global_id(entity_type: str, official_key) -> tuple[str, str]:
    """법·제도로 식별 체계가 정해진 개체의 전역 entity_id 와 identity_scope("official").

    문서·청크가 달라도 같은 키면 같은 ID → 그래프에서 한 노드로 MERGE 된다.
    """
    if entity_type not in GLOBAL_ID_TYPES:
        raise ValueError(f"{entity_type} has no global identity; use canonical_id(source_scope_key=...)")
    key = str(official_key or "").strip()
    if not key:
        raise ValueError("official_key is required for global entity_id")
    return f"{entity_type.lower()}:{_WS.sub(' ', key)}", "official"


_MOK_ORDER = "가나다라마바사아자차카타파하"


def subitem_number(value):
    """목 표기 → 번호(가=1, 나=2 …). 조항 청크의 subitem 이 번호이므로 인용 키도 번호로 맞춘다."""
    if isinstance(value, str):
        v = value.strip().rstrip(".목")
        if len(v) == 1 and v in _MOK_ORDER:
            return _MOK_ORDER.index(v) + 1
        if v.isdigit():
            return int(v)
    return value


def citation_key(cit: dict) -> str | None:
    """법조항 인용 키(버전 무관): 표준 법령명|조|조의|항|호|목. 법령명이 없으면 None(어느 법인지 불명).

    노드 ID 가 아니다. 인용을 원문 조항(provision_id)으로 해석할 때 쓰는 매칭 키이며 LegalProvision 속성으로 남긴다.

    cit["law_name_trusted"]=True 이면(레지스트리 제목 등 출처가 확실한 법령명) 엄격 판독을 건너뛴다.
    """
    law = (canonical_law_name(cit.get("law_name")) if cit.get("law_name_trusted")
           else resolve_law_name(cit.get("law_name")))
    if not law or cit.get("article") is None:
        return None
    values = dict(cit, subitem=subitem_number(cit.get("subitem")))
    if values.get("item") is not None and values.get("item_sub") is not None:
        values["item"] = f"{values['item']}의{values['item_sub']}"
    parts = [law] + ["" if values.get(k) is None else str(values[k])
                     for k in ("article", "article_sub", "paragraph", "item", "subitem")]
    return "|".join(parts)


def source_scope_key(document_id: str, chunk_id: str, local_key: str) -> str:
    """충돌 없이 문서·청크·청크 내 개체 위치를 합친 source scope key."""
    return "!".join(quote(str(part), safe="") for part in (document_id, chunk_id, local_key))


def merge_candidate_key(entity_type: str, normalized: str | None) -> str | None:
    """공식 ID 없는 개체의 병합 후보 그룹 키(사람 검토용). 노드 ID 로는 쓰지 않는다."""
    if not normalized:
        return None
    norm = _WS.sub("", normalized).casefold()
    return f"{entity_type.lower()}|{norm}"


def violation_code_to_citation(code: str) -> dict | None:
    """별표1 코드 → 법 제8조1항 호 인용 dict. 'DEFINED_BY' 생성용.

    별표1의 목(5-아의 '아')은 시행령 별표 쪽 구분이지 법 조문의 목이 아니므로 subitem 에 넣지 않는다.
    → 5-나·5-아는 같은 법 제8조제1항제5호 노드에 DEFINED_BY 로 연결된다(R2 확인①).
    """
    code = (code or "").strip()
    m = _LAW_CODE_RE.match(code)
    if m:
        return {"law_name": FOOD_LABEL_LAW, "article": int(m.group(1)), "article_sub": None,
                "paragraph": int(m.group(2)), "item": int(m.group(3)), "subitem": None}
    m = _PLAIN_CODE_RE.match(code)
    if m:
        return {"law_name": FOOD_LABEL_LAW, "article": 8, "article_sub": None,
                "paragraph": 1, "item": int(m.group(1)), "subitem": None}
    return None
