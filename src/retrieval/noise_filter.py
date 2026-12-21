"""법령 근거에 섞이는 관련성 낮은 후보 거르기 (2026-12-21).

SEARCH_NOISE_FILTER에 쉼표로 켤 항목을 적는다. 설정하지 않으면 category만 켜지고(운영 기본),
off로 두면 모두 꺼서 예전 검색과 똑같이 동작한다.
  single_list   (선택 옵션) 원 질의 검색에서 단어 검색(BM25)과 의미 검색 중 한쪽 상위 후보에만 있는 법령 근거를 뺀다.
                한쪽에만 걸린 후보의 순위 점수(RRF)는 1/(60+순위) 하나뿐이라 양쪽에 걸린 후보보다 낮다.
                예: 광고 "매일 아침 이 차 한 잔…"에 어린이 급식 서식 표가 '아침' 한 낱말로 단어 검색 상위에 걸려
                남은 근거 자리를 채웠다(골든셋 일반식품 34건 중 16건에서 관련성 낮은 법령이 섞임).
                단어 검색 쪽만 빼면 의미 검색에만 걸린 어린이 제품 목록 표가 그 자리를 채워서 양쪽을 모두 뺀다.
                규칙 질의·판정 행 예약·그래프·덧붙이기로 들어온 근거는 건드리지 않는다.
                측정(위반 광고 78건): 관련 조항(부당한 표시·광고 내용 기준 등)도 빠지고 건강기능식품 기준·규격이
                대신 들어와서 운영 기본에서는 뺐다.
  category      (운영 기본) 일반식품(GENERAL_FOOD) 광고에서 어린이 식생활안전관리 특별법 계열 문서를 뺀다.
                측정(골든셋 일반식품 34건, guarded_v17): 어린이 문서가 섞인 광고 9→0건, 정답 조항 손실 0건.
  organic       (운영 기본) 광고 문구에 유기·친환경·무농약 같은 말이 없으면 친환경농어업법 계열 문서를 뺀다.
                제품 분류와 관계없이 광고 문구만 본다. "유기농 주스"처럼 말하면 그 법령은 그대로 남는다.
                예: "약효가 두 배로"(배도라지즙)가 농약 효과 표에, "활력"(파워샷)이 자재 구분 표에 걸려
                법령 근거 4~5번째 자리를 채웠다(운영 전략에서 골든셋 일반식품 34건 중 10건).
"""
from __future__ import annotations

import os

SINGLE_LIST = "single_list"
CATEGORY = "category"
ORGANIC = "organic"
OPTIONS = frozenset({SINGLE_LIST, CATEGORY, ORGANIC})
# 운영 기본 (single_list는 측정에서 관련 근거까지 빼서 선택 옵션으로만 둔다)
DEFAULT_OPTIONS = frozenset({CATEGORY, ORGANIC})

# 일반식품 광고에 쓰지 않을 문서 제목 (어린이 기호식품을 다루는 법령·자료)
CHILDREN_ONLY_TITLES = ("어린이 식생활안전관리 특별법", "어린이 기호식품")
# 광고가 유기·친환경을 말할 때만 쓸 문서 제목 (농림축산식품부·해양수산부 소관 시행규칙 등)
ORGANIC_TITLES = ("친환경농어업",)
# 이 말이 광고 문구(띄어쓰기 무시, 영문은 소문자)에 있으면 친환경농어업법 문서를 남긴다. 놓치는 쪽보다 남기는 쪽이 안전하다.
ORGANIC_WORDS = ("유기", "친환경", "무농약", "저농약", "무항생제", "오가닉", "organic", "농약")


def noise_options(env=None) -> frozenset[str]:
    """SEARCH_NOISE_FILTER. 설정하지 않으면 category·organic을 켠다(2026-12-21 운영 결정). off면 모두 끈다.

    모르는 항목은 오타를 조용히 넘기지 않게 ValueError.
    """
    env = os.environ if env is None else env
    raw = env.get("SEARCH_NOISE_FILTER")
    if raw is None or not raw.strip():
        return DEFAULT_OPTIONS
    if raw.strip().lower() == "off":
        return frozenset()
    chosen = frozenset(part.strip().lower() for part in raw.split(",") if part.strip())
    if unknown := chosen - OPTIONS:
        raise ValueError(f"SEARCH_NOISE_FILTER에 모르는 항목: {sorted(unknown)} (가능: {sorted(OPTIONS)})")
    return chosen


def single_list(hit) -> bool:
    """단어 검색·의미 검색 중 한쪽 순위에만 있는 융합 결과인지 (순위 정보가 없으면 False)."""
    components = getattr(hit, "components", None) or {}
    return ("bm25" in components) != ("dense" in components)


def category_mismatch(title: str | None, product_category: str | None) -> bool:
    """일반식품 광고에 어린이 기호식품 법령·자료가 근거로 들어왔는지."""
    return product_category == "GENERAL_FOOD" and any(t in (title or "") for t in CHILDREN_ONLY_TITLES)


def organic_unrelated(title: str | None, ad_text: str | None) -> bool:
    """유기·친환경을 말하지 않는 광고에 친환경농어업법 계열 문서가 근거로 들어왔는지."""
    if not any(t in (title or "") for t in ORGANIC_TITLES):
        return False
    compact = "".join((ad_text or "").split()).lower()
    return not any(word in compact for word in ORGANIC_WORDS)
