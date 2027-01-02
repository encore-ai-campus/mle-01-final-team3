"""검증기가 읽지 않은 제품 주장을 문장 구조로 찾는다.

검증기는 수치·원료·원산지·제조 표현만 읽는다. 아무것도 걸리지 않았다는 것이 확인은 아니므로, 제품에 대한 사실을 말하는
문장 틀이 근거 없이 남아 있으면 '확인됨'에서 뺀다. 낱말 목록이 아니라 품사와 어미로 본다. 문구를 막지 않고 초안으로만 남긴다.

- 고유한 이름: "프랑스 게랑드에서"
- 제품명 속 행위에 붙은 수단·장소: "숯불에 [구운 아몬드]"
- 행위의 결과: "구워 담백해요", "우유를 넣어 부드러운 라떼"
- 괜찮다는 보증: "실온에 두고 드셔도 괜찮아요"
- 어디에 두라는 지시: "그늘진 곳에 두세요"
- 부정: "가열하지 않아", "설탕을 먹이지 않았어요"
- 비교: "밀가루보다 메밀이 많은"
- 얼마나 가는지: "실온에서 석 달은 문제없어요", "개봉하고 나흘은 괜찮아요", "습기만 피하면 오래갑니다"
- 원료·제품 이름 바로 앞의 자격: "유기농 딸기", "공정 무역 카카오"
- 누가 먹어도 되는지: "돌 지난 아기도 먹을 수 있어요", "환자가 먹기에 알맞은"
- 어떤 몸 상태나 시기에도 탈이 없다는 말: "장이 약한 분도 걱정 없이 드세요", "신장이 안 좋아도 안심하고 드세요"
- 조사만 붙은 원료와 양: "쌀이 가득", 가공하지 않은 원료: "원재료 그대로", 그것뿐: "쌀 외에는 없어요"
- 손이나 도구로 한 일: "맷돌에 직접 갈았어요", 덜어 낸 것: "당을 줄였어요"
- 언제 먹어야 하는지: "열었으면 곧 드셔야 해요", 얼마나 많이 고르는지: "제일 많이 사는"
- 먹은 뒤 불편이 없다는 말: "더부룩함이 없어요", "먹어도 탈이 없는", "살찔 걱정 없는"

주장마다 어떤 증빙이 있어야 하는지(NEEDS)를 함께 돌려준다.

문장 틀에 들지 않는 주장은 남을 수 있다. 뜻으로 보는 확인은 claim_check가 맡는다.
"""
from __future__ import annotations

import re

_JOSA = ("JKS", "JKO", "JKB", "JKG", "JC", "JX", "JKC")
_STOP = ("SF", "SP", "SS", "EF", "ETM")
SHELF, STATUS, EATER, HARMLESS, OTHER = "보관·기간", "인증·자격", "섭취 대상", "섭취 후 불편 없음", "근거 없음"
CONTENT, MAKING, SAFETY = "원료 함유", "제조", "안전성"
REMOVED, COMPARED, WHEN = "무첨가·제거", "비교·실적", "섭취 조건"
NEEDS = {SHELF: "유통기한 설정 자료나 보관 시험 성적서", STATUS: "인증서나 원료 규격서",
         EATER: "섭취 대상을 정한 공식 기준이나 시험 자료", HARMLESS: "인체적용시험 자료나 공식 섭취 시 주의사항", OTHER: "제품 사실을 보여 주는 자료",
         CONTENT: "품목제조보고서나 원료 배합 자료", MAKING: "제조 공정 기록", SAFETY: "안전성 시험 자료나 공식 섭취 시 주의사항",
         REMOVED: "품목제조보고서나 성분 시험 성적서", COMPARED: "판매·조사 실적이나 비교 시험 자료", WHEN: "표시 사항이나 보관 시험 자료"}
# 식품 표시 항목(보관방법)과 안전성을 말하는 행위·상태. 문구가 아니라 서술어로 쓰였는지를 본다
_KEEPING, _SAFE = {"보관", "보존", "저장"}, {"안전", "무해"}
_REPEATED = {"매일", "매주", "매번", "날마다", "갓", "방금", "당일"}      # 언제 만들었는지
# 하루보다 긴 시간을 세는 말. 우리말에서 더 늘지 않는 부류라 모두 적는다. "하루"는 습관을 말할 때 쓰여 뺀다
_TIME_UNIT = {"일", "날", "주", "주일", "개월", "달", "년", "해", "계절", "철", "시즌"}
_SPAN = {"이틀", "사흘", "나흘", "닷새", "엿새", "이레", "여드레", "아흐레", "열흘", "보름", "일주일", "한달", "반년", "이태", "한철",
         "며칠", "사나흘", "너댓새", "대엿새", "예니레", "스무날"}
_COUNT = {"한", "두", "세", "네", "서", "너", "석", "넉", "몇", "여러", "다섯", "여섯", "일곱", "여덟", "아홉", "열", "스무", "수",
          "한두", "두세", "두서너", "서너", "네댓", "너댓", "대여섯", "예닐곱", "일고여덟", "여남은"}
_ALL_ALONG = ("내내", "두고두고")
_PLACE = ("뒤", "후", "전", "때", "다음", "안", "밖", "위", "옆", "앞", "중", "사이", "날")      # 때와 자리를 가리키는 말
_CONCESSION, _CAUSE = ("어도", "아도", "여도"), ("어", "아", "여", "어서", "아서", "여서")


def unread_claims(text: str, tokenize, is_named, product_nouns, consume, linking, is_foreign=lambda form: False, names=(),
                  making=frozenset()) -> list[tuple[str, str]]:
    """(주장, 종류) 목록. is_named(token): 접수한 제품명·주원료 안의 말인가. product_nouns: 제품을 부르는 말.
    consume: 먹고 마시는 행위. is_foreign(form): 기록에도 일상어에도 없는 말인가. names: 접수한 제품명·주원료."""
    from .clause_scope import LIVING
    toks = tokenize(text)
    n = len(toks)
    # "드세요"가 형용사로 읽히는 때가 있다. 보조 용언으로 붙은 "드시다"도 먹는 사람의 행위다
    eats = lambda t: t.form in consume or t.form == "맛보" or t.form.startswith("드세") or t.tag.startswith("VV") and t.form.endswith("먹이")
    acts = lambda t: (t.tag.startswith("VV") or t.tag == "XSV") and not eats(t)
    is_state = lambda t: (t.tag.startswith("VA") or t.tag == "XSA") and not eats(t)
    is_product = lambda t: is_named(t) or (t.tag == "NNG" and t.form in product_nouns)
    # "카카오매스"를 접수한 제품의 문구에서 "카카오"도 그 원료를 부르는 말이다
    in_name = lambda t: is_named(t) or t.tag in ("NNG", "NNP") and len(t.form) > 1 and any(t.form in name for name in names)
    found: list[tuple[int, int, str]] = []
    add = lambda a, b, kind=OTHER: found.append((a, b, kind))

    def left(i: int) -> int:
        while i and toks[i - 1].tag not in _STOP and not is_named(toks[i - 1]) \
                and not (toks[i - 1].tag == "EC" and toks[i - 1].form not in linking):
            i -= 1
        return i

    def eater_from(i: int) -> int:
        """먹는 이는 "임산부도 안심하고 먹을"처럼 앞 절의 임자이기도 하다. "맛도 좋고 먹기"처럼 앞 절이 성질이면 이어 보지 않는다."""
        i = left(i)
        while i > 1 and toks[i - 1].tag == "EC" and toks[i - 1].form in ("고", "며", "면서") and acts(toks[i - 2]):
            i = left(i - 1)
        return i

    def skip(i: int, *tags: str) -> int:
        while i < n and toks[i].tag in tags and not is_product(toks[i]):
            i += 1
        return i

    def modifies_product(i: int) -> bool:
        i = skip(i + 1, "XR", "XSA", "VA", "VA-I", "ETM", "MAG", "MM")
        return i < n and is_product(toks[i])

    for i, t in enumerate(toks):
        after = toks[i + 1] if i + 1 < n else None
        if t.tag == "NNP" and not is_named(t) and after and (after.tag in _JOSA or after.tag in ("NNP", "NNG")):
            add(i, i)
        if is_named(t) and t.tag.startswith("VV") and i and not is_named(toks[i - 1]):
            start = left(i)
            if any(x.tag == "JKB" and not (k and toks[k - 1].form in _PLACE) for k, x in enumerate(toks[:i]) if k >= start):      # "비 오는 날엔 볶은 귀리"의 날은 때다
                add(start, i)
        if t.tag == "JKB" and t.form == "보다":
            add(left(i), i)
        if t.tag == "VX" and t.form in ("않", "못하") and not is_named(t):
            add(left(i), i)
        if t.tag == "EC" and t.form in _CONCESSION and i:
            q = skip(i + 1, "MAG", "JX", "SP")
            rests = toks[i - 1].form in LIVING and not eats(toks[i - 1]) and not any(is_product(x) for x in toks[left(i):i])      # "쉬어 가도 괜찮아요"
            if q < n and (toks[q].tag.startswith(("VV", "VA")) or toks[q].tag == "XR") and not rests:
                add(left(i), q)
        if t.tag == "EC" and t.form in _CAUSE and i and acts(toks[i - 1]) and not is_named(toks[i - 1]):
            q = skip(i + 1, "MAG", "XR", "NNG", "JKS", "JX")
            if q + 1 < n and is_state(toks[q]) and (toks[q + 1].tag in ("EF", "EP") or toks[q + 1].tag == "ETM" and modifies_product(q + 1)):
                add(left(i), q + 1)
        if t.tag == "EF" and re.search("세요|십시오|시오", t.form):
            start = left(i)
            clause = toks[start:i]
            invites = any(x.tag == "VX" and x.form == "보" for x in clause)      # "발라 보세요"는 권유이지 취급 방법이 아니다
            if any(acts(x) for x in clause) and not invites and not any(eats(x) for x in clause) \
                    and any(x.tag == "JKB" and x.form in ("에", "에서") for x in clause):
                add(start, i)
        # "일주일의 피곤", "한 주를 여는"은 얼마나 가는지가 아니다. "아홉 달을 두어도"는 얼마나 가는지다
        if (end := _duration(toks, i)) is not None and (
                end + 1 >= n or toks[end + 1].tag not in ("JKG", "JKO")
                or toks[end + 1].tag == "JKO" and end + 3 < n and toks[end + 3].tag == "EC" and toks[end + 3].form in (*_CONCESSION, "면")) \
                and _about_product(toks, end, is_product):
            add(left(i), _predicate(toks, end), SHELF)
        if t.tag == "MAG" and t.form in _ALL_ALONG:
            add(left(i), _predicate(toks, i), SHELF)
        # 무엇을 하면 어떻게 되는지: 먹는 방법이 아니고 결과가 맛·느낌(형용사)이 아니면 제품의 성질이다
        if t.tag == "EC" and t.form == "면" and i and not any(eats(x) for x in toks[left(i):i]):
            q = skip(i + 1, "MAG")
            if q + 1 < n and toks[q].tag.startswith("VV") and not eats(toks[q]) and toks[q].form != "되" and toks[q + 1].tag in ("EF", "EP"):
                add(left(i), q + 1, SHELF)
        if eats(t) and (end := _allowed(toks, i)) is not None and (start := _who(toks, eater_from(i), i, is_product)) is not None:
            add(start, end + 1 if end + 1 < n and toks[end + 1].tag in ("EF", "ETM") else end, EATER)
        # "장이 약한 분도 걱정 없이 드세요", "신장이 안 좋아도 안심하고 마시는", "위염이 있는 분도 부담 없는 누룽지"
        if (eats(t) or t.form == "즐기" or t.form == "없" and i + 1 < n and toks[i + 1].tag == "ETM" and modifies_product(i + 1)) \
                and (start := _untroubled(toks, i, eats, is_product)) is not None:
            add(start, i + 1 if i + 1 < n and toks[i + 1].tag in ("EF", "ETM", "EC") else i, EATER)
        # "더부룩함이 없어요", "속 쓰림 없이", "체할 걱정 없는", "먹어도 탈이 없는"
        if t.form in ("없", "없이") and (start := _no_harm(toks, i, eats)) is not None:
            add(start, i + 1 if i + 1 < n and toks[i + 1].tag in ("EF", "ETM") else i, HARMLESS)
        # "냉장 보관하세요", "상온에서 보관할 수 있어요", "개봉 후 냉장 보관". "보관하기 편한"은 쓰는 사람의 편의다
        if t.tag == "NNG" and t.form in _KEEPING:
            verb = after is not None and after.tag == "XSV" and not (i + 2 < n and toks[i + 2].tag == "ETN")
            possible = after is not None and after.tag == "JKS" and i + 2 < n and toks[i + 2].form == "가능"
            headline = (after is None or after.tag in ("SF", "SP")) and i and toks[i - 1].tag in ("NNG", "JKB", "MAG")
            if verb or possible or headline:
                add(left(i), _predicate(toks, i), SHELF)
        # "안전합니다", "안전한 배즙"
        if t.tag in ("NNG", "XR") and t.form in _SAFE and after is not None and after.tag == "XSA" and i + 2 < n \
                and (toks[i + 2].tag == "EF" or toks[i + 2].tag == "ETM" and modifies_product(i + 2)):
            add(left(i), i + 2, SAFETY)
        # "매일 새로 만듭니다", "갓 짠 배즙". "매일 만나는"은 만드는 일이 아니다
        if t.tag == "MAG" and t.form in _REPEATED or t.tag == "NNG" and t.form in _REPEATED:
            q = skip(i + 1, "MAG", "JKB", "XR")
            if q + 1 < n and toks[q].tag.startswith("V") and toks[q].form in making and toks[q + 1].tag in ("EF", "EP", "ETM"):
                add(i, q + 1, MAKING)
        # "환자분께 알맞은", "아이에게 좋은"
        if t.tag == "JKB" and t.form in ("에게", "께", "한테") and i and not is_product(toks[i - 1]):
            q = skip(i + 1, "MAG", "JX")
            if q < n and is_state(toks[q]):
                add(left(i), q + 1 if q + 1 < n else q, EATER)
        # 이름 바로 앞에 조사 없이 붙은 말은 그 원료·제품의 자격이나 종류다
        if in_name(t) and i and not in_name(toks[i - 1]):
            start = i
            while start and toks[start - 1].tag in ("NNG", "NNP", "XPN", "XSN", "SL") and not in_name(toks[start - 1]):
                start -= 1
            said = text[toks[start].start:t.start].strip() if start < i else ""
            if start < i and toks[i - 1].form in _PLACE:      # "퇴근 뒤 배즙 한 포"
                continue
            if said and any(x.tag == "XPN" for x in toks[start:i]) or said and any(is_foreign(w) for w in (said.replace(" ", ""), *said.split())):
                add(start, i, STATUS)
        _by_structure(toks, i, add, left, skip, eats, acts, in_name, is_foreign, modifies_product)
    out = []
    for a, b, kind in found:
        while a < b and toks[a].tag.startswith("J"):      # 이름 뒤에서 시작하면 조사가 남는다
            a += 1
        out.append((text[toks[a].start:toks[b].start + toks[b].len], kind))
    # 이름 앞에 띄어쓰기 없이 붙은 말("햇찹쌀", "통참깨")도 자격이다. 분석기가 접두사를 다른 말로 읽을 수 있어 글자로 본다
    for name in {name for name in names if len(name) > 1}:
        for m in re.finditer(rf"[가-힣]+(?={re.escape(name)})", text):
            if not any(m.group() + name in other or text[max(0, m.end() - len(other)):m.end() + len(name)].endswith(other)
                       for other in names if len(other) > len(name)):
                out.append((m.group() + name, STATUS))
    return out


_REMOVE = {"빼", "없애", "줄이", "덜", "덜어내", "거르", "걷어내", "낮추"}
_CHOOSE = {"찾", "고르", "사", "팔리", "사랑받", "선택", "선호", "주문", "구매"}
_RAW = {"원물", "원료", "원재료", "재료", "생물"}


def _by_structure(toks, i, add, left, skip, eats, acts, in_name, is_foreign, modifies_product):
    """조사·어미·서술어의 관계로 보는 주장. 낱말 하나만으로는 아무것도 걸지 않는다."""
    from .clause_scope import HEAPS, LIVING, MANUAL
    n, t = len(toks), toks[i]
    form = lambda k: toks[k].form if 0 <= k < n else ""
    tag = lambda k: toks[k].tag if 0 <= k < n else ""
    ends = lambda k: k >= n or tag(k) in ("SF", "SP", "EF") or tag(k) == "VCP"
    # "쌀이 가득": 원료가 임자이고 서술어 없이 양으로 끝난다. "쌀 향이 가득"은 향이 임자다
    if t.tag == "MAG" and t.form in HEAPS and tag(i - 1) in ("JKS", "JX") and i > 1 and in_name(toks[i - 2]) and ends(skip(i + 1, "MAG", "XSA")):
        add(i - 2, i, CONTENT)
    # "쌀이 듬뿍 들었어요": 원료가 임자인 '들다'는 담겨 있다는 말이다
    if in_name(t) and tag(i + 1) == "JKS":
        k = skip(i + 2, "MAG", "XR", "XSA", "VA", "EC")
        if form(k) == "들" and tag(k).startswith("VV") and tag(k + 1) in ("EP", "EF", "ETM"):
            add(i, _predicate(toks, k), CONTENT)
    # "원재료 그대로"
    if t.form == "그대로" and i:
        k = i - 1
        while k > 0 and tag(k) in ("JX", "JKS", "JKG"):
            k -= 1
        raw = form(k) in _RAW or (form(k - 1) + form(k)) in _RAW and toks[k - 1].start + toks[k - 1].len == toks[k].start
        if raw:
            add(left(k), i, MAKING)
    # "쌀 말고는 없어요", "쌀 외에는 안 넣었어요", "쌀밖에 없어요"
    if in_name(t):
        k = i + 1
        apart = form(k) == "말" and form(k + 1) == "고" or form(k) in ("외", "이외", "밖에")
        if apart and any(x.form in ("없", "안", "않", "아니") for x in toks[k + 1:k + 6]):
            add(i, _predicate(toks, k), CONTENT)
    # 손이나 도구로 한 일. 먹고 느끼는 행위와 권유("직접 만들어 보세요")는 아니다
    if t.tag in ("EF", "ETM") and i:
        start = left(i)
        clause = toks[start:i]
        done = any(x.tag == "EP" and x.form in ("었", "았", "였", "엇") for x in clause)
        told = t.tag == "EF" and not re.search("세요|시오|시다|까$", t.form) or t.tag == "ETM" and modifies_product(i)
        verb = next((x for x in reversed(clause) if x.tag.startswith("VV")), None)
        tool = any(x.tag == "JKB" and x.form in ("에", "에서", "로", "으로") and k and clause[k - 1].tag in ("NNG", "NNP") and is_foreign(clause[k - 1].form)
                   for k, x in enumerate(clause))
        by_hand = any(x.form in MANUAL for x in clause)
        if told and verb is not None and acts(verb) and verb.form not in LIVING and (by_hand or tool and done):
            add(start, i, MAKING)
        # "당을 줄였어요", "쓴맛은 걷어냈어요"
        if told and verb is not None and verb.form in _REMOVE and (done or t.tag == "ETM") and any(x.tag in ("JKO", "JX") for x in clause):
            add(start, i, REMOVED)
        # "가장 많이 찾는", "제일 잘 팔려요": 여럿과 견주어 얼마나 고르는지
        most = any(x.form in ("가장", "제일") for x in clause)
        chosen = verb is not None and verb.form in _CHOOSE or any(x.form in _CHOOSE and x.tag == "NNG" for x in clause)
        if told and most and chosen:
            add(start, i, COMPARED)
    # "열면 바로 드셔야 해요": 먹는 때를 정한다
    if eats(t):
        k = i + 1
        while tag(k) == "EP":
            k += 1
        if form(k).endswith("야") and form(k + 1) in ("하", "되"):
            start = left(i)
            if start and toks[start - 1].tag == "EC":
                start = left(start - 1)
            add(start, min(k + 2, n - 1), WHEN)
    # "온 식구가 안심하고 먹어요": 모두에게 탈이 없다
    if t.tag == "JKS" and i and toks[i - 1].tag in _NOUN and any(x.tag == "MM" and x.form in ("온", "모든", "전") for x in toks[left(i):i]):
        for k in range(i + 1, min(i + 6, n)):
            if _at_ease(toks, k) is not None and any(eats(x) or x.form == "즐기" for x in toks[k + 1:k + 5]):
                add(left(i), _predicate(toks, k), EATER)
                break


def _duration(toks, i):
    """i에서 시작하는, 하루보다 긴 기간의 마지막 자리. "석 달", "3개월", "보름", "몇 주"."""
    t = toks[i]
    if t.tag == "NNG" and t.form in _SPAN:
        return i
    j = i + 1
    if t.tag in ("SN", "NR", "MM") or t.tag == "NNG" and t.form == "반":
        while j < len(toks) and toks[j].tag == "NR":
            j += 1
        if j < len(toks) and toks[j].tag in ("NNB", "NNG") and toks[j].form in _TIME_UNIT and (t.tag != "MM" or t.form in _COUNT):
            return j
    return None


def _about_product(toks, i, is_product):
    """기간이 걸리는 서술어가 제품을 말하는지. "일주일 동안 고생한 나"처럼 다른 것을 꾸미면 제품의 성질이 아니다."""
    n = len(toks)
    for k in range(i + 1, n):
        if toks[k].tag != "ETM":
            if toks[k].tag == "EF":
                return True
            continue
        head = k + 1
        while head < n and toks[head].tag in ("XR", "XSA", "VA", "VA-I", "ETM", "MAG", "MM"):
            head += 1
        if head >= n or is_product(toks[head]):
            return True
        if toks[head].tag != "NNB" and toks[head].form not in _PLACE:      # "마실 수 있어요", "지난 뒤에도"는 뒤 서술어까지 본다
            return False
    return True


def _predicate(toks, i):
    """i 뒤에서 처음 끝나는 서술어. 없으면 i."""
    for k in range(i + 1, len(toks)):
        if toks[k].tag in ("EF", "ETM", "SF"):
            return k if toks[k].tag != "SF" else k - 1
    return i


def _allowed(toks, i):
    """먹는 행위 뒤에 '해도 된다·하기 좋다'가 이어지면 그 끝자리. "먹을 수 있어요", "먹어도 돼요", "드시기 편한"."""
    n, j = len(toks), i + 1
    while j < n and toks[j].tag == "EP":
        j += 1
    if j >= n:
        return None
    if toks[j].tag == "ETM" and j + 2 < n and toks[j + 1].form == "수" and toks[j + 2].form == "있":
        return j + 2
    if toks[j].tag == "EC" and toks[j].form in _CONCESSION or toks[j].tag == "ETN":
        k = j + 1
        while k < n and toks[k].tag in ("JKB", "JX", "MAG"):
            k += 1
        if k < n and (toks[k].tag.startswith("VA") or toks[k].tag == "XR" or toks[k].form == "되"):
            return k
    return None


def _who(toks, start, end, is_product):
    """먹는 이로 적힌 말이 시작하는 자리. 조사로 본다: "아기도", "환자가", "세 살부터", "젖먹이에게"."""
    for k in range(start, end):
        t, after = toks[k], toks[k + 1] if k + 1 < end else None
        if after is None or is_product(t) or t.tag not in ("NNG", "NNP", "NNB", "NP", "XSN"):
            continue
        counted = t.tag == "NNB" and k and toks[k - 1].tag in ("MM", "SN", "NR") and t.form not in ("살", "세", "명", "분")
        if not counted and (after.tag in ("JKS", "JX") and after.form not in ("만", "마다") or after.form in ("에게", "께", "한테")):
            return start
    return None


_NOUN = ("NNG", "NNP", "NNB", "NP", "XSN")
_WHOLE = ("남김없이", "빠짐없이", "틀림없이", "끊임없이", "수없이")       # 탈이 없다는 말이 아니라 모두·계속이라는 말


def _at_ease(toks, j):
    """j에서 끝나는 '탈이 없다'는 말의 첫 자리. 무엇이 없다는 말(부담 없이, 문제없이)과 마음·몸이 편하다는 말(안심하고, 마음 놓고, 편하게)."""
    t, one, two = toks[j], toks[j - 1] if j else None, toks[j - 2] if j > 1 else None
    if t.tag == "MAG" and t.form.endswith("없이") and t.form not in _WHOLE:
        return j if t.form != "없이" else j - 1 if one and one.tag in ("NNG", "ETN") else None
    if t.tag == "MAG" and t.form in ("편히", "편안히"):
        return j - 1 if one and one.form == "마음" else j
    if t.tag == "EC" and one and t.form == "고":
        return j - 2 if two and (two.form, one.form) in (("안심", "하"), ("마음", "놓")) else None
    if t.tag == "EC" and one and t.form == "게":
        return j - 1 if one.form in ("편하", "편안하") else j - 2 if two and two.form in ("편안", "안전") and one.form == "하" else None
    return None


def _untroubled(toks, i, eats, is_product):
    """먹는 말(i) 앞에 '누구도·어떤 때에도 + 탈 없이'가 있으면 그 시작 자리.

    대상과 탈 없다는 말이 바로 이어져야 한다. "아이도 좋아하는 맛, 부담 없이 드세요"처럼 사이에 다른 서술어가 있으면 보지 않는다.
    """
    if toks[i].form == "없":        # "분도 부담 (이) 없는 누룽지"
        k = i - 1
        while k > 0 and toks[k].tag in ("JKS", "JX"):
            k -= 1
        start = k if toks[k].tag in ("NNG", "ETN") else None
    else:
        k = i - 1
        while k >= 0 and (start := _at_ease(toks, k)) is None:
            if not (toks[k].tag in ("MAG", "NNG", "NNP", "JKO", "MM", "SN", "NNB") or toks[k].tag == "EC" and toks[k].form in ("어", "아", "여")
                    or toks[k].tag.startswith("VV")):
                return None
            k -= 1
        if k < 0:
            return None
    if start is None:
        return None
    j = start - 1
    while j >= 0 and toks[j].tag == "MAG":
        j -= 1
    if j < 1:
        return None
    clause = j
    while clause and toks[clause - 1].tag not in ("SF", "SP", "EF"):
        clause -= 1
    told = any(x.tag in ("JKS", "JKO") for x in toks[clause:j])        # "속이 쓰린 날", "약을 먹는 중". "바쁜 날"은 몸 상태가 아니다
    if toks[j].tag == "EC" and toks[j].form in _CONCESSION:
        return clause if told and not eats(toks[j - 1]) else None
    if toks[j].tag == "JKB" and toks[j].form in ("에게", "께", "한테"):
        return clause
    if toks[j].tag != "JX" or toks[j].form not in ("도", "부터", "까지", "나", "이나", "라도", "이라도"):
        return None
    head = j - 1
    if toks[head].tag == "JKB" and toks[head].form == "에":
        head -= 1
        if head < 1 or toks[head].tag not in _NOUN:
            return None
        return clause if toks[head - 1].tag == "ETM" and told or toks[head - 1].tag == "NNG" and toks[head].tag == "NNG" else None
    counted = toks[head].tag == "NNB" and head and toks[head - 1].tag in ("MM", "SN", "NR") and toks[head].form not in ("살", "세", "명", "분")
    return clause if toks[head].tag in _NOUN and not counted and not is_product(toks[head]) else None


def _no_harm(toks, i, eats):
    """'없'(i)의 임자가 몸이나 제품에 생기는 일이면 그 시작 자리. 일을 이름으로 바꾼 말(더부룩함)이나 '~할 걱정', 먹은 뒤에 없다는 말로 본다."""
    k = i - 1
    while k > 0 and toks[k].tag in ("JKS", "JX"):
        k -= 1
    if k < 1:
        return None
    start = k
    while start and toks[start - 1].tag not in ("SF", "SP", "EF", "JX") and not (toks[start - 1].tag == "EC"):
        start -= 1
    if toks[k].tag == "ETN" or toks[k].form == "걱정" and toks[k - 1].tag == "ETM" and toks[k - 1].form in ("ᆯ", "을"):
        return start
    if toks[k].tag != "NNG":
        return None
    for q in range(k - 1, -1, -1):       # "먹어도 탈이 없는", "마신 뒤 불편이 없어요"
        if toks[q].tag in ("SF", "SP", "EF"):
            return None
        if eats(toks[q]):
            after = toks[q + 1]
            return q if after.tag == "EC" and after.form in _CONCESSION or after.tag == "ETM" and toks[q + 2].form in ("뒤", "후", "다음") else None
    return None
