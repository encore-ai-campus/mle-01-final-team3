"""비슷한 사례 고르기: 의견을 보낸 사례 1건과 같은 낱말을 쓴 사례를 우리 서버에서 추린다. 외부로 보내는 것은 없다.

넓게 추리기만 한다. 이유가 정말 같은지는 초안을 쓰는 GPT가 다시 가린다 (drafting.py).
"""

import re

from app.library.drafting import DraftCase

# 의견과 광고에 두루 나와서 비슷한지 가리는 데 쓸모없는 낱말의 앞 두 글자
_COMMON = set(
    "표현 문구 광고 제품 식품 일반 건강 기능 효능 효과 효력 개선 도움 오인 오해 소지 우려 암시 위반 해당 관련 근거 법령 조항 의견 검토 심의 수정 삭제 변경 "
    "교체 제외 바꿔 바꾸 고쳐 빼고 빼주 주세 주시 부탁 권합 권장 필요 가능 사용 쓸수 있습 없습 있는 없는 있어 없어 합니 됩니 입니 하는 되는 보일 읽힐 수있 "
    "때문 그리 하지 다시 정도 중심 이런 저런 같은 모든 대한 위해 통해 으로 에서 매일 아침 하루 오늘 우리 정말 바로 담당 확인 내용 설명 맛과 원료".split()
)
# 괜찮다는 말
_FINE = re.compile(
    r"(?:문제|이상)\s*(?:가|는|은|이|될|점이|점은)?\s*(?:것이|것은|건|게)?\s*(?:없|되지\s*않)[가-힣]*"
    r"|(?:수정|변경|고칠|바꿀)\s*(?:할|하실)?\s*(?:필요|사항|부분|것|곳)[은는이가도]?\s*없[가-힣]*"
    r"|(?<!부)적합(?:합니다|하다|해|함|한\s*것|으로)|(?:사용|게시|집행|진행)\s*(?:이|은)?\s*가능(?:합니다|하다|함|해|\s*[.!]|\s*$)"
    r"|(?:써|사용해|게시해|진행해)도\s*(?:됩니다|돼|좋|괜찮)[가-힣]*|(?<!게 )(?<!것이 )(?<!편이 )(?:좋습니다|좋아요|좋네요)|괜찮[가-힣]*"
    r"|잘\s*(?:했|하셨|됐|되었|쓰셨|작성)[가-힣]*|진행하(?:시죠|세요|셔도)[가-힣\s]*|승인합니다|통과|알[겠게]습니다|확인했습니다"
)
# 고치라는 말이나 걱정하는 말. 하나라도 있으면 괜찮다는 의견으로 보지 않는다
_NOT_FINE = re.compile(
    r"빼|삭제|수정|바꿔|바꾸|바꿀|변경|고쳐|고치|고칠|제외|필요|권합|권장|오인|오해|위반|우려|소지|암시|처럼|읽[힐힙]|주세요|주십시오|바랍니다"
    r"|다만|하지만|그러나|지만|부적합|불가|금지|어렵|않|못|안\s*[됩되돼]|수\s*없"
)


def is_fine(opinion: str) -> bool:
    """'문제없습니다', '좋습니다', '사용 가능합니다'처럼 괜찮다고만 한 의견. 금지할 표현이 없으므로 규칙 초안에 쓰지 않는다(외부로도 안 나간다).

    정해 둔 말로 가려서 놓치는 것이 있다. 놓친 것은 초안을 쓰는 GPT가 다시 거른다. 애매하면 괜찮다는 의견으로 보지 않는다.
    """
    rest, found = _FINE.subn(" ", opinion)
    return found > 0 and not _NOT_FINE.search(rest)


def stems(text: str) -> set[str]:
    """낱말의 앞 두 글자. 조사와 어미가 달라도 같은 낱말로 본다 ("면역력을"·"면역 기능" → "면역")."""
    return {w[:2] for w in re.findall(r"[0-9A-Za-z가-힣]{2,}", text.lower())} - _COMMON


def _stems(case: DraftCase) -> set[str]:
    return stems(f"{' '.join(case.ad_texts)} {case.opinion}") - stems(case.title)


def similar_to(new: DraftCase, others: list[DraftCase], limit: int) -> list[int]:
    """others에서 비슷한 사례의 위치. 겹치는 낱말이 많은 것부터, 같으면 앞의 것(최근)부터."""
    # 제품 이름에 든 낱말은 빼되, 의견에도 나오면 이름이 아니라 지적한 내용이다 ("면역 음료"의 "면역")
    mine = _stems(new) | (stems(new.title) & stems(new.opinion))
    scored = []
    for i, case in enumerate(others):
        shared = len(mine & (_stems(case) | (stems(case.title) & stems(case.opinion))))
        if shared:
            scored.append((-shared, i))
    return [i for _, i in sorted(scored)[:limit]]
