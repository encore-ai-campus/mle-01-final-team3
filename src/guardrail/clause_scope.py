"""문구를 절로 나눠, 읽은 주장이 덮지 못한 나머지가 무엇인지 적는다. 광고의 적법성은 판단하지 않는다.

- VERIFIED: 절에 남은 말이 없거나 주장이 아닌 말뿐이고, 읽은 주장은 모두 확인된 제품 사실에 묶였다.
  근거가 덮은 자리는 claims에, 덮지 못한 자리와 그 말을 주장이 아니라고 본 이유는 rest에 남긴다. 근거 하나가 절 전체를 확인해 주지 않는다
- UNVERIFIED: 근거 없는 제품 사실 주장이 들어 있다
- NOT_A_CLAIM: 감각·감정, 때와 자리, 권유, 이름 부르기로만 이루어져 제품의 객관적 속성을 말하지 않는다. 그렇게 본 이유를 함께 적는다
- UNCLEAR: 위 어느 쪽인지 문장 구조로 정할 수 없다. 허위라는 뜻이 아니다

형태소 분석이 끝났다는 것은 이유가 되지 않는다. 뜻을 아는 말로 절이 모두 설명될 때만 NOT_A_CLAIM이고, 모르는 말이 하나라도 남으면 UNCLEAR다.
낱말 목록은 말의 부류(먹고 느끼는 행위, 몸의 상태, 비교 …)를 나눌 뿐이고 문구·제품 이름을 담지 않는다.
"""
from __future__ import annotations

from types import SimpleNamespace

VERIFIED, UNVERIFIED, NOT_A_CLAIM, UNCLEAR = "VERIFIED", "UNVERIFIED", "NOT_A_CLAIM", "UNCLEAR"
SCOPE_VERSION = "clause-2"

# 읽는 사람이 먹고, 느끼고, 만나고, 전하는 행위와 향·맛이 움직이는 모습. 제품을 어떻게 만들었는지가 아니다
EATING = frozenset("먹 마시 드시 들 맛보 즐기 삼키 씹 베 물 홀짝이 음미 집 뜨".split())
LIVING = EATING | frozenset("""만나 느끼 누리 챙기 찾 반하 빠지 사랑하 좋아하 기다리 기다려지 생각나 떠오르 떠올리 쉬 나누 전하 건네 드리 보내 머무르 머물 열 맞 맞이하
 달래 어울리 퍼지 번지 맴돌 감돌 피어오르 스미 물들 보 듣 읽 웃 걷 앉 놀 가 오 돌아가 돌아오 떠나 위하 시작되 고맙 어떻 꺼내 앉히 눕 설레 들뜨 신나 힘내 토닥이 당기 두근거리""".split())
_LIVING_ROOTS = frozenset("선물 시작 마무리 기억 사랑 휴식 산책 출근 퇴근 공부 운동 독서 음미 대화 여행 축하 응원 감사 위로 상상 기대 초대 함께 수고 고생".split())
_GIVING = frozenset("선물 전하 건네 드리 보내 나누".split())
_PREPARING = frozenset("타 젓 넣 우리 데우 끓이 식히 붓 따르 섞 곁들이 얹 뿌리 굽 데치".split())       # 먹는 사람에게 권할 때만 제품의 이력이 아니다
SENSE = frozenset("맛 향 향기 풍미 식감 여운 온기 느낌 기분 내음 단맛 마음 즐거움 행복 미소 웃음 설렘 감성 여유 기쁨 낭만 위로 사치 그리움 추억 재미 흥 운치 정취 평온 고요 쉼 빛깔 색 색감 소리 바삭 아삭".split())
_FEELING = SENSE - frozenset("맛 향 향기 풍미 식감 내음 단맛 온기".split())
_MOMENTS = frozenset("하루 아침 점심 낮 오후 오전 저녁 밤 새벽 주말 휴일 일상 순간".split())
_CARRIED = frozenset("손 품 무릎 어깨 입가 눈앞 가방 주머니".split())        # 먹는 사람이 들고 놓는 자리
_PRECIPITATION = frozenset({("눈", "내리"), ("비", "내리"), ("눈", "오"), ("비", "오")})
_HUMAN_ACTIVITIES = LIVING | frozenset("애쓰 달리 뛰 뛰어다니 사 일하 연습하 움직이".split())
_PERSONAL_RECIPIENTS = frozenset("나 너 우리 당신 저".split())
_IMAGERY = _MOMENTS | frozenset("봄 여름 가을 겨울 계절 달 별 노을 하늘 바람 햇살".split())
_TASTE_OR_AROMA = frozenset("맛 향 향기 내음 풍미".split())
_RECIPIENT_CASE = frozenset("에게 한테 께".split())
_SERVING_MEDIA = frozenset("물 생수 얼음물 탄산수 우유 두유 요거트 요구르트 아이스크림".split())
_SERVING_ACTIONS = frozenset("타 풀 찍 섞 젓 곁들이 띄우 얹 뿌리".split())
_SERVING_CONNECTORS = frozenset("어 아 여 어서 아서 여서".split())
_PASTIME_OBJECTS = frozenset("책 만화책 신문 잡지 음악 드라마 영화 퍼즐 창밖 풍경 수다".split())
_PASTIME_ACTIONS = frozenset("보 읽 듣 넘기 바라보 맞추 떨".split())
_CARRY_ACTIONS = frozenset("나가 다니 가 걷".split())
_BESIDE = frozenset("옆 곁 앞 위 근처".split())
DRAWN = {("손", "가"), ("눈길", "가"), ("마음", "가"), ("발길", "가")}        # 끌린다는 관용 표현. 이름말이 제품의 일부가 아니다
_BODY = frozenset("""몸 위 장 간 목 머리 피부 눈 뼈 관절 혈관 혈압 혈당 혈행 피로 면역 면역력 기력 소화 갈증 기침 감기 변비 붓기 체중 살 잠 수면 당뇨 염증 통증 숙취
 건강 활력 기운 힘 효과 효능 영양 체력 기억력 집중력 컨디션 다이어트 밸런스 질병 증상 체질""".split())
_OBJECTIVE = frozenset("""함유 담음 원산지 제조 섭취 함량 용량 중량 보관 원료 재료 내용 정보 배송 발송 포장 확인 프리미엄 완성 자연 본연 그대로 자체 정성 손길 부담 간편 편리 다양
 세트 구성 묶음 가지 크기 양 첫 우유 얼음 이름 이야기""".split())      # 일상어지만 제품의 속성을 말할 수 있는 말
_PEOPLE = frozenset("누구 모두 사람 가족 식구 아이 부모 어른 자녀 다들 분 손님 이웃 동료 친구 부모님".split())
_STATE = frozenset("""안전 무해 건강 신선 싱싱 깨끗 청결 순수 완전 완벽 충분 풍부 유일 독특 특별 간편 편리 편안 편하 든든 튼튼 강하 저렴 싸 비싸 많 적 높 낮 길 짧 빠르 느리 새롭 같 다르
 뛰어나 우수 탁월 확실 정확 가능 맑 가득 꼼꼼 엄격 투명 정직 낫 괜찮""".split())       # 재거나 견줄 수 있는 성질. 감각이 아니다
_DEGREE = frozenset("가장 제일 최고 최고로 더 더욱 덜 훨씬 유난히 특히 많이".split())
_ONLY = frozenset("오직 오로지 단지 단 다만 유일 전부 모두 다 몽땅 온통".split())
_ALWAYS = frozenset("절대 절대로 전혀 항상 늘 언제나 끝까지 내내 두고두고 오래 오래오래 영원히 거뜬히 금방 금세 즉시 곧바로 확실히 완전히".split())
MANUAL = frozenset("직접 손수 일일이 하나하나 하나씩 새로 갓 방금 그대로 통째로 통째".split())
HEAPS = frozenset("듬뿍 가득 가득히 한가득 푸짐히 잔뜩".split())
_INSTITUTION = frozenset("병원 약국 공장 농장 목장 연구소 실험실 연구실 산지 밭 바다 현지 본사 매장 공방".split())
_SITUATION = frozenset("때 날 길 중 후 뒤 전 순간 시간 동안".split())
_KEEPING_ACTS = frozenset("두 놓 넣 보관 묵히 재우".split())       # 먹는 방법이 아니라 보관·제조일 수 있는 행위
_EVOKING = frozenset("떠오르 생각나 그립 그리워지 떠올리 기억나 닮".split())
_BREAK = ("고", "며", "면서", "지만", "는데")
# 섭취 지침인지는 아래 말이 있느냐가 아니라, 그 말이 먹는 동작을 꾸미느냐로 정한다 (_regimen)
_INGEST = frozenset("먹 마시 드시 삼키 홀짝이".split())        # 맛보고 즐기고 만나는 체험은 넣지 않는다
_REPEAT = frozenset("매일 매일매일 날마다 나날이 매번 매주 매달 매월 매년 매끼 매끼니 자주 수시로".split())
_STEADY = frozenset("꾸준히 계속 줄곧 내리 한결같이".split())
_MUST = frozenset("꼭 반드시 필히 기필코".split())
_OPENING = frozenset("뜯 열 따 까 개봉".split())


def measurable(form):
    """재거나 견주거나 확인할 수 있는 성질을 부르는 말인가."""
    return form in _STATE or form in _BODY


def _eating_verbs(tokens, text):
    """분석기가 "타 드세요"의 '드시다'를 보조 용언이나 형용사('드세다')로, "마셔요"를 '말다'로 읽은 자리를 바로잡는다. 활용형의 글자가 같을 때만."""
    out, skip = [], 0
    for i, t in enumerate(tokens):
        if skip:
            skip -= 1
            continue
        after, written = tokens[i - 1].tag if i else "", text[t.start:t.start + 2]
        if written in ("드세", "드시", "드셔", "드십") and t.form in ("들", "드세", "드시") and after in ("EC", "MAG", "JKO", "JKB", "JX", "NNG", "NNB", ""):
            t = SimpleNamespace(form="드시", tag="VV", start=t.start, len=t.len)
        elif t.form == "드세요" or t.form == "어요" and out and out[-1].form == "드시":
            t = SimpleNamespace(form="세요", tag="EF", start=t.start, len=t.len)
        elif written in ("마시", "마셔", "마십") and t.form == "말" and i + 1 < len(tokens) and tokens[i + 1].form == "시":
            t, skip = SimpleNamespace(form="마시", tag="VV", start=t.start, len=tokens[i + 1].start + tokens[i + 1].len - t.start), 1
        out.append(t)
    return out


def _split(tokens):
    out, start = [], 0
    for i, t in enumerate(tokens):
        nxt = tokens[i + 1] if i + 1 < len(tokens) else None
        carry = (t.form == "고" and nxt is not None and nxt.form in _CARRY_ACTIONS and i > start
                 and tokens[i - 1].form == "넣" and any(x.form in _CARRIED for x in tokens[start:i - 1]))
        if t.tag in ("SF", "SP", "SE") or t.tag == "EF" and not (nxt and nxt.tag in ("SF", "SP", "SE", "JX")) \
                or t.tag == "EC" and t.form in _BREAK and nxt and nxt.tag != "VX" \
                and not carry and not (t.form == "고" and nxt.tag == "VV" and nxt.form in EATING):
            out.append((start, i + 1))
            start = i + 1
    if start < len(tokens):
        out.append((start, len(tokens)))
    return out


def _stated(text, claim, tokens, sentences):
    """주장의 자리를, 묶인 근거에 이어진 그대로 적힌 말까지 넓힌다. "지구성 운동 시 [피로개선에 도움]", "총 내용량 [500mg]"."""
    a, b = claim["span"]
    squash = lambda value: "".join(value.split())
    said = [squash(sentences.get(e, "")) for e in claim["evidence"]]
    for t in reversed([t for t in tokens if t.start < a]):
        whole = claim["role"] == "total" and t.form in ("총", "전체", "내", "내용", "내용량", "양", "량", "용량", "중량")
        daily = claim["role"].startswith("daily") and t.form in ("하루", "일일")        # 근거의 "1일"과 견준 말이다
        if not whole and not daily and not any(squash(text[t.start:b]) in s for s in said):
            break
        a = t.start
    for t in (t for t in tokens if t.start >= b):
        if not any(squash(text[a:t.start + t.len]) in s for s in said):
            break
        b = t.start + t.len
    return [a, b]


def _rest(text, lo, hi, shown, proved, why, said=()):
    """확인한 절에서 주장의 자리가 덮지 못한 글자 묶음과, 그것을 따로 확인하지 않아도 된다고 본 이유.
    said: [(넓힌 자리, 근거 문장)]. 근거에 이어진 말이면 그 문장(quote)도 보내 백엔드가 견준다."""
    out = []
    for i in range(lo, hi):
        if not text[i].isalnum() or any(a <= i < b for a, b in shown):
            continue
        reason = "근거에 이어서 적힌 말" if any(a <= i < b for a, b in proved) else why
        if out and out[-1]["reason"] == reason and not any(c.isalnum() for c in text[out[-1]["span"][1]:i]):
            out[-1]["span"][1] = i + 1
        else:
            source = next((s for (a, b), s in said if a <= i < b and s), None)
            out.append({"span": [i, i + 1], "reason": reason, **({"quote": source} if source else {})})
    return out


def clauses(text, claims, tokenize, is_named, is_product, everyday, cited=(), sentences=None):
    """[{span, verdict, reason}]. claims: 이 문구에서 읽은 주장과 근거. everyday(form): 객관적 주장을 담지 않는 일상어인가.
    sentences: 근거 ID → 확인된 제품 사실의 문장."""
    tokens, out = _eating_verbs(tokenize(text), text), []
    lost, claims = [c for c in claims if not c["span"]], [c for c in claims if c["span"]]
    proved = [_stated(text, c, tokens, sentences or {}) for c in claims if c["evidence"]] + [list(s) for s in cited]
    for a, b in _split(tokens):
        part = tokens[a:b]
        lo, hi = part[0].start, part[-1].start + part[-1].len
        if all(t.tag.startswith("S") and t.tag not in ("SL", "SH", "SN", "SW") for t in part):
            continue
        overlap = lambda c: c["span"][0] < hi and lo < c["span"][1]
        bad = [c for c in claims if not c["evidence"] and overlap(c)]
        if bad:
            out.append({"span": [lo, hi], "verdict": UNVERIFIED, "reason": bad[0]["kind"] or "근거 없음"})
            continue
        rest = [t for t in part if not any(x <= t.start and t.start + t.len <= y for x, y in proved)]
        known = any(c["evidence"] and overlap(c) for c in claims)
        end = next((k for k in range(b - 1, len(tokens)) if tokens[k].tag == "EF"), None)
        request = end is not None and tokens[end].form.endswith(("세요", "시오", "시죠", "시다"))
        # "드세요."처럼 마침표가 붙은 절도 권유로 읽는다. 먹는 방법 권유로 풀어 주는 자리(request)는 넓히지 않는다
        own = next((t for t in part if t.tag == "EF"), None)
        asked = request if own is None else own.form.endswith(("세요", "시오", "시죠", "시다", "자", "라"))
        problem, why = _read(part, rest, known, request, asked, is_named, is_product, everyday)
        if known and not problem:
            problem = _attached(part, {id(t) for t in rest}, [s for s in proved[:sum(bool(c["evidence"]) for c in claims)] if s[0] < hi and lo < s[1]], asked, is_named, is_product)
        clause = {"span": [lo, hi], "verdict": UNCLEAR if problem else VERIFIED if known else NOT_A_CLAIM, "reason": problem or why}
        if clause["verdict"] == VERIFIED:
            clause["rest"] = _rest(text, lo, hi, [c["span"] for c in claims if c["evidence"]], proved, why,
                                   [(p, next((sentences[e] for e in c["evidence"] if (sentences or {}).get(e)), None)) for p, c in zip(proved, [c for c in claims if c["evidence"]])])
        out.append(clause)
    if lost and not any(c["verdict"] in (UNVERIFIED, UNCLEAR) for c in out):       # 어디를 말한 것인지 모르는 주장이 있는데 걸린 절이 없다
        return [{"span": [0, len(text)], "verdict": UNVERIFIED if any(not c["evidence"] for c in lost) else UNCLEAR, "reason": "위치를 모르는 주장"}]
    return out


def _attached(part, kept, spans, asked, is_named, is_product):
    """근거에 묶인 말을 꾸며 그 뜻을 넓히거나 다른 사실을 잇는 말이 있는가. "단숨에 [혈행 개선에 도움]", "임산부의 […]", "[…]을 줄 수 있어 웃어요".

    어떤 낱말인지가 아니라 어디에 걸리는지로 정한다. "오늘 만나는 […]"의 '오늘'은 '만나는'에 걸리므로 넘어간다.
    """
    tag, form = lambda i: part[i].tag if 0 <= i < len(part) else "", lambda i: part[i].form if 0 <= i < len(part) else ""
    product = lambda i: 0 <= i < len(part) and (is_named(part[i]) or is_product(part[i]))
    wider = "확인된 사실의 때·정도·대상을 넓힐 수 있는 말"
    for a, b in spans:
        i = max((k for k, t in enumerate(part) if t.start < a), default=-1)
        while i >= 0:
            if id(part[i]) not in kept or product(i) or tag(i).startswith("X") and product(i - 1):
                i -= 1
            elif tag(i) in ("ETM", "EF") or tag(i) == "SP" and tag(i - 1).startswith(("N", "S")):       # 앞말은 제 이름말을 꾸미거나 따로 선 말이다
                break
            elif tag(i) == "EC":
                if not (form(i) in ("면", "으면") and form(i - 1 - (tag(i - 1) == "EP")) in _INGEST):        # "마시면 …에 도움": 먹는다는 말일 뿐이다
                    return wider
                i -= 2 + (tag(i - 1) == "EP")
            elif tag(i).startswith("J"):
                if not product(i - 1) and tag(i) != "JKO":
                    return wider
                i -= 2
            elif tag(i).startswith(("N", "SN", "SL", "SH", "XPN", "XR", "MM")) and product(i + 1):      # "이 홍삼정은": 제품을 꾸미는 말은 _read가 본다
                i -= 1
            elif tag(i).startswith(("N", "MM", "MAG", "SN", "SL", "SH", "X", "V")):
                return wider
            else:
                i -= 1
        j = next((k for k, t in enumerate(part) if t.start >= b), len(part))
        ends = [k for k in range(j, len(part)) if form(k) == "있" and form(k - 1) == "수" or form(k - 2) == "수" and form(k) == "있" and tag(k - 1) == "JX"]
        if ends:        # "도움을 [바로] 줄 수 있는": 확인된 서술어 안에 끼운 말
            if any(tag(k).startswith(("MA", "N", "MM", "S")) and form(k) != "수" for k in range(j, ends[0])):
                return wider
            j = ends[0] + 1
        elif tag(j) == "VCP":
            j += 1
        elif tag(j) != "EC":
            continue
        if tag(j) == "EC" and form(j) not in _BREAK and not form(j).endswith("요") and not asked and not any(t.form in _GIVING for t in part[j:]):
            return "확인된 사실에서 이어지는 결과로 읽히는 말"
    return None


def _regimen(part, kept, request):
    """때·개봉·필수성·결과가 먹는 동작에 걸려 단순한 권유를 넘는가. 걸리면 이유, 아니면 None. 횟수나 날짜, 효능을 지어내지 않는다."""
    tag, form = lambda i: part[i].tag if 0 <= i < len(part) else "", lambda i: part[i].form if 0 <= i < len(part) else ""
    acts = [i for i, t in enumerate(part) if t.tag.startswith("VV") or tag(i + 1) == "XSV"]

    def ending(i):        # 이 동작에 붙은 어미
        i += 2 if tag(i + 1) == "XSV" else 1
        while tag(i) == "EP":
            i += 1
        return i

    def eaten(i):         # i가 꾸미는 동작이 먹는 동작이면 그 자리. "챙겨 드세요"처럼 이어진 동작은 따라가고, "매일 웃는 …"처럼 이름말을 꾸미면 멈춘다
        for k in (k for k in acts if k > i):
            if form(k) in _INGEST or form(k) == "들" and tag(ending(k)) == "EF":
                return k
            if tag(ending(k)) != "EC" or form(ending(k)) not in ("어", "아", "어서", "아서", "고"):
                return None
        return None

    wished = lambda k: tag(ending(k)) == "ETN" and all(tag(x) in ("JKO", "JX") or tag(x).startswith("S") for x in range(ending(k) + 1, len(part)))      # "매일 드시길"
    asked = lambda k: k is not None and (request and tag(ending(k)) not in ("ETM", "ETN") or wished(k))
    own = [i for i, t in enumerate(part) if id(t) in kept]
    repeat = [i for i in own if form(i) in _REPEAT and (tag(i) == "MAG" or tag(i) == "NNG" and not tag(i + 1).startswith("J"))
              or form(i) == "마다" and tag(i) == "JX" and form(i - 1) not in _PEOPLE | _INSTITUTION]
    steady = [i for i in own if tag(i) == "MAG" and form(i) in _STEADY]
    if any(asked(eaten(i)) for i in repeat):
        return "되풀이해 먹는 때를 정하는 말"
    if any(eaten(i) is not None and eaten(i) == eaten(j) and tag(ending(eaten(i))) != "ETM" for i in repeat for j in steady):
        return "되풀이해 먹는 때를 정하는 말"        # "매일 꾸준히 마셔요": 권유인지 이야기인지 말투로는 모른다
    if repeat and steady and all(t.tag in ("MAG", "NNG", "NNB", "JX", "SP", "SF") for t in part) and not any(t.tag in ("NNG", "NNB") and form(i + 1) != "마다" and i not in repeat for i, t in enumerate(part)):
        return "되풀이해 먹는 때를 정하는 말"        # "아침마다 꾸준히": 동작을 줄였다
    if any(asked(eaten(i)) and eaten(i) == eaten(j) for i in steady for j in own if tag(j) == "MAG" and form(j) in _MUST):
        return "계속 먹어야 한다고 정하는 말"
    for i in acts:
        end = ending(i)
        if i not in own or tag(end) != "EC":
            continue
        if form(i) in _OPENING and form(end) in ("면", "으면", "거든", "자마자") and not (tag(i - 1) == "JKO" and form(i - 2) in _FEELING) and asked(eaten(i)):
            return "개봉한 뒤 먹는 때를 정하는 말"
        # "드실수록 좋아요": 무엇이 좋은지 적지 않으면 맛인지 효과인지 알 수 없다. "씹을수록 맛이 좋아요"는 적었다
        if form(i) in _INGEST and (form(end).endswith("수록") or form(end) in ("면", "으면") and any(eaten(k) == i for k in repeat + steady)):
            after = range(end + 1, len(part))
            if any(tag(k).startswith("VA") and form(k) in ("좋", "낫", "다르", "괜찮") for k in after) and not any(form(k) in SENSE for k in after):
                return "먹을수록 무엇이 나아지는지 적지 않은 말"
    return None


def _read(part, rest, known, request, asked, is_named, is_product, everyday):
    """(설명하지 못한 이유, 주장이 아니라고 본 이유)."""
    kept, seen = {id(t) for t in rest}, []
    form_at = lambda i: part[i].form if 0 <= i < len(part) else ""
    tag_at = lambda i: part[i].tag if 0 <= i < len(part) else ""

    def case(i):        # 이 이름말에 붙은 조사
        i += 1
        while tag_at(i) in ("XSN", "NNG", "NNP") and part[i].start == part[i - 1].start + part[i - 1].len:
            i += 1
        return i

    def verb_after(i):
        return next(((k, part[k]) for k in range(i + 1, len(part)) if part[k].tag.startswith("VV") or part[k].tag == "XSV"), (None, None))

    # These relations bind individual ambiguous words to the reader or to an
    # impression. Every other word still goes through the claim checks below.
    roles = {}
    if not known:
        for i, token in enumerate(part):
            if token.tag == "VV" and token.form in _SERVING_ACTIONS and asked and tag_at(i + 1) == "EC":
                j = i - 1
                while tag_at(j) == "MAG" and form_at(j) in ("조금", "살짝"):
                    j -= 1
                # An explicit consumer invitation makes this an accompaniment,
                # not a statement that the product was made with the medium.
                if (form_at(i + 1) in _SERVING_CONNECTORS and form_at(i + 2) in _INGEST
                        and ((form_at(j) == "에" and form_at(j - 1) in _SERVING_MEDIA)
                             or (tag_at(j) == "JKO" and token.form in ("곁들이", "띄우", "타") and everyday(form_at(j - 1))))
                        and tag_at(j - 2) != "ETM" and tag_at(j - 1) == "NNG"):
                    roles[j - 1] = roles[i] = "소비자의 제공 방법 권유"
            if token.tag == "VV" and token.form in _PASTIME_ACTIONS and tag_at(i - 1) == "JKO" and form_at(i - 2) in _PASTIME_OBJECTS:
                if tag_at(i + 1) == "EC" and form_at(i + 1) in ("며", "면서"):
                    roles[i - 2] = roles[i] = "소비자가 하는 일상 활동"
            if token.tag == "VV" and token.form == "넣" and form_at(i + 1) == "고" and form_at(i + 2) in _CARRY_ACTIONS:
                j = i - 1 - (form_at(i - 1) in ("쏙", "가볍게"))
                if form_at(j) == "에" and form_at(j - 1) in _CARRIED and tag_at(i + 3) == "EF":
                    roles[j - 1] = roles[i] = roles[i + 2] = "소비자가 들고 가는 행동"
            if token.tag == "JX" and token.form == "만" and form_at(i - 1) in _RECIPIENT_CASE and form_at(i - 2) in _PERSONAL_RECIPIENTS:
                if form_at(i + 1) in _GIVING | {"주"} and form_at(i + 2) == "고" and form_at(i + 3) == "싶":
                    roles[i] = roles[i + 1] = "선물 받는 사람의 범위"
            if token.tag == "VV" and token.form in _HUMAN_ACTIVITIES and tag_at(i + 1) == "ETM":
                if tag_at(i + 2) == "NP" and form_at(i + 2) in _PERSONAL_RECIPIENTS and form_at(i + 3) in _RECIPIENT_CASE:
                    roles[i] = "받는 사람의 행동"
                    if form_at(i - 1) in ("종일", "하루종일") and tag_at(i - 1) in ("NNG", "MAG"):
                        roles[i - 1] = "받는 사람의 행동"
            if token.tag == "VV" and token.form == "닮" and tag_at(i - 1) == "JKO" and form_at(i - 2) in _IMAGERY:
                if tag_at(i + 1) == "ETM" and i + 2 < len(part) and (is_named(part[i + 2]) or is_product(part[i + 2])):
                    roles[i] = "빗댄 말"
            if token.tag == "VV" and token.form == "끌리":
                cause = i - 1
                while tag_at(cause) == "MAG" and form_at(cause) not in _ALWAYS | _ONLY | _DEGREE:
                    cause -= 1
                if tag_at(cause) == "JKB" and form_at(cause) == "에" and form_at(cause - 1) in _TASTE_OR_AROMA:
                    roles[i] = "맛·향에 대한 느낌"
            if token.tag == "VV" and token.form in ("닿", "스치"):
                if form_at(i - 2) in ("코끝", "입안") and form_at(i - 1) == "에" and tag_at(i - 3) == "JKS" and form_at(i - 4) in _TASTE_OR_AROMA:
                    roles[i - 2] = roles[i] = "맛·향을 느끼는 자리"

    # A precipitation noun can share a surface form with a body part. Treat it as
    # scenery only in an adnominal weather phrase modifying a time or place.
    weather = set()
    if not known:
        for i, token in enumerate(part):
            j = case(i)
            k = j + (tag_at(j) == "JKS")
            if (tag_at(i) == "NNG" and not (is_named(token) or is_product(token))
                    and (token.form, form_at(k)) in _PRECIPITATION and tag_at(k) == "VV"
                    and tag_at(k + 1) == "ETM" and tag_at(k + 2) in ("NNG", "NNB")
                    and (form_at(k + 2) in _MOMENTS | _SITUATION or form_at(k + 3) in ("에", "에서"))
                    and not (is_named(part[k + 2]) or is_product(part[k + 2]))):
                weather.update((i, k))

    def serving(i):
        """"가방에 넣어 다니는", "우유에 타 드세요", "얼음을 띄워 한 잔": 먹는 사람이 먹으려고 하는 앞 동작인가. 제조·보관이면 아니다."""
        noun, how = form_at(i - 2), (form_at(i - 1), form_at(i))
        if tag_at(i + 1) != "EC" or tag_at(i - 2) != "NNG" or noun in _INSTITUTION or noun in _BODY:
            return False
        if how[0] in ("을", "를"):        # 무엇을 넣었다는 말은 들어 있는 것일 수 있다. 마실 때 띄우고 곁들이는 것만 본다
            return how[1] in ("띄우", "곁들이") and form_at(len(part) - 1) in ("잔", "모금") and everyday(noun)
        if how[0] != "에" or not (noun in _BESIDE if how[1] == "두" else how[1] in _PREPARING and (everyday(noun) or noun in _CARRIED)):
            return False
        k = next((k for k in range(i + 2, len(part)) if part[k].tag != "MAG"), None)
        if how[1] == "넣" and k is not None and part[k].form != "다니":        # "냉장고에 넣어 드세요"는 보관일 수 있다
            return False
        return k is not None and (part[k].form in EATING or part[k].form == "다니") and part[k].tag in ("VV", "VX") and (form_at(k + 1) == "는" or request)

    served = {k for i in range(2, len(part)) if part[i].tag == "VV" and serving(i) for k in (i - 2, i)}
    # "입맛 없을 때", "영화 볼 때": 때를 말하는 앞부분은 읽는 사람의 형편이다. 몸의 상태면 그때 먹으면 어떻다는 말이 된다
    moment = max((k for k, t in enumerate(part) if t.form in _SITUATION and t.tag in ("NNG", "NNB") and tag_at(k - 1) == "ETM"), default=-1)
    # "아플 때 드세요", "지칠 때 한 잔": 어떤 상태일 때 먹으라는 말은 그때 먹으면 낫다는 말일 수 있다. "비 오는 날", "영화 볼 때"처럼 하는 일이나 날씨는 아니다
    if moment >= 2 and (any(t.form in EATING and t.tag == "VV" for t in part[moment:]) or any(
            t.form in ("잔", "입", "모금") and tag_at(k - 1) in ("MM", "NR", "SN") for k, t in enumerate(part) if k > moment)):
        at = moment - 3 if tag_at(moment - 2) in ("XSV", "XSA") else moment - 2
        if form_at(at) not in LIVING | _LIVING_ROOTS or part[at].tag.startswith("VA"):
            return "어떤 때 먹으라고 정하는 말", None
    ruled = _regimen(part, kept, asked)
    if ruled:
        return ruled, None
    # "보관하기 편한": 제품의 성질이 아니라 쓰는 사람의 편의다
    handy = next((k for k, t in enumerate(part) if t.tag == "ETN" and any(x.form in ("편하", "쉽", "좋") for x in part[k + 1:k + 3])), None)
    easy = () if handy is None else range(handy - 2 if tag_at(handy - 1) == "XSV" else handy - 1, handy + 3)
    helps = known and [t.form for t in part if t.tag.startswith(("VV", "NNB", "VA", "VX"))][-3:] == ["주", "수", "있"]
    for i, t in enumerate(part):
        if id(t) not in kept or t.tag.startswith(("J", "E")) and not (t.tag == "JX" or t.form in ("보다", "만큼") or t.form.endswith("야") or t.form in ("어도", "아도", "여도")):
            continue
        f, tag, j = t.form, t.tag, case(i)
        particle, reader = (form_at(j), tag_at(j)), i < moment
        if i in roles:
            seen.append(roles[i])
            continue
        if i in weather:
            seen.append("때와 자리")
            continue
        if tag == "JX":
            if f == "만" and tag_at(i - 1) == "MAG" and form_at(i - 1) not in _ONLY | _DEGREE and not any(t.form in EATING for t in part):       # "자꾸만 손이 가요"의 '만'은 강조다. "꾸준히만 드세요"는 조건이다
                continue
            if f in ("만", "뿐", "밖에", "조차", "마저") and not (tag_at(i - 1) == "NP"):
                return "그것뿐이라는 말", None
            continue
        if tag in ("JKB", "JKC", "JKS", "JKO") or tag == "EC":
            if f in ("보다", "만큼"):
                return "다른 것과 견주는 말", None
            if f.endswith("야") or f in ("어도", "아도", "여도"):
                return "조건이나 허락을 말함", None
            continue
        if f in MANUAL:         # 분석기가 이름말로 읽어도("통째/NNG 로") 만든 방식일 수 있다
            return "만든 방식일 수 있는 말", None
        if tag in ("SF", "SP", "SS", "SE", "SO", "XSV", "XSA", "XSN", "VCP", "IC", "MAJ"):
            if tag == "XSN" and f not in ("들", "님", "쯤", "껏") and not (f == "적" and (everyday(form_at(i - 1)) or form_at(i - 1) in SENSE)):
                return "뜻을 정하지 못한 말", None
            continue
        if is_named(t) or is_product(t):
            seen.append("제품 이름")
            continue
        if tag in ("SN", "NR", "SL", "SH", "SW", "XPN", "VCN"):
            return "수치·외국어·부정 같은 따로 확인할 말", None
        if i in served or (f == "다니" or f == "들" and tag == "VX") and i - 2 in served:
            seen.append("먹는 방법 권유")
            continue
        if i in easy and f not in _BODY and (tag.startswith("V") or tag == "NNG"):
            seen.append("쓰는 편의")
            continue
        if tag == "MM":
            if f in ("온", "모든", "전", "온갖", "여러", "첫", "새", "옛", "순", "총"):
                return "범위나 상태를 정하는 말", None
            continue
        root = tag_at(i + 1) in ("XSA", "XSV")
        if tag.startswith("VX"):
            if f in ("않", "못하", "말"):
                return "부정하는 말", None
            if tag_at(i - 1) == "JKO" and form_at(i - 2) in _FEELING:
                continue
            if f not in ("보", "주", "있", "싶", "하", "지", "가", "오"):       # 분석기가 본용언을 보조 용언으로 읽을 때가 있다
                return "제품에 한 일이나 제품의 작용일 수 있는 말", None
            continue
        if tag.startswith("VA") or tag == "XR" or root and tag_at(i + 1) == "XSA":
            if reader and f not in _BODY:
                seen.append("때와 자리")
                continue
            if helps and f == "있":
                continue
            if f == "같" and tag_at(i - 1) == "NNG":
                seen.append("빗댄 말")
                continue
            if f in _STATE or f in _BODY or f in ("없", "아니"):
                return "재거나 확인할 수 있는 성질", None
            # "젊어져요", "날씬해지는": 먹고 달라진다는 말은 효과일 수 있다. 달라지는 것이 기분이라고 적혀 있을 때만 느낌이다
            later = i + 2 if root else i + 1
            if tag_at(later) == "EC" and form_at(later + 1) == "지" and tag_at(later + 1).startswith("VX") and f not in SENSE | _EVOKING \
                    and not any(x.form in _FEELING and y.tag in ("JKS", "JX") for x, y in zip(part[:i], part[1:i])):
                return "상태가 달라진다는 말", None
            seen.append("감각·느낌")
            continue
        if tag == "MAG":
            if f in _DEGREE:
                return "정도를 견주는 말", None
            if f in _ONLY:
                return "그것뿐이라는 말", None
            if f in _ALWAYS or f.endswith("없이"):
                return "언제나·문제없다는 말", None
            if f in HEAPS and not any(x.form in SENSE for x in (*part[max(0, i - 3):i], *part[i + 1:i + 4])):
                return "들어 있는 양일 수 있는 말", None
            continue
        if tag.startswith("VV"):
            if f == "들" and any(x.tag == "JKS" and (is_named(y) or is_product(y)) for y, x in zip(part[:i], part[1:i])):
                return "들어 있다는 말", None         # "생강이 들었어요". 손에 들거나 먹는 행위가 아니다
            if f in LIVING or f == "하" and form_at(i - 1) == "함께" or f == "나" and form_at(i - 1) in ("생각", "기억"):
                seen.append("먹고 느끼는 행위")
                continue
            # "추억을 만드는", "아침을 깨우는": 감정이나 때가 목적어면 제품에 한 일이 아니다
            if tag_at(i - 1) == "JKO" and form_at(i - 2) in _FEELING | _MOMENTS:
                seen.append("감각·느낌")
                continue
            # "영화 볼 때", "두고 싶은": 읽는 사람의 형편과 바람이다
            if reader and tag_at(i + 1) == "ETM" and form_at(i + 1) in ("는", "ᆯ", "을") or form_at(i + 1) == "고" and form_at(i + 2) == "싶":
                seen.append("때와 자리")
                continue
            # "집어 드세요", "식혀서 드세요": 먹으라는 권유에 딸린 행위
            if request and f not in _KEEPING_ACTS and tag_at(i + 1) == "EC" and any(x.form in EATING or x.form.startswith("드세") for x in part[i + 2:i + 4]):
                seen.append("먹는 방법 권유")
                continue
            # "배즙으로 채우는 오후": 때를 꾸미는 말은 그때 읽는 사람이 하는 일이다
            if tag_at(i + 1) == "ETM" and form_at(i + 1) == "는" and tag_at(i + 2) == "NNG" and form_at(i + 2) not in _OBJECTIVE \
                    and not is_product(part[i + 2]) and not is_named(part[i + 2]) and everyday(form_at(i + 2)):
                seen.append("때와 자리")
                continue
            if helps and f == "주":
                continue
            if f in _PREPARING - _KEEPING_ACTS and request and tag_at(i + 1) not in ("EP", "ETM"):
                seen.append("먹는 방법 권유")
                continue
            return "제품에 한 일이나 제품의 작용일 수 있는 말", None
        if root:       # "선물하다", "시작하다"
            if f not in _LIVING_ROOTS:
                return "제품에 한 일이나 제품의 작용일 수 있는 말", None
            seen.append("먹고 느끼는 행위")
            continue
        if tag == "NP" and f not in _PEOPLE:
            continue
        if form_at(i + 1) == "동안" and tag == "NNG" and verb_after(i)[1] is not None:      # 얼마나 오래 한 일인지는 뒤의 서술어로 본다
            continue
        # 이름말
        if f == "위" and tag_at(i - 1) in ("NNG", "NNP", "ETM", "JKG") and particle[1] in ("JKB", "JKG", "SF", ""):
            seen.append("때와 자리")
            continue
        glued = i and len(f) == 1 and part[i - 1].start + part[i - 1].len == t.start and tag_at(i - 1) == "NNG"
        if glued and form_at(i + 1) in ("에", "에서"):      # "캠핑장에서"의 장은 몸이 아니다
            continue
        if reader and f not in _BODY:
            seen.append("때와 자리")
            continue
        if f in _BODY or f == "속" and particle[1] in ("JKS", "JX", "JKO"):
            return "몸의 상태나 효과를 말함", None
        if f in _PEOPLE and (particle[1] == "JKS" or particle[1] == "JX" and particle[0] in ("도", "나", "이나", "든", "든지", "부터", "까지")):
            return "누가 먹는지·누구나 그렇다는 말", None
        if any(f == noun and any(x.form == verb and x.tag.startswith("VV") for x in part[i + 1:i + 5]) for noun, verb in DRAWN):
            seen.append("감각·느낌")
            continue
        if tag == "NP":
            continue
        if tag == "NNB":
            if helps or f in _SITUATION or f in ("것", "거", "분", "모금", "잔", "입", "권", "편", "번", "스푼", "숟갈", "줄", "만큼", "데", "곳", "수"):
                continue
            return "뜻을 정하지 못한 말", None
        k, verb = verb_after(i)
        doing = verb.form if verb is not None and verb.tag != "XSV" else form_at(k - 1) if k else ""
        if particle[0] == "에" and (f in _CARRIED and doing in ("들", "넣", "담", "쥐") or doing in _PREPARING - _KEEPING_ACTS and request and (doing == "곁들이" or everyday(f) or f in _CARRIED)):
            seen.append("먹는 방법 권유")
            continue
        if doing in ("보", "듣", "읽") and tag == "NNG" and particle[1] in ("JKO", "VV", "JKB") and f not in _INSTITUTION:
            seen.append("때와 자리")
            continue
        # 뜻을 모르는 말이 서술어 없이 나란히 놓이면 곁들이는 것인지 들어 있는 것인지 알 수 없다 ("산삼과 배즙"). "맥주와 어울려요"는 곁들이는 것이다
        if tag == "NNG" and verb is None and particle[0] in ("와", "과", "랑", "이랑", "하고") and f not in SENSE and not everyday(f):
            return "뜻을 확인하지 못한 말", None
        if tag == "NNG" and (particle[0] == "처럼" or form_at(i + 1) == "같"):      # "친구 같은": 견주어 느낌을 말한다
            seen.append("빗댄 말")
            continue
        if doing in _EVOKING and particle[1] in ("JKS", "JKO") and tag == "NNG" and f not in _INSTITUTION:
            seen.append("떠오르는 것")
            continue
        # "소풍 가방에": 일상의 자리를 꾸미는 말. 자리 없이 "천식에"만 있으면 무엇에 좋다는 말일 수 있어 넘기지 않는다
        if tag == "NNG" and tag_at(i + 1) == "NNG" and everyday(form_at(i + 1)) and form_at(i + 1) not in (*_BODY, *_OBJECTIVE, *_SITUATION) \
                and form_at(i + 2) in ("에", "에서") and part[i + 1].start > t.start + t.len and f not in _INSTITUTION:
            seen.append("때와 자리")
            continue
        if particle[0] in ("에게", "께", "한테") and doing in _GIVING:
            seen.append("선물·나눔 권유")
            continue
        if particle[0] == "에서" and doing == "오":
            return "어디에서 왔는지 말함", None
        if particle[0] == "에서" and f not in _INSTITUTION and tag == "NNG" and (verb is None or doing in LIVING):
            seen.append("때와 자리")
            continue
        if particle[0] in ("와", "과", "랑", "이랑", "하고") and tag == "NNG" and (verb is None or doing in EATING | {"어울리"}):
            seen.append("곁들이는 것")
            continue
        if tag == "NNG" and f not in _OBJECTIVE and (f in SENSE or f in _LIVING_ROOTS or everyday(f)):
            seen.append("감각·느낌" if f in SENSE else "일상의 말")
            continue
        return "제품의 성질인지 알 수 없는 말", None
    return None, "·".join(dict.fromkeys(seen)) or "확인한 주장뿐"
