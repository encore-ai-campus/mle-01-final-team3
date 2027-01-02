"""추천 문구 최종 검사 (AGENT_SUGGEST_FINAL_CHECK=rules, CP34-6·CP34-6-1). 규칙만 쓰고 모델을 부르지 않는다.

판정 모델 재심의 앞에서, 확인할 근거가 없는 객관적 주장이 든 추천을 거른다. 재심의를 대신하지 않는다.
개인정보·지시문·직전 문구 반복·한자 검사는 suggestion.py에 있어 여기서 다시 하지 않는다.

근거로 쓰는 것과 쓰지 않는 것
- 광고 원문·직전 심의 문구·법무 의견은 근거가 아니다. 판정 모델이 지적하지 않았다는 것도 증빙이 아니다.
- 제품 정보(제품명·주원료·인정번호·추가 제품 정보)는 수치·원산지·무첨가·제조 방식의 근거다. 인증·순위·효능·후기의 근거는 아니다.
  제품 정보끼리 같은 대상의 원산지를 다르게 말하면 어느 쪽도 근거가 아니다. 다만 제품 정보가 혼합이라고 밝혔으면
  (비율·나열·일부·섞어, 접수 주원료에 각각) 원산지를 모두 적거나 확인된 비율을 붙인 문구는 근거가 있다.
  "아닌·대신·또는"처럼 하나를 고르거나 바꾼 말은 혼합이 아니다.
- 원산지는 나라 목록에 기대지 않는다. "…산"(산 성분명·생산 같은 말은 제외), "…에서 재배한", "원산지: …"를 원산지 주장으로
  본다. 확인할 수 없는 원산지도 주장이므로 제품 정보가 같은 대상에 같은 원산지를 말해야 근거가 있다.
- "산" 없이 적은 "베트남 여주", "원산지 베트남", "베트남에서 생산한 여주"와 제조국("베트남에서 제조한 여주즙")은 구조만으로
  알 수 없어 나라 목록으로 읽는다(CP44). 원료 이름이 바로 오면 원산지, 분말·즙처럼 가공한 제품이나 "제조·가공"이면 제조국이다.
  제조국은 제품 정보가 그 나라에서 생산·제조·가공했다고 말해야 근거가 있고, 원료 원산지는 제조국의 근거가 아니다.
- "중국산이 아닌"은 "중국산이 아니다"라는 주장이다. 제품 정보가 그 대상의 다른 원산지를 말하거나 같은 부정을 적었고,
  중국산이라고 말한 곳이 없어야 근거가 있다. 제품 정보의 "중국산 아님"은 중국산의 근거가 아니다.
- 효능은 판정 경로가 확인한 제품 사실(PRODUCT_FACT, CONFIRMED)의 인정 문구만 근거다. 인정 문구에 바로 이어지는 말의
  강도까지 본다. 인정 문구가 "도움을 줄 수 있음"이면 추천도 "수 있"을 붙여야 하고, 목적 표현(…를 위한)은 둔다.

- DISEASE      질병명·의약품명, 치료·완치 같은 의학 표현 (확인된 인정 문구 안의 것은 제외)
- ABSOLUTE     최고·1위·최초·보장 같은 순위·단정 표현, 타사·다른 제품·시중 제품과의 비교 (근거와 상관없이 제외)
- UNVERIFIED   인증·특허·임상·수상·전문가 추천. 건강기능식품의 "건강기능식품" 표기와,
               확인된 인정번호가 있을 때의 "식약처 인정 원료"(대상이 원료일 때만)는 허용
- NEW_FUNCTION 확인된 인정 문구가 아닌 효능 표현
- NEW_PROOF    후기·인기·만족도 (근거로 쓸 정보가 없다)
- NEW_NUMBER   제품 정보에 없는 수치. 숫자와 단위를 한 쌍으로 보고, 질량(kg·g·mg·μg)과 부피(L·mL) 안에서만 환산한다.
               섭취·포장 횟수(포·병·회 등)가 아닌 수치는 적용 대상(원료 등)까지 같아야 한다. 대상을 확인할 수 없으면 제외
               범위(정량·이상·이하·초과·미만, 최대·최소)도 근거와 같아야 한다
- NEW_FACT     제품 정보에 없는 원산지(대상 낱말까지)·무첨가·제조 방식
- NEW_INGREDIENT 제품 정보에 없는 원료명 (CP46). "…을 담은·넣은·더한·함유"의 대상과, 공식 건강기능식품 원료명
                 (ingredient_names로 받은 낱말)을 본다. "정성·향·마음"처럼 원료가 아닌 말은 _NOT_SUBSTANCE에 둔다
                 (목록에 없으면 과차단 쪽이다)

기록에는 규칙 이름만 남기고 문구는 남기지 않는다.
"""
from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable, Sequence
from decimal import Decimal
from typing import NamedTuple

_DISEASE = (r"(?:위염|장염|중이염|신장염|관절염|비염|피부염|아토피|간염|방광염|결막염|천식|당뇨|고혈압|저혈압|치매|"
            r"백내장|녹내장|위궤양|변비|감기|독감|암\s*(?:예방|치료|세포)|항암|식도염|역류성|통풍(?!\s*(?:이|도)?\s*(?:잘|되|좋|원활))|건선|편두통|대상포진|폐렴|"
            r"기관지염|인후염|편도염|축농증|구내염|치주염|요로감염|습진|두드러기|류머티즘|골다공증|빈혈|고지혈증|협심증|뇌졸중|"
            r"치질|우울증|불면증|갑상선|비만|탈모|노안|관절통|요통|생리통|두통|신경통|숙취)")
_DRUG = r"(?:의약품|해열제|소화제|진통제|수면제|감기약|위장약|혈압약|변비약|두통약|치료제|항생제(?!\s*(?:잔류\s*)?검사)|소염제|한약|보약)"
_MEDICAL = r"(?:치료|완치|처방|특효|약효|효험|질병\s*예방|병을?\s*(?:막|예방|고치)|(?:병|증상|염)이?\s*낫)"
DISEASE_RE = re.compile(f"{_DISEASE}|{_DRUG}|{_MEDICAL}")
ABSOLUTE_RE = re.compile(
    r"최고|최상|최강|최초|1\s*위|\d+\s*위(?!\s*(?:건강|점막))|\d+\s*등(?!급)|넘버\s*원|No\.?\s*1|유일(?:한|무이)?|완벽|기적|만병|"
    r"100\s*%\s*(?:효과|만족|보장|흡수)|효과\s*보장|보장(?:합니다|해요|된)|확실(?:한|히)\s*효과|무조건|부작용\s*(?:없|제로|0)|"
    r"즉시\s*효과|단번에|하루\s*만에|"
    r"(?:타사|타\s*(?:브랜드|제품|회사)|다른\s*(?:제품|브랜드|회사|곳)|시중(?:\s*(?:제품|판매품))?|기존\s*제품|일반\s*제품)"
    r"\s*(?:보다|대비|[와과]\s*(?:는\s*)?(?:다른|달리|비교))", re.I)
CREDENTIAL_RE = re.compile(
    r"건강\s*(?:기능|보조)\s*식품|식약처|식품의약품안전처|인증|인정|특허|임상|논문|연구\s*결과|연구(?:진|팀|소|원)|수상|"
    r"(?:의사|약사|한의사|전문의|전문가|교수)\s*(?:추천|인정|검증)|자문|감수(?!성)|유기농|무농약|친환경|HACCP|해썹|GMP|FDA|"
    r"공식\s*(?:인증|인정|지정)|(?<![가-힣])당국|(?:관계|보건|정부)\s*당국|공공\s*기관|인허가|국가\s*(?:가\s*)?(?:보증|공인)", re.I)
# 확인된 인정번호가 있을 때만, 대상이 '원료'인 인정 표기를 허용한다 ("식약처 인정 제품"은 대상이 달라 남는다)
_RECOGNIZED_INGREDIENT = re.compile(
    r"(?:(?:식약처|식품의약품안전처)(?:에서|로부터)?\s*)?(?:개별\s*)?인정(?:받은|형)?\s*(?:기능성\s*)?원료")
_HFF_LABEL = re.compile(r"건강\s*기능\s*식품")
# "맛인지"의 "인지"처럼 다른 낱말에 섞인 것은 잡지 않는다
FUNCTION_RE = re.compile(
    r"면역력?|체지방|정자|운동성|혈행|혈류|혈액\s*순환|혈당|혈압|콜레스테롤|중성지방|기억력|인지\s*(?:력|기능|능력)|집중력|항산화|"
    r"피부\s*(?:보습|탄력|건강)|보습|탄력|미백|주름|관절|연골|뼈|골밀도|눈\s*건강|시력|황반|장\s*건강|배변|소화|체력|운동\s*능력|근력|"
    r"피로|수면|숙면|스트레스|(?<![가-힣])간\s*건강|갱년기|전립선|체중|다이어트|지방\s*(?:합성|분해|감소)|노화|활력|에너지|호흡|무릎|"
    r"위\s*(?:보호|건강|편안)|충치|해독|디톡스|붓기")
PROOF_RE = re.compile(
    r"후기|체험기|피드백|만족도|만족한|만족하|평점|입소문|리뷰|자발적|내돈내산|대가\s*(?:없|를\s*받지)|재구매|인기|호평|"
    r"찾는\s*고객|많은\s*(?:고객|분|사람|아이|엄마)")
FACT_RE = re.compile(
    r"(?:(?:설탕|당류|방부제|색소|첨가물|카페인)\s*)?(?:무\s*(?:첨가|설탕|가당|방부제|색소|카페인)|무첨가)|"
    r"(?:설탕|당류|방부제|색소|첨가물|카페인)\s*(?:없(?:이|는|음|어)|제로)|제로\s*(?:슈거|슈가|칼로리)|천연|수제|"
    r"직접\s*(?:재배|수확)|저온\s*(?:추출|착즙|압착)")
_KNOWN_ORIGINS = "국산|국내산|한국산|미국산|중국산|일본산|호주산|뉴질랜드산|제주산|수입산|외국산"
# "…산"이지만 원산지가 아닌 말: 산(酸) 성분명과 생산·자산 같은 말. 유산·엽산·울산처럼 산 앞이 한 글자면 아래 길이 조건에서
# 빠진다. 여기 없는 말은 원산지로 보고 막는다 (목록이 모자라면 과차단이 되고 통과가 되지는 않는다).
# 나라 이름 끝과 겹치지 않게 긴 말만 둔다 ("인산"은 "스페인산", "탄산"은 "카자흐스탄산"과 겹친다)
_NOT_ORIGIN = ("생산", "아미노산", "지방산", "유기산", "구연산", "사과산", "호박산", "주석산", "놀렌산", "놀레산", "올레산",
               "팔미트산", "스테아르산", "로르산", "솔산", "로겐산", "글루탐산", "아스파르트산", "알긴산", "타닌산", "판토텐산",
               "니코틴산", "알루론산", "스코르브산", "로즈마린산", "엘라그산", "펜타엔산", "헥사엔산", "아라키돈산", "키토산",
               "담즙산", "리포산", "황산", "염산", "쿠론산", "프로피온산", "소르빈산", "안식향산", "푸마르산", "재계산", "부동산",
               "농수산", "농축산")
_ORIGIN_END = r"(?![가-힣A-Za-z])|(?=의|은|는|이|가|을|를|만|도|과|와|으로|로|입니|이에|이며|이고|이라)"
_UNKNOWN_ORIGIN = (r"(?:[가-힣]{2,}|[A-Za-z]{2,})산" + "".join(f"(?<!{word})" for word in _NOT_ORIGIN)
                   + rf"(?:{_ORIGIN_END})")
_ORIGIN_WORDS = rf"(?:{_KNOWN_ORIGINS}|{_UNKNOWN_ORIGIN})"
ORIGIN_RE = re.compile(rf"(?<![가-힣])({_ORIGIN_WORDS})\s*(?:의\s*)?([가-힣A-Za-z]*)")
_NEGATION = re.compile(r"아니|아닙|아님|없(?:어|다|습|지만|는데|음)|않|못\s*(?:했|받)|\b(?:not|no|never)\b", re.I)
# "중국산 아님", "중국산이 아닌", "중국산 여주를 사용하지 않습니다"
_NEGATED_ORIGIN = re.compile(
    rf"(?<![가-힣])({_ORIGIN_WORDS})(?P<object>\s*(?:의\s*)?(?!아니|아닌|아님)[가-힣A-Za-z]{{1,10}}?)??\s*(?:이|은|는|가|을|를)?"
    r"\s*(?:아니라|아닌|아님|아닙니다|아니며|아니고|아니에요|(?:전혀\s*)?(?:쓰|사용하|넣|담)지\s*않[가-힣]*)")
# "…에서 재배한"처럼 "산" 없이 적은 원산지
_GROWN = re.compile(
    r"(?<![가-힣A-Za-z])(?P<place>[가-힣A-Za-z]{2,}?)(?:\s*지역)?\s*(?:(?:계약|직영)?\s*(?:농장|농가|농원|밭)\s*)?에서\s*(?:직접\s*)?"
    r"(?:(?:재배|수확|채취|수입)(?:한|된|해\s*온|(?=\s*(?:[,.)/\n]|$)))|기른|키운|자란|난|들여온|온)(?![가-힣])\s*")
_NOT_PLACE = {"농장", "농가", "농원", "텃밭", "온실", "자연", "노지", "하우스", "산지", "과수원", "들판", "환경", "현지",
              "방식", "그늘", "바다", "직영", "자체", "계약", "전용"}
_PLACE_ORIGIN = {"국내": "국산", "대한민국": "국산", "한국": "국산", "우리나라": "국산", "제주도": "제주산", "제주": "제주산"}
# "산" 없이 적은 원산지·제조국에만 쓰는 나라 목록. 목록 밖 나라의 이런 표현은 통과할 수 있다
_COUNTRY = (r"(?:국내|대한민국|한국|우리나라|베트남|중국|일본|미국|태국|인도네시아|인도|필리핀|말레이시아|호주|뉴질랜드|페루|칠레|브라질|"
            r"아르헨티나|멕시코|캐나다|러시아|몽골|네팔|미얀마|캄보디아|라오스|스리랑카|파키스탄|대만|터키|튀르키예|이란|이집트|"
            r"에티오피아|케냐|스페인|이탈리아|프랑스|독일|영국|네덜란드|덴마크|노르웨이|스위스|폴란드|우크라이나|그리스|콜롬비아|"
            r"에콰도르|과테말라|카자흐스탄|우즈베키스탄|모로코|불가리아|루마니아|헝가리|오스트리아|벨기에|포르투갈|스웨덴|핀란드|"
            r"남아공|나이지리아|방글라데시|북한)")
_NOT_INGREDIENT = {"제조", "생산", "가공", "공장", "업체", "기업", "회사", "농장", "수입", "판매", "배송", "최초", "최대", "원산지",
                   "제품", "식품", "전통", "방식", "스타일", "기준", "국내", "한국", "우리나라"}
_PARTICLE = r"(?=(?:을|를|은|는|이|가|의|만|도|과|와|로|으로)?(?![가-힣A-Za-z]))"
_PRODUCT_FORM = r"(?:분말|가루|즙|환|정(?![가-힣])|차(?![가-힣])|음료|추출|농축|스틱|캡슐|젤리|제품|식품|청(?![가-힣])|잼|칩|바(?![가-힣]))"
_STATED_COUNTRY = re.compile(rf"원산지(?:\s*표(?:시|기))?(?:\s*(?:은|는|:)|\s)\s*(?=({_COUNTRY})(?!\s*산|[가-힣](?<![입이])))")
# 항목 이름 앞의 "원료"는 대상이 아니다 ("원료 원산지: 국산")
_INGREDIENT_LABEL = re.compile(r"원(?:재)?료\s*(?:의\s*)?(?=원산지)")
_MADE_IN = re.compile(
    rf"(?<![가-힣A-Za-z])(?P<place>{_COUNTRY})(?:\s*(?:현지|지역))?(?:\s*(?:의\s*)?(?:공장|시설|업체))?\s*(?:에서\s*)?(?:직접\s*)?"
    r"(?P<verb>생산|제조|가공|만(?:든|들)|빚|담[근갔]|달[인였])(?:한|된|해|하여|했[가-힣]*|은|었[가-힣]*|습니다)?(?!\S{0,3}\s*(?:않|아니|아닌))\s*")
_MADE_LABEL = re.compile(rf"제조\s*(?:(?:국|원|지)\s*(?:은|는|:)?|(?:은|는|:))\s*(?P<place>{_COUNTRY})")
_STATED_ORIGIN = re.compile(r"원산지(?:\s*표(?:시|기))?\s*(?:는|:)\s*([가-힣A-Za-z]{2,}?)(?=\s*(?:입니다|이에요|이며|이고|[,.)\n]|$))")
_SHARE_TEXT = r"\s*\d+(?:\.\d+)?\s*%"
# "여주는 국산", "여주 원산지: 국산" — 원산지가 서술어 자리에 있을 때만
_LABELED_ORIGIN = re.compile(
    rf"(?<![가-힣A-Za-z])(?!원산지)([가-힣A-Za-z]{{1,12}}?)(?:\s*의)?(?:\s*원산지)?\s*(?:은|는|:)\s*({_ORIGIN_WORDS})"
    rf"(?P<share>{_SHARE_TEXT})?(?=\s*(?:입니다|이에요|이며|이고|[,.)/\n]|$))")
_PARENTHESIZED = re.compile(r"(?<![가-힣A-Za-z])([가-힣A-Za-z]{1,12})\s*\(([^()]*)\)")  # "여주(국산 70%, 중국산 30%)"
_PREFIXED_ORIGIN = re.compile(r"(?<![가-힣])(?:(유기농|친환경|무농약|프리미엄)(?=[가-힣]{2,}산)|(순|햇)(?=국산|국내산))")

# 수치와 단위. 질량은 mg, 부피는 mL로 바꿔 비교하고 그 밖의 단위는 같은 단위끼리만 같다
_UNIT_NAMES = {"킬로그램": "kg", "그램": "g", "밀리그램": "mg", "마이크로그램": "μg", "mcg": "μg", "ug": "μg",
               "밀리리터": "ml", "리터": "l", "퍼센트": "%", "프로": "%", "번": "회", "주일": "주", "봉지": "봉", "상자": "박스"}
_MASS = {"kg": Decimal(1_000_000), "g": Decimal(1000), "mg": Decimal(1), "μg": Decimal("0.001")}
_VOLUME = {"l": Decimal(1000), "ml": Decimal(1)}
_SCALE = {"억": Decimal(100_000_000), "만": Decimal(10_000), "천": Decimal(1000)}
# 한글로 적은 수 (CP46). 뒤에 단위 낱말이 올 때만 숫자로 바꿔 같은 수치 대조를 받게 한다
_ONES = {"한": 1, "두": 2, "세": 3, "석": 3, "네": 4, "넉": 4, "다섯": 5, "여섯": 6, "일곱": 7, "여덟": 8, "아홉": 9}
_TENS = {"열": 10, "스무": 20, "스물": 20, "서른": 30, "마흔": 40, "쉰": 50, "예순": 60, "일흔": 70, "여든": 80, "아흔": 90}
_HANGUL_UNIT = r"(?:포|병|정|알|환(?![가-힣])|캡슐|스틱|팩|잔|봉|캔(?!디)|티백|파우치|개월|개|배|번|회|가지|종|단계|시간|분|일|주|년|살|명)"
_UNIT_END = (r"(?=$|[^가-힣]|씩|을|를|이|가|은|는|의|에|로|으로|만|도|과|와|간|동안|째|이상|이하|정도|마다|당|쯤|입|이나|나|"
             r"부터|까지|분(?![가-힣])|치)")
_HANGUL_NUMBER = re.compile(
    rf"(?<![가-힣])(?P<tens>{'|'.join(_TENS)})?(?P<ones>{'|'.join(sorted(_ONES, key=len, reverse=True))})?"
    rf"(?P<gap>\s+|(?=배(?:\s|로|나|의|$|[.,!?])))(?P<unit>{_HANGUL_UNIT}){_UNIT_END}")
_INTAKE_BEFORE = re.compile(r"(?:하루|매일|1\s*일|일일)\s*(?:에\s*)?$")


# 한자어 수사("하루 삼십 정", "삼십정")와 말로 쓴 기간("한 달분", "보름 동안")도 같은 수치로 읽는다 (CP49).
# 한 글자 수("삼 회")는 "하루" 뒤에서만 바꾼다. "이 병"·"이 포"는 가리키는 말이라 "이"는 "회"에서만 수다
_SINO = {char: value for value, char in enumerate("일이삼사오육칠팔구", 1)}
_SINO_NUMBER = re.compile(
    r"(?<![가-힣])(?P<num>(?:[이삼사오육칠팔구]?백)?(?:[이삼사오육칠팔구]?십)?[일이삼사오육칠팔구]?)\s*"
    r"(?P<unit>정|포|회|캡슐|환|알|병|스틱|봉|캔|개(?!월))(?=$|[^가-힣]|씩|을|를|은|는|의|에|으로|로|과|와|당|마다|드|먹|섭|복)")
_PERIOD = re.compile(r"(?<![가-힣])(?:(?P<month>한|두|세|석|네|넉|여섯|\d+)\s*달|(?P<half>보름)|(?P<week>일주일))"
                     r"(?=\s*(?:분|치|동안|이면|만에|간))")
_MONTHS = {"한": 1, "두": 2, "세": 3, "석": 3, "네": 4, "넉": 4, "여섯": 6}


# 기간이 일상어를 꾸미는 관형절 안에 있으면("일주일 동안 애쓴 나", "보름 만에 만난 친구") 사정 설명이지 제품 수치가 아니다.
# 절에 대상·주어("살이 안 찐 나")나 부정이 있으면 몸의 변화를 말하는 것이라 빼지 않는다.
# 먹기·효과·만들기를 말하는 서술어, 상태 변화, 제품 쪽 명사를 꾸미는 절도 그대로 수치로 본다 (CP49.1)
_PERIOD_CLAIMS = frozenset(("들 드시 드세 먹 마시 섭취 복용 챙기 즐기 지속 유지 달라지 바뀌 변하 빠지 줄 개선 좋아지 느끼 보 되찾 회복 "
                            "사라지 자 잠들 일어나 낫 멎 사용 쓰 바르 달이 우리 우려내 고 숙성 발효 끓이 담그 만들").split())
_PRODUCT_SIDE = frozenset(("제품 식품 원료 재료 음료 물 우유 얼음 간식 디저트 요리 식사 후식 맛 향 향기 풍미 식감 깊이 매력 정성 손길 "
                           "구성 세트 내용 정보 함량 용량 중량 섭취 제조 완성 습관 루틴 밸런스 챙김 모습 그대로 자체 본연").split())


def _grounding():
    try:
        from . import grounding
    except ImportError:  # guardrail을 최상위 패키지로 불러온 경우
        from guardrail import grounding  # type: ignore[import-not-found]
    return grounding


def _narrates(text: str, end: int) -> bool:
    """end(기간 낱말 끝) 뒤의 "동안·만에·간"이 일상어를 꾸미는 관형절을 여는가."""
    if not text[end:].lstrip().startswith(("동안", "만에", "간")):
        return False
    grounding = _grounding()
    tokens = [t for t in grounding._analyzer().tokenize(text) if t.start >= end]
    verb = ""
    for index, token in enumerate(tokens):
        tag, form = token.tag, token.form
        if tag.startswith(("SF", "SP", "EF", "VA", "XSA")) or (tag == "MAG" and form in ("안", "못")):
            return False
        # 서술어 앞의 명사는 그 절의 대상·주어다. 동안·만·간과 "고생하"의 "고생"은 아니다
        if (not verb and tag.startswith("N") and form not in ("동안", "만", "간")
                and not (index + 1 < len(tokens) and tokens[index + 1].tag.startswith("XSV"))):
            return False
        if tag.startswith(("VV", "XSV", "VX")):
            lemma = tokens[index - 1].form if tag.startswith("XSV") and index else form
            if lemma in _PERIOD_CLAIMS or (tag.startswith("VX") and form in ("지", "않", "못하", "말")):
                return False
            verb = verb or lemma
        if tag == "ETM" and verb:
            head = []
            for word in tokens[index + 1:]:
                if not word.tag.startswith(("N", "MM")):
                    break
                head.append(word.form)
            return bool(head) and all(w in grounding.GENERIC and w not in _PRODUCT_SIDE | grounding._FORMS for w in head)
    return False


def _period(match: re.Match) -> str:
    if _narrates(match.string, match.end()):
        return match.group()
    if match["month"]:
        return f"{_MONTHS.get(match['month'], match['month'])}개월"
    return "15일" if match["half"] else "1주일"


def _sino(match: re.Match) -> str:
    number, unit = match["num"], match["unit"]
    if not number:
        return match.group()
    # 한 글자 수를 붙여 쓴 것은 수와 단위가 따로 읽힐 때만 수치다. "일정·사정·사회·육포"는 한 낱말이다 (CP49.1)
    if len(number) == 1 and match.end("num") == match.start("unit") and not any(
            t.start == match.start("unit") for t in _grounding()._analyzer().tokenize(match.string)):
        return match.group()
    if len(number) == 1 and number not in "십백":
        if not _at_end(_INTAKE_BEFORE, match.string, match.start()) or (number == "이" and unit != "회"):
            return match.group()
    value, digit = 0, 0
    for char in number:
        if char in "십백":
            value, digit = value + (digit or 1) * (10 if char == "십" else 100), 0
        else:
            digit = _SINO[char]
    return f"{value + digit} {unit}"


# "1일 2회", "일일 섭취량: 2정", "일 3회" → "하루 …". 표기가 달라도 같은 섭취 정보다 (CP49)
# "500ml병x3", "티백×20": 포장 낱말 뒤의 곱셈 표기는 그 포장의 개수다
_PACK_NAME = re.compile(r"(병|팩|포|캔|봉|개|정|스틱|파우치|티백)\s*[x×X*]\s*(\d+)(?![\d.,]|\s*[가-힣A-Za-z%])")
_DAY_MARKER = re.compile(
    r"(?<![\d.,~\-])(?:(?<!\d)1\s*일|일일|(?<![가-힣])일(?=\s*\d))\s*(?:(?:섭취|복용|권장)(?:량|횟수)?\s*[:은는]?\s*)?"
    r"(?=(?:\d+\s*[~\-]\s*)?(?:\d+|한|두|세|네)\s*(?:회|번|포|정|캡슐|스틱|팩|잔|알|환|개(?!월)|병|봉|캔|티백|파우치))")


def _same_run(a: str, b: str) -> bool:
    return (a.isdigit() and b.isdigit()) or (a.isspace() and b.isspace()) or (a.isalpha() and b.isalpha())


def _at_end(pattern, text: str, end: int | None = None, width: int = 240):
    """'…$' 정규식을 끝부분에서만 찾는다. 잘린 자리가 숫자·공백·글자 덩어리 안이면 덩어리 앞까지 되돌린다
    (뒤돌아보기는 그대로 앞 글자를 본다)."""
    end = len(text) if end is None else end
    start = max(end - width, 0)
    while start and _same_run(text[start - 1], text[start]):
        start -= 1
    return pattern.search(text, start, end)


def digitize(text: str) -> str:
    """"두 포" → "2 포", "마흔 포" → "40 포". "한"은 관형어("한 병에 담은 정성", "한 포씩 간편하게")로 흔해
    "하루 한 알"처럼 섭취량을 말할 때만 바꾼다."""
    def replace(match: re.Match) -> str:
        tens, ones = match["tens"], match["ones"]
        if not (tens or ones):
            return match.group()
        value = _TENS.get(tens, 0) + _ONES.get(ones, 0)
        if value == 1 and not _at_end(_INTAKE_BEFORE, match.string, match.start()):
            return match.group()
        return f"{value} {match['unit']}"

    text = _DAY_MARKER.sub("하루 ", _PACK_NAME.sub(r"\1, \2\1", text))
    return _SINO_NUMBER.sub(_sino, _HANGUL_NUMBER.sub(replace, _PERIOD.sub(_period, text)))


QUANTITY_RE = re.compile(
    r"(\d+(?:,\d{3})*(?:\.\d+)?)\s*(억|만|천(?![가-힣]))?\s*"
    r"(?:((?:kg|mg|μg|mcg|ug|g|ml|l|kcal|cfu|iu)(?![a-z])|%|킬로그램|밀리그램|마이크로그램|그램|밀리리터|리터|퍼센트|"
    r"프로(?![가-힣])|개월|주일|시간|분|초|일|주|년|회|번|개|포|병|정|캡슐|스틱|팩|잔|봉지|봉|캔(?!디)|티백|파우치|배|살|세|가지|종|단계|명|원|알(?![가-힣])|환(?=$|[^가-힣]|씩|을|를|이|가|은|는|의|에|으로|로|과|와|당|마다)))?", re.I)
# 이름에 붙은 숫자(오메가-3, 비타민 B12, CoQ10)는 수치가 아니다. "D 10μg"처럼 띄어 쓴 것은 수치로 본다
_NAME_NUMBER = re.compile(
    r"오메가\s*-?\s*\d+|(?<![A-Za-z0-9])[A-Za-z]{1,4}-?\d+(?![A-Za-z0-9]|[.,]\d|\s*(?:%|mg|μg|g|kg|ml|L|kcal|IU))")

# 수치의 적용 대상: 같은 절에서 수치 바로 앞의 낱말("비타민 D 10mg"), 없으면 뒤의 낱말("10mg의 비타민 D")
_COUNT_UNITS = {"회", "개", "포", "병", "정", "캡슐", "스틱", "팩", "잔", "알", "환", "봉", "캔", "티백", "파우치"}  # 섭취·포장 횟수는 단위가 곧 대상이다
_SEGMENT = re.compile(r"[!?\n;]|(?<!\d)[.,]|[.,](?!\d)")
_ATTACHED = re.compile(r"(?:에는|에서|으로|씩|당|에|을|를|의|이|가|은|는|과|와|로)?")  # 앞 수치에 붙은 조사
_PER = re.compile(r"(?:[포병정팩잔개회루]|캡슐|스틱)(?:에|에는|당|마다)$")  # "한 포에", "1병당"까지는 대상이 아니다
_FILLERS = {"하루", "매일", "일일", "총", "약", "각", "딱", "단", "무려", "한", "함량", "함유량", "함유", "당", "씩", "기준",
            "섭취량", "섭취", "및", "정량", "최대", "최소", "적어도",
            # 제품 전체 용량의 항목 이름. 원료 함량("도라지 35%")은 원료 이름이 남아 따로 대조된다
            "내용량", "용량", "총량", "총용량", "총내용량", "중량", "순중량",
            # 그릇과 앞 수치를 잇는 말은 수치의 대상이 아니다 ("500g 한 병", "90%를 담은 500g") (CP46)
            "병", "용기", "담은", "담긴", "넣은", "채운"}
_NEUTRAL = _FILLERS | {"용량", "분량", "구성"}
# 수치의 범위. 없으면 정량이다
_BOUND_AFTER = re.compile(r"\s*\(?\s*(?:[을를]\s*)?(?:그\s*)?(이상|이하|초과|미만|넘|부터|까지)")
_BOUND_BEFORE = re.compile(r"(최대|최소|적어도)\s*(?:약\s*)?$")
_BOUNDS = {"이상": ">=", "부터": ">=", "최소": ">=", "적어도": ">=", "이하": "<=", "까지": "<=", "최대": "<=",
           "초과": ">", "넘": ">", "미만": "<"}
_CONJUNCTION = re.compile(r"(?:와|과|랑|하고|및)$")
_LINK = re.compile(r"\s*(?:씩\s*)?(?:(?P<of>의)|(?P<verb>(?:만|씩|[을를이가은는])?\s*(?:담(?:은|긴|아\S*|았\S*|겼\S*)|"
                   r"함유(?:한|된|했\S*|하여)?|넣(?:은|었\S*)|더한|채운))|(?P<object>[을를]|으로|만)|입니다|이에요|예요)?\s*")

# 확인된 인정 문구("… 에 도움을 줄 수 있음")에서 효능 부분을 떼어 낸다
_CLAIM_PIECES = re.compile(r"[.,;◆\n\"'“”‘’()\[\]]|\d\)|[①-⑳]|(?<=음)\s+|(?<=니다)\s+")
_CLAIM_TAIL = re.compile(r"(?:\s*(?:에는|에|을|를))?\s*(?:하는\s*데|데)?\s*$")
_LOOSE = r"[을를의에]?\s*"  # 문구를 옮길 때 달라지는 조사
# 인정 표현 바로 뒤에 와야 하는 말. 떨어진 곳의 "도움"은 근거가 아니다
_TO_HELP = r"\s*(?:(?:(?:하|시키)?는\s*)?데)?\s*(?:(?:에(?:는)?|을|를)\s*)?도움"  # "…에 도움", "…하는데 도움"
_CAN_HELP = _TO_HELP + r"(?:을|이|도)?\s*(?:줄|될|드릴)\s*수(?:도|가)?\s*있"
_HELPS = _TO_HELP  # 인정 문구 자체가 "수 있" 없이 말할 때만
_PURPOSE = r"\s*(?:을|를)?\s*(?:위한|위해|생각(?:한다면|하는|해)|챙기(?:는|세요|고\s*싶|려)|챙겨\s*보)"
_JOINER = r"\s*(?:및|와|과|,|·|ㆍ|그리고|하고)\s*"  # 확인된 기능성 여럿이 완화 말 하나를 함께 쓸 때
_ASSERTIVE = re.compile(r"확실|반드시|분명|틀림\s*없|효과|입증|검증|증명|눈에\s*띄|해결|빠[지져집]")


def _squash(text: str) -> str:
    return re.sub(r"\s+", "", text)


def _normalize(text: str) -> str:
    return unicodedata.normalize("NFKC", text).replace("µ", "μ")


def _sentences(text: str) -> list[str]:
    return re.split(r"(?<=[!?。\n])|(?<=(?<!\d)\.)|(?<=\.(?!\d))", text)


def _words_of(text: str) -> list[str]:
    text = re.sub(r"\([^()\d]*\)|[\[\]()\"'“”‘’:=~-]", " ", text)
    return re.sub(r"[·&+/]", " 및 ", text).split()


def _bare(word: str) -> str:
    return re.sub(r"(?<=.)[은는이가을를의]$", "", word)


def _head(gap: str) -> list[str]:
    words = _words_of(gap)
    for index in range(len(words) - 1, -1, -1):
        if _PER.search(words[index]):
            words = words[index + 1:]
            break
    while words and (words[-1] in _FILLERS or _bare(words[-1]) in _FILLERS):
        words.pop()
    while words and words[0] in _FILLERS:
        words.pop(0)
    if words:
        words[-1] = _bare(words[-1])
    return words


def _object_phrase(words: Sequence[str]) -> str:
    """수치 뒤에 오는 대상. 조사가 붙은 낱말에서 끝난다."""
    phrase = ""
    for word in words:
        word = re.sub(r"(?:입니다|이에요|예요)$", "", word)
        if not word or word in _NEUTRAL or _bare(word) in _NEUTRAL or re.search(r"\d", word) or word in ("x", "×", "*"):
            continue
        phrase += _bare(word)
        if _bare(word) != word:
            break
    return phrase


# 질량·부피 뒤의 "병·용기"는 제품 전체를 담는 그릇이라 수치의 대상이 아니다 ("250g 병"). 낱개 포장(파우치·스틱)은 그대로 둔다
_CONTAINER = re.compile(r"(?i)(?<=\d)\s*(mg|kg|g|ml|l|그램|리터|밀리리터)\s*(?:유리\s*)?(?:병|용기)(?:에(?:는)?)?(?![가-힣])")


# 수치의 뜻 (CP48). 숫자·단위가 같아도 낱개 기준·총량·섭취량이 다르면 다른 사실이다
_PACKAGE = r"(?P<package>포|병|팩|정|알|환|개(?!월)|캡슐|스틱|잔|봉지|봉|캔(?!디)|티백|파우치|상자|박스|세트)"
_PACKAGE_END = r"(?=$|[^가-힣]|씩|을|를|이|가|은|는|의|에|으로|로|과|와|마다|당|들이|입니다)"
# "1포 80ml", "한 병 500g" / "1포당 유산균 100억", "한 포에 80ml"
_BASIS_BEFORE = re.compile(rf"(?:(?:(?<![\d.,])\d+|(?<![가-힣])한)\s*{_PACKAGE}\s*[(:]?\s*)$")
_BASIS_EACH = re.compile(rf"(?<![가-힣])(?:(?P<count>\d+|한)\s*)?{_PACKAGE}(?:당|마다|에는|에)\s*(?:[가-힣A-Za-z]+\s+){{0,2}}[(:]?\s*$")
_PER_LEAD = re.compile(rf"(?<![가-힣])(?:(?:\d+|한)\s*)?{_PACKAGE}(?:당|마다|에는|에)\s*$")  # "한 캔에 240ml"
# "80ml 한 포", "80ml×30포", "750ml 한 병씩"
_BASIS_AFTER = re.compile(rf"\s*(?:[x×*/]\s*)?(?:(?:씩|짜리|들이|용량)\s*)*(?:(?:\d+|한)\s*)?{_PACKAGE}{_PACKAGE_END}")
_TOTAL_BEFORE = re.compile(r"(?<![가-힣])(?:총|전체|합계|모두)\s*(?:(?:내)?용량|중량|분량)?\s*(?:은|는|:)?\s*(?:약\s*)?$")
# 수치의 역할 (CP49). 문구와 제품 정보를 같은 방식으로 읽는다. 앞뒤 낱말은 수치에 붙은 것만 본다
_DAY = r"(?:하루|매일|날마다|(?<!\d)1\s*일|일일)"
_MEAL = r"(?:아침저녁|아침|점심|저녁|식전|식후|자기\s*전)"
_DAY_ANY = re.compile(_DAY)  # 횟수("2회")는 같은 절 앞쪽에 하루가 있으면 하루 횟수다
_DAY_DIRECT = re.compile(rf"{_DAY}\s*(?:에\s*)?(?:{_MEAL}(?:에|으로|마다)?\s*)?$")  # "하루 2정", "매일 아침 24캔"
_PER_DOSE = re.compile(r"(?:\d+\s*[회번](?:에)?|회당|한\s*번에)\s*(?:(?:섭취|복용)(?:량)?\s*[:은는]?\s*)?$")  # "1회 2정"
_INTAKE_LEAD = re.compile(rf"(?:{_MEAL}(?:에|마다|으로)?|(?:섭취|복용)(?:량|방법|법)?\s*[:은는]?)\s*$")
_INTAKE_TAIL = re.compile(r"\s*(?:씩|을|를)?\s*(?:씩\s*)?(?:하루|매일|날마다|한\s*번에|드세|드시|드셔|드실|섭취|복용|먹)")
# "500g을 도라지로 채운": 수치가 그 원료의 양이라는 말이다. 낱말 묶음은 원료 이름
_FILLED = re.compile(r"\s*(?:을|를)\s*(?:[가-힣]+\s+){0,2}?([가-힣A-Za-z]+?)(?:으로|로)\s*(?:(?:가득|모두|전부)\s*)?(?:채|만[든들]|담|빚)")
_PACKAGED = re.compile(r"\s*(?:씩\s*|짜리\s*)?(?:들이|구성|세트|개입|입(?![가-힣])|(?:한\s*)?(?:상자|박스))")
_INTAKE_ROLES = frozenset(("daily_total", "per_dose", "intake"))
# 제품(낱개)을 꾸미는 절: "여주를 담은", "배를 달여 만든", "여주가 들어간". 뒤의 수치는 그 원료의 양이 아니라 제품 크기다
_DESCRIBES = re.compile(r"(?:을|를|이|가|로)\s+(?:[가-힣]*(?:아|어|여|해|워|려|내)\s+)?"
                        r"(?:담은|담긴|만든|넣은|들어간|들어\s간|함유한|사용한|달인|우린|우려낸|채운|빚은)\s*$")
_SIZE_UNIT = re.compile(r"(?i)kg|g|ml|l|킬로그램|그램|밀리리터|리터")  # mg·μg은 성분량으로 읽혀 제외


# 근거 검사(ungrounded_terms)에서 낱말로 잡혀도 주장이 아닌 포장 낱말
_PACKAGE_WORDS = frozenset("포 병 팩 봉 봉지 캔 티백 파우치 상자 박스 세트 포당 병당 팩당 봉당 캔당 티백당 파우치당".split())
# CP48에서 새로 센 구성 단위. 확인되지 않은 낱말이 있는 문구에서는 예전처럼 대상까지 대조한다
_ADDED_COUNT_UNITS = frozenset("봉 캔 티백 파우치 환".split())


def _plain_words(text: str, facts: Sequence[str]) -> bool:
    """문구의 명사가 모두 제품 정보·일상어·포장 낱말인가. 아니면 수치 대조를 넓히지 않는다 (CP48).
    "80ml 한 포에 산삼"처럼 수치 뒤에 붙인 미확인 원료를 막는다."""
    try:
        from .grounding import ungrounded_terms
    except ImportError:  # guardrail을 최상위 패키지로 불러온 경우
        from guardrail.grounding import ungrounded_terms  # type: ignore[import-not-found]
    return all(term in _PACKAGE_WORDS for term in ungrounded_terms(text, facts))


class Sense(NamedTuple):
    basis: str = ""          # 낱개 기준 (포·병·상자…). 없으면 빈 문자열
    total: bool = False      # "총 …"
    role: str = "bare"       # daily_total(하루 총량·하루 횟수) per_dose(1회량) intake package(구성) bare
    size_unit: bool = False  # 제품 크기로 말할 수 있는 단위
    product_lead: bool = False  # 수치 앞이 제품을 꾸미는 말뿐 (빈 앞말·낱개 기준·꾸미는 절)
    packaging: str | None = None  # 수치 뒤가 포장 단위·제품·제품명·끝이면 그 낱말("" = 끝·제품), 아니면 None
    filled: str = ""         # 수치를 무엇으로 채웠다고 말하면 그 원료


def _role(unit: str, before: str, after: str, total: bool) -> str:
    """before: 앞 수량(횟수 제외) 뒤부터 이 수치까지, after: 이 수치 뒤부터 다음 수치까지."""
    if unit == "회":
        return "daily_total" if _DAY_ANY.search(before) else "bare"
    if _at_end(_DAY_DIRECT, before):
        return "daily_total"
    if _at_end(_PER_DOSE, before):
        return "per_dose"
    if total or _PACKAGED.match(after):
        return "package"
    if _at_end(_INTAKE_LEAD, before) or _INTAKE_TAIL.match(after):
        return "intake"
    return "bare"


def _sense(segment: str, match: re.Match, start: int, end: int, title: str, since: int = 0) -> Sense:
    """start~end는 앞 수치의 끝과 뒤 수치의 시작. since는 앞 수량(횟수 제외)의 끝. title은 공백을 뺀 제품명."""
    prefix, lead, rest = segment[:match.start()], segment[start:match.start()], segment[match.end():end]
    after = _BASIS_AFTER.match(segment, match.end())  # "80ml×30포"처럼 뒤 수량까지 본다
    before = _at_end(_BASIS_BEFORE, prefix) or _at_end(_BASIS_EACH, prefix)
    first, then = (_UNIT_NAMES.get(m["package"], m["package"]) if m else "" for m in (before, after))
    basis = then if then and first in ("", "박스", "세트") else first  # "1박스(80ml×30포)"의 80ml은 포 기준이다
    if _DESCRIBES.search(lead):
        lead = ""
    else:
        lead = _BASIS_BEFORE.sub("", _PER_LEAD.sub("", lead))
    words = "".join(_head(lead))
    tail = re.sub(r"^\s*의\s*", "", rest)
    if after:
        packaging = _UNIT_NAMES.get(after["package"], after["package"])
    elif re.match(r"\s*(?:$|[^\s가-힣A-Za-z0-9])|\s*제품(?=$|[^가-힣]|을|를|이|가|은|는|의|으로|로|입니다)", tail):
        packaging = ""
    else:
        packaging = "" if title and _squash(tail).startswith(title) else None
    each = _at_end(_BASIS_EACH, prefix)
    grouped = bool(each and (each["count"] or "").isdigit() and int(each["count"]) > 1)  # "30포에 80ml"은 30포의 양이다
    total = grouped or bool(_at_end(_TOTAL_BEFORE, prefix))
    unit = (match[3] or "").casefold()
    unit = _UNIT_NAMES.get(unit, unit)
    return Sense(basis=basis, total=total, role=_role(unit, segment[since:match.start()], segment[match.end():end], total),
                 size_unit=bool(_SIZE_UNIT.fullmatch(match[3] or "")), product_lead=words in ("", title),
                 packaging=packaging, filled=filled[1] if (filled := _FILLED.match(rest)) else "")


def extract_amounts(text: str, title: str = "") -> list[tuple]:
    """수치마다 ((값, 단위, 범위), 앞 대상 낱말, 뒤 낱말, 뒤 낱말이 "담은"·"의"로 이어지는 방식, 뜻 Sense).
    단위가 없으면 빈 문자열."""
    amounts = []
    for raw in _SEGMENT.split(digitize(_normalize(text))):
        # 그릇 낱말("병")은 같은 길이의 공백으로 덮는다. 길이를 지켜 raw와 자리가 같고, 덮은 뒤 뒤 글자("x3")가
        # 단위에 붙어 수치의 수가 달라지지 않는다. 수치는 한 번만 찾는다 (CP49: "500ml병x3"에서 IndexError)
        segment = _CONTAINER.sub(lambda m: m[0][:m.end(1) - m.start()] + " " * (m.end() - m.end(1)), raw)
        names = [m.span() for m in _NAME_NUMBER.finditer(segment)]
        found = [m for m in QUANTITY_RE.finditer(segment) if not any(a <= m.start() < b for a, b in names)]
        # 뜻은 그릇 낱말이 남아 있는 raw에서 읽는다
        senses, since = [], 0
        for i, m in enumerate(found):
            senses.append(_sense(raw, m, found[i - 1].end() if i else 0,
                                 found[i + 1].start() if i + 1 < len(found) else len(raw), title, since))
            unit = (m[3] or "").casefold()
            if unit in _COUNT_UNITS and _UNIT_NAMES.get(unit, unit) != "회":
                since = m.end()
        end, counted = 0, []
        for index, match in enumerate(found):
            number, scale, unit = match.groups()
            value = Decimal(number.replace(",", "")) * _SCALE.get(scale, 1)
            unit = (unit or "").lower()
            unit = _UNIT_NAMES.get(unit, unit)
            for kind, table in (("mass", _MASS), ("volume", _VOLUME)):
                if unit in table:
                    value, unit = value * table[unit], kind
                    break
            gap = segment[end:match.start()]
            if index:
                gap = gap[_ATTACHED.match(gap).end():]
            head = _head(gap) or counted  # "비타민 D 1포당 10mg"
            after = segment[match.end():found[index + 1].start() if index + 1 < len(found) else len(segment)]
            bound = _BOUND_AFTER.match(after)
            if bound and unit in _COUNT_UNITS and bound[1] in ("부터", "까지"):
                bound = None  # "1포부터 시작"은 범위 주장이 아니다
            if bound:
                after = after[bound.end():]
            else:
                bound = _BOUND_BEFORE.search(segment[end:match.start()])
            link = _LINK.match(after)
            how = "of" if link["of"] else "verb" if link["verb"] else "object" if link["object"] else ""
            amounts.append(((value, unit, _BOUNDS[bound[1]] if bound else ""), head, [] if how == "object" else _words_of(after[link.end():]), how,
                            senses[index]))
            counted = head if unit in _COUNT_UNITS else []
            end = match.end()
    return amounts


def _same_count(quantity: tuple, role: str, same: Sequence[tuple], evidence: Sequence[tuple]) -> bool:
    """수량·횟수는 값과 함께 역할이 맞아야 한다. 구성 수량은 섭취량의 근거가 아니다 (CP49)."""
    value, unit = quantity[0], quantity[1]
    if not same:
        return False
    if role == "bare":
        return True
    roles = {e[4].role for e in same}
    if unit == "회":
        return "daily_total" in roles
    if role == "package":
        return bool(roles & {"package", "bare"})
    frequencies = {e[0][0] for e in evidence if e[0][1] == "회" and e[4].role == "daily_total"}
    if role == "intake" and roles & _INTAKE_ROLES:
        return True
    if role == "per_dose" and (roles & {"per_dose", "intake"} or ("daily_total" in roles and frequencies == {1})):
        return True
    if role == "daily_total" and ("daily_total" in roles or (roles & {"per_dose", "intake"} and frequencies == {1})):
        return True
    # 낱개 하나("하루 1포")는 섭취 정보에 횟수나 다른 양이 없을 때만 둔다 (CP46 정상 대조군)
    return value == 1 and not frequencies and not any(
        e[0][1] == unit and e[0][0] != 1 and e[4].role in _INTAKE_ROLES for e in evidence)


def _same_target(amount: tuple, evidence: Sequence[tuple], title: str, products: set[str], plain: bool) -> bool:
    """값·단위가 같은 근거 가운데 뜻(낱개 기준·총량·섭취량)과 적용 대상까지 같은 것이 있는가.
    plain은 문구의 명사가 모두 확인된 말인가 (_plain_words)."""
    quantity, head, after, how, sense = amount
    same = [e for e in evidence if e[0] == quantity]
    if sense.filled:  # "500g을 도라지로 채운"은 그 원료의 양이 확인돼야 한다
        return any(("".join(e[1]) or _object_phrase(e[2])) == sense.filled for e in same)
    if quantity[1] in _COUNT_UNITS and (plain or quantity[1] not in _ADDED_COUNT_UNITS):
        return _same_count(quantity, sense.role, same, evidence)
    # 크기("500g")를 섭취량("하루 500g")으로 말하려면 근거도 섭취량이어야 한다
    if sense.role in ("daily_total", "per_dose") and not any(e[4].role in _INTAKE_ROLES for e in same):
        return False
    for _, known_head, known_after, _, known in same:
        if sense.basis and known.basis and sense.basis != known.basis:  # "1포 80ml" → "80ml 한 병"
            continue
        if sense.total and known.basis and any(e[0][1] == known.basis and e[0][0] > 1 for e in evidence):
            continue  # 여러 개들이의 낱개 수치는 총량이 아니다
        target = "".join(known_head) or _object_phrase(known_after)
        if target == title:
            target = ""
        # 제품 크기: 근거에 대상이 없는 g·kg·mL·L은 "…를 담은 80ml 한 포"처럼 제품을 꾸며 다시 쓸 수 있다 (CP48)
        if (plain and not target and known.role not in _INTAKE_ROLES and sense.size_unit and sense.product_lead and sense.packaging is not None
                and (not sense.packaging or sense.packaging == known.basis)):
            return True
        if not target:  # 대상 없이 적은 근거("1병에 10mg")는 다른 대상에 붙이지 않는다
            phrase = _object_phrase(after)
            if "".join(head) in ("", title) and (phrase in ("", title) or (how == "verb" and phrase in products)):
                return True
        elif head:
            if any("".join(head[i:]) == target and not (i and _CONJUNCTION.search(head[i - 1]))
                   for i in range(len(head))):
                return True
        elif any("".join(map(_bare, after[:n])) == target for n in range(1, len(after) + 1)):
            return True
    return False


def approved_phrases(fact_text: str) -> dict[str, bool]:
    """인정 문구의 효능 표현(띄어쓰기·조사 제외) → 인정 문구가 "수 있"으로 말하는지.

    효능·질병 낱말이 없는 조각은 쓰지 않는다.
    """
    phrases: dict[str, bool] = {}
    for piece in _CLAIM_PIECES.split(_normalize(fact_text)):
        if "도움" not in piece:
            continue
        core = _CLAIM_TAIL.sub("", piece.split("도움")[0]).strip()
        core = re.sub(r"^.*?섭취(?:는|가|은)\s*|^(?:인체|우리\s*몸)의?\s*", "", core)
        possible = bool(re.search(r"수(?:도)?\s*있", piece[piece.index("도움"):]))
        variants = {core}
        if "하여" in core:  # "위점막을 보호하여 위건강"의 "위건강"
            variants.add(core.split("하여")[-1].strip())
        if both := re.match(r"(.+?)\s*(?:및|·)\s*(.+?)\s*(건강)$", core):  # "관절 및 연골 건강"
            variants |= {f"{both[1]} {both[3]}", f"{both[2]} {both[3]}"}
        for variant in variants:
            squashed = re.sub(r"[\s을를의에]", "", variant)
            if len(squashed) >= 3 and (FUNCTION_RE.search(squashed) or DISEASE_RE.search(squashed)):
                phrases[squashed] = phrases.get(squashed, True) and possible
    return phrases


def _without_approved(text: str, phrases: dict[str, bool]) -> str:
    """인정 표현 바로 뒤에 인정 문구만큼 완화한 말(또는 목적 표현)이 오면 지운다. 남은 효능 낱말은 확인되지 않은 것이다.

    확인된 표현끼리 "및"·"와"·쉼표로 이어지면 뒤의 완화 말을 함께 쓴다. 확인되지 않은 말이 끼면 이어지지 않는다.
    """
    if not phrases:
        return text
    ordered = sorted(phrases, key=len, reverse=True)
    loose = [_LOOSE.join(map(re.escape, phrase)) for phrase in ordered]
    single = re.compile("|".join(f"({p})" for p in loose))
    one = f"(?:{'|'.join(loose)})"
    chain = re.compile(f"{one}(?:{_JOINER}{one})*")

    def drop(match: re.Match) -> str:
        possible = any(phrases[ordered[m.lastindex - 1]] for m in single.finditer(match.group()))
        hedge = f"{_CAN_HELP if possible else _HELPS}|{_PURPOSE}"
        return " " if re.match(hedge, match.string[match.end():]) else match.group()

    # 같은 문장에서 단정하면 완화 표현이 있어도 인정하지 않는다
    return "".join(s if _ASSERTIVE.search(s) else chain.sub(drop, s) for s in _sentences(text))


# 원산지 칸의 항목 이름·서술어·국내 지역 이름. 원산지가 가리키는 대상이 아니다
_ORIGIN_LABEL = re.compile(r"원산지(?:\s*표(?:시|기))?")
_NOT_SUBJECT = re.compile(
    r"입니다|이에요|이예요|예요|이며|이고|전량|모두|(?:(?:국내|대한민국|한국|우리나라)(?:에서)?)|(?:공장|시설)(?:에서)?|"
    r"(?:제조|생산|재배|사용)(?:(?:국|원|지)(?:은|는)?|함|한|해요|합니다|했습니다|했어요|입니다)?|"
    r"(?:충남|충북|전남|전북|경남|경북|강원|경기|제주|서울|부산|대구|인천|광주|대전|울산|세종)도?")


def _words(text: str) -> set[str]:
    return {w for w in re.findall(r"[가-힣A-Za-z]{2,}", _ORIGIN_LABEL.sub(" ", text)) if not _NOT_SUBJECT.fullmatch(w)}


# "국내산(충남 금산)": 원산지 뒤 괄호는 산지 설명이다. 원료 이름이 들어 있을 때만 대상으로 읽는다
_ORIGIN_DETAIL = re.compile(rf"(?<![가-힣])({_ORIGIN_WORDS})\s*\(([^()\d]*)\)")


def _subjects(value: str, ingredients: Sequence[str]) -> set[str]:
    """제품 정보 한 절이 원산지를 말한 대상. 비어 있으면 제품 전체에 대해 말한 것이다."""
    known = {w for i in ingredients for w in _words(i)}
    value = _ORIGIN_DETAIL.sub(lambda m: m[0] if any(k in m[2] for k in known) else m[1], value)
    return _words(ORIGIN_RE.sub(r" \2 ", value))


# "국산과 중국산 여주": 이어 쓴 원산지는 뒤 원산지의 대상을 함께 가리킨다
_JOINED_ORIGINS = re.compile(rf"(?<![가-힣])((?:{_ORIGIN_WORDS})(?:\s*(?:과|와|및|,|·|ㆍ|/|&)\s*(?:{_ORIGIN_WORDS}))+)"
                             rf"\s*(?:의\s*)?([가-힣A-Za-z]{{2,}})")
_SHARE = re.compile(r"(\d+(?:\.\d+)?)\s*(?:%|퍼센트)")
# 제품 정보가 여러 원산지를 함께 쓴다고 밝히는 말. 원료명("혼합물")은 아니다
_PARTIAL_ORIGIN = re.compile(r"일부|함께|혼합(?:\s*사용|해|하여|했)|섞(?:어|었|음)")
_LISTED_ORIGINS = re.compile(rf"(?:{_ORIGIN_WORDS})\s*(?:(?P<word>[가-힣A-Za-z]{{1,10}}?)\s*)?"
                             rf"(?P<joint>과|와|및|,|·|ㆍ|/|&|\+)\s*(?:{_ORIGIN_WORDS})")  # "국산 보리, 중국산 보리"
# 둘 중 하나를 고르거나 바꾼 말이 있으면 함께 쓴다는 뜻이 아니다 ("중국산 대신 국산")
_REPLACED_ORIGIN = re.compile(r"아닌|대신|변경|바꾸|바꿔|바뀌|바뀐|또는|혹은|거나|택\s*1|중\s*(?:하나|택)")


def _spread_targets(text: str) -> str:
    """"국산·중국산 여주" → "국산 여주 중국산 여주". 한 번만 치환한다 (복사한 낱말을 다시 읽으면 끝없이 늘 수 있다)."""
    return _JOINED_ORIGINS.sub(lambda m: " ".join(f"{o} {m[2]}" for o in re.findall(_ORIGIN_WORDS, m[1])), text)


def _lists_origins(text: str) -> bool:
    """원산지를 나열했는지. 낱말 뒤의 "과·와"는 받침에 맞을 때만 조사다 ("콩과"는 조사, "사과"·"효과"는 낱말)."""
    for found in _LISTED_ORIGINS.finditer(text):
        word, joint = found["word"], found["joint"]
        if word and joint in ("과", "와") and "가" <= word[-1] <= "힣" and ((ord(word[-1]) - 0xAC00) % 28 > 0) != (joint == "과"):
            continue
        return True
    return False


def _origin_shares(sentence: str) -> tuple[list[str | None], int]:
    """원산지(ORIGIN_RE 순서)마다 붙인 비율과, 어느 원산지에도 붙지 않은 비율의 수."""
    origins = list(ORIGIN_RE.finditer(sentence))
    free = list(_SHARE.finditer(sentence))
    shares: list[str | None] = []
    for index, origin in enumerate(origins):
        end = origins[index + 1].start() if index + 1 < len(origins) else len(sentence)
        share = next((s for s in free if s.end() <= origin.start()  # "70% 국산"
                      and re.fullmatch(r"\s*(?:의\s*)?", sentence[s.end():origin.start()])), None)
        share = share or next((s for s in free if 0 <= s.start() - origin.end() <= 8 and s.start() < end  # "국산 여주 70%"
                               and not re.search(r"[,!?\n]", sentence[origin.end():s.start()])), None)
        if share:
            free.remove(share)
        shares.append(share[1] if share else None)
    return shares, len(free)


def _origin_claims(text: str) -> list[tuple[str, str, str, str | None]]:
    """(원산지, 대상 낱말, 그 문장, 붙인 비율)."""
    return [("국산" if origin in ("국내산", "한국산") else origin, target, sentence, share)
            for sentence in _sentences(_spread_targets(text))
            for (origin, target), share in zip(ORIGIN_RE.findall(sentence), _origin_shares(sentence)[0])]


# 원산지 뒤에 붙은 조사·서술어. 대상 낱말이 아니다 ("중국산을", "국산입니다"). "인삼"·"이눌린"은 대상이다
_NOT_TARGET = re.compile(r"(?:입니|이에요|이예요|이며|이고|이라|이다|이랍|인데)|(?:을|를|은|는|이|가|인|임|만|도|으로|로|과|와|에서)$")
_DOMESTIC = re.compile(r"(?:국산|(?:제주|서울|부산|대구|인천|광주|대전|울산|세종|경기|강원|충북|충남|전북|전남|경북|경남)산)")


def _compatible_origins(a: str, b: str) -> bool:
    """함께 참일 수 있는 원산지 표현. 시·도산은 국산이고, 수입산은 국내가 아닌 원산지와 어긋나지 않는다."""
    if a == b:
        return True
    pair = {a, b}
    if "국산" in pair:
        return all(_DOMESTIC.fullmatch(origin) for origin in pair)
    return bool(pair & {"수입산", "외국산"}) and not any(_DOMESTIC.fullmatch(origin) for origin in pair)


# 낱말 끝의 조사. "오이"처럼 두 글자 낱말의 끝 글자는 조사로 보지 않는다
_WORD_JOSA = re.compile(r"(?<=.)[은는을를의]$|(?<=..)[이가와과도만]$")


def _origin_targets(target: str, sentence: str, ingredients: Sequence[str]) -> set[str]:
    """원산지가 가리키는 낱말. 뒤에 대상이 없으면("보리는 국산") 같은 절의 낱말, 그것도 없으면 주원료·제품명.

    "국산 원료"처럼 원료라고만 하면 주원료 전부를 가리킨다.
    """
    known = {w for i in ingredients for w in _words(ORIGIN_RE.sub(r" \2 ", i))}
    if target and not _NOT_TARGET.match(target):
        return {target} | known if _WORD_JOSA.sub("", target) in ("원료", "원재료") else {target}
    return _words(ORIGIN_RE.sub(" ", sentence)) or known


# 한 글자 원료("콩"·"배") 뒤에 붙어도 같은 원료인 말. "콩기름"·"배추"는 다른 원료다
_ONE_LETTER_TAIL = r"(?:즙|분말|가루|추출물|추출액|농축액|농축|액|원료|음료|차|환|청|잼|칩)?(?:만|도|이|가|과|와|은|는|을|를|의|으로|로|에서)?"


def _same_word(a: str, b: str) -> bool:
    a, b = (_WORD_JOSA.sub("", re.sub(r"(?<=.)(?:으로|에서)$", "", word)) for word in (a, b))
    short, long = sorted((a, b), key=len)
    if len(short) == 1:
        return re.fullmatch(re.escape(short) + _ONE_LETTER_TAIL, long) is not None
    return long.startswith(short)


def canonical_origins(text: str, nouns: frozenset[str] = frozenset()) -> str:
    """원산지를 "…산 대상" 꼴로 바꾼다. 원산지 대조에만 쓴다 (수치·사실 검사는 원문으로 한다).

    nouns: 제품 정보에 나온 낱말. "우리는 국산"처럼 원료가 아닌 말까지 대상으로 바꾸지 않게 한다.
    """
    def grown(match: re.Match) -> str:
        place = match["place"]
        return match.group() if place in _NOT_PLACE else f"{_PLACE_ORIGIN.get(place, place + '산')} "

    def stated(match: re.Match) -> str:
        origin = match[1]
        return f"원산지는 {origin if origin.endswith('산') else _PLACE_ORIGIN.get(origin, origin + '산')}"

    def labeled(match: re.Match) -> str:
        return f"{match[2]} {match[1]}{match['share'] or ''}" if match[1] in nouns else match.group()

    def parenthesized(match: re.Match) -> str:
        parts = [re.fullmatch(rf"\s*({_ORIGIN_WORDS})({_SHARE_TEXT})?\s*", part)
                 for part in re.split(r"[,·ㆍ/]", match[2])]
        if match[1] not in nouns or not all(parts):
            return match.group()
        return ", ".join(f"{part[1]} {match[1]}{part[2] or ''}" for part in parts)

    def origin_of(place: str) -> str:
        return _PLACE_ORIGIN.get(place, place + "산")

    text = re.sub(r"(강원|경기|충북|충남|전북|전남|경북|경남)(?:특별자치)?도산", r"\1산", text)  # "강원도산" = "강원산"
    text = _PREFIXED_ORIGIN.sub(lambda m: f"{m[1] or m[2]} ", _INGREDIENT_LABEL.sub("", text))
    text = _STATED_COUNTRY.sub("원산지: ", text)
    ingredients = sorted((n for n in nouns if n not in _NOT_INGREDIENT and not re.fullmatch(_COUNTRY, n)
                          # 제품명 "도라지청"(원료+가공형)은 원료가 아니다. "국내에서 생산한 도라지청"은 제조국 주장이다
                          and not any(n != m and n.startswith(m) and re.fullmatch(_PRODUCT_FORM, n[len(m):]) for m in nouns)),
                         key=len, reverse=True)
    if ingredients:  # 한 글자 원료("배")는 뒤가 낱말 경계일 때만 ("국내 배송"은 원료가 아니다)
        named = "|".join(re.escape(n) + (_PARTICLE if len(n) == 1 else "") for n in ingredients)
        # "베트남에서 생산한 여주" → 원료 원산지. "베트남에서 생산한 여주 분말"은 제조국이라 그대로 둔다
        text = re.sub(_MADE_IN.pattern.replace("|제조|가공|만(?:든|들)|빚|담[근갔]|달[인였]", "")
                      + rf"(?=(?:{named})(?!\s*{_PRODUCT_FORM}))", lambda m: f"{origin_of(m['place'])} ", text)
        text = re.sub(rf"(?<![가-힣A-Za-z])({_COUNTRY})(?:\s*(?:현지|지역|산지|고산\s*지대))?\s*(?:(?:유기농|친환경|무농약|햇|순)\s*)?(?={named})",
                      lambda m: f"{origin_of(m[1])} ", text)
        # 원료 이름 바로 앞뒤에서 원산지를 달리 말하는 꼴 (CP45): 국산을 뜻하는 말, 도 이름, 수입, "원료(나라)"
        text = re.sub(rf"(?<![가-힣])(?:우리\s*땅에서\s*(?:난|자란|키운|기른)|국내\s*농가(?:가|에서)\s*(?:직접\s*)?(?:키운|기른|재배한)|토종)"
                      rf"\s*(?={named})", "국산 ", text)
        text = re.sub(rf"(?<![가-힣])(강원|경기|충북|충남|전북|전남|경북|경남)도\s*(?={named})", r"\1산 ", text)
        text = re.sub(rf"(?<![가-힣])수입\s*(?={named})", "수입산 ", text)
        text = re.sub(rf"(?<![가-힣A-Za-z])({named})\s*\(\s*({_COUNTRY})\s*\)",
                      lambda m: f"{origin_of(m[2])} {m[1]}", text)
    if nouns:  # "베트남산여주"처럼 붙여 쓴 것: 제품 정보의 낱말 앞에서 끊어 읽는다
        known = "|".join(map(re.escape, sorted(nouns, key=len, reverse=True)))
        text = re.sub(rf"(?<![가-힣A-Za-z])((?:[가-힣]{{2,}}|[A-Za-z]{{2,}})산)(?={known})", r"\1 ", text)
    text = _STATED_ORIGIN.sub(stated, _GROWN.sub(grown, text))
    return _LABELED_ORIGIN.sub(labeled, _PARENTHESIZED.sub(parenthesized, text))


def manufacturing_places(text: str) -> set[tuple[str, bool]]:
    """(생산·제조·가공했다고 말한 곳, "생산"인지). 원료 원산지로 바꿔 읽은 뒤(canonical_origins)의 글에 쓴다."""
    found = [(m["place"], m.groupdict().get("verb") == "생산")
             for pattern in (_MADE_IN, _MADE_LABEL) for m in pattern.finditer(text)]
    return {("국내" if place in ("한국", "대한민국", "우리나라") else place, grown) for place, grown in found}


def unsupported_places(text: str, information: str, origins: set[str]) -> set[str]:
    """제품 정보로 확인되지 않는 제조국. origins는 제품 정보에 적힌 원료 원산지.

    "생산"은 재배·수확일 수도 있어 같은 곳의 원료 원산지도 근거다. "제조·가공·만든"에는 원료 원산지가 근거가 아니다.
    """
    made = {place for place, _ in manufacturing_places(information)}
    return {place for place, grown in manufacturing_places(text)
            if place not in made and not (grown and _PLACE_ORIGIN.get(place, place + "산") in origins)}


def origin_nouns(values: Iterable[str]) -> frozenset[str]:
    """제품 정보에 나온 낱말. 원료 이름으로 보고 "베트남 여주"처럼 "산" 없는 원산지를 읽는다."""
    return frozenset(w for v in values for w in re.findall(r"[가-힣A-Za-z]+", ORIGIN_RE.sub(r" \2 ", v)))


def _about(claim: tuple, targets: set[str], ingredients: Sequence[str]) -> bool:
    """원산지 주장이 targets와 같은 대상에 관한 것인지."""
    return any(_same_word(a, b) for a in targets for b in _origin_targets(claim[1], claim[2], ingredients))


def _declared_blend(a: str, b: str, targets: set[str], values: Sequence[Sequence[str]],
                    ingredients: Sequence[str], registered: set[str]) -> bool:
    """제품 정보가 같은 대상에 두 원산지를 함께 쓴다고 밝혔는지. 값끼리 어긋나기만 하면 False."""
    def stating(origin: str) -> set[int]:
        return {index for index, clauses in enumerate(values) for clause in clauses for claim in _origin_claims(clause)
                if _compatible_origins(origin, claim[0]) and _about(claim, targets, ingredients)}

    def written(index: int) -> str:
        return ", ".join(clause.strip() for clause in values[index] if clause.strip())

    first, second = stating(a), stating(b)
    if any(_REPLACED_ORIGIN.search(written(index)) for index in first | second):
        return False
    listed = {index for index, clauses in enumerate(values) if " ".join(clauses).strip() in registered}
    return bool(
        any(_lists_origins(written(index))  # 한 값에 나열하거나 각각의 비율을 적었다
            or sum(claim[3] is not None for claim in _origin_claims(written(index))) >= 2 for index in first & second)
        or (first & listed - second and second & listed - first)  # 접수 주원료에 각각 적었다
        or any(_PARTIAL_ORIGIN.search(written(index)) for index in first | second))


def _conflicting_origin(claim: tuple, claims: Sequence[tuple], unbound: int, stated: Sequence[tuple],
                        values: Sequence[Sequence[str]], ingredients: Sequence[str], registered: set[str]) -> bool:
    """같은 대상의 원산지를 제품 정보가 여럿 말할 때, 이 주장이 그것을 사실대로 적지 않았으면 True."""
    origin, target, sentence, share = claim
    targets = _origin_targets(target, sentence, ingredients)
    others = {found[0] for found in stated
              if not _compatible_origins(origin, found[0]) and _about(found, targets, ingredients)}
    if not others:
        return False
    if unbound or not all(_declared_blend(origin, other, targets, values, ingredients, registered) for other in others):
        return True
    if share is not None:  # 비율을 밝히면 하나만 적어도 단일 원산지로 읽히지 않는다. 비율은 제품 정보와 같아야 한다
        return not any(found[0] == origin and found[3] == share and _about(found, targets, ingredients)
                       for found in stated)
    return not all(any(_compatible_origins(other, named[0]) and _about(named, targets, ingredients) for named in claims)
                   for other in others)


def _stated_as(origin: str, registered: str) -> bool:
    """제품 정보의 원산지(registered)가 문구의 원산지(origin)를 뒷받침하는가. "수입"은 나라를 적은 정보면 참이다."""
    if origin == registered:
        return True
    place = registered[:-1]
    return (origin in ("수입산", "외국산") and bool(re.fullmatch(_COUNTRY, place))
            and place not in ("국내", "대한민국", "한국", "우리나라"))


def _new_origin(text: str, values: Sequence[Sequence[str]], ingredients: Sequence[str],
                registered: set[str] = frozenset()) -> bool:
    """제품 정보에 없는 원산지, 다른 대상(국산 보리 → 국산 원료)에 붙인 원산지, 혼합을 사실대로 적지 않은 원산지면 True.

    values: 제품 정보 값마다의 (부정하지 않은) 절 목록. registered: 접수 주원료.
    """
    evidence = [clause for clauses in values for clause in clauses]
    all_stated = [found for value in evidence for found in _origin_claims(value)]
    text = _NEGATED_ORIGIN.sub(" ", text)  # 부정한 원산지는 _unsupported_negation이 본다
    claims = _origin_claims(text)
    unbound = sum(_origin_shares(sentence)[1] for sentence in _sentences(_spread_targets(text))
                  if ORIGIN_RE.search(sentence))
    for claim in claims:
        origin, target, sentence, _ = claim
        if _conflicting_origin(claim, claims, unbound, all_stated, values, ingredients, registered):
            return True
        words, stated, whole = set(), False, False
        for value in evidence:
            if found := [claim for claim in _origin_claims(value) if _stated_as(origin, claim[0])]:
                stated = True
                subjects = _subjects(value, ingredients)
                subjects |= {claim[1] for claim in found  # 한 글자 원료
                             if claim[1] and not _NOT_TARGET.match(claim[1]) and not _NOT_SUBJECT.fullmatch(claim[1])}
                whole = whole or not subjects
                words |= subjects or {w for i in ingredients for w in _words(i)}
        if not stated:
            return True
        if not target or target.startswith(("입", "이", "인", "임")):  # "보리는 국산입니다"
            # "원산지: 국산"처럼 대상 없이 말한 문구는 제품 정보도 대상 없이 말했을 때만 근거가 있다
            if not (whole and not _words(ORIGIN_RE.sub(" ", sentence))) and not any(word in sentence for word in words):
                return True
        elif not any(_same_word(target, word) for word in words):
            return True
    return False


def _unsupported_negation(text: str, values: Sequence[Sequence[str]], denied: Sequence[tuple[str, str]],
                          ingredients: Sequence[str]) -> bool:
    """"중국산이 아닌"이라고 했는데 제품 정보로 확인되지 않으면 True. denied: 제품 정보가 부정한 (원산지, 대상 낱말)."""
    stated = [found for clauses in values for clause in clauses for found in _origin_claims(clause)]
    for sentence in _sentences(text):
        for match in _NEGATED_ORIGIN.finditer(sentence):
            origin = "국산" if match[1] in ("국내산", "한국산") else match[1]
            obj = (match["object"] or "").strip()
            targets = ({obj} if obj else _words(ORIGIN_RE.sub(r" \2 ", _NEGATED_ORIGIN.sub(" ", sentence)))
                       or {w for i in ingredients for w in _words(i)})
            about = [found for found in stated if _about(found, targets, ingredients)]
            if any(_compatible_origins(origin, found[0]) for found in about):
                return True
            if not about and not any(_compatible_origins(origin, other) and (not word or any(_same_word(word, t) for t in targets))
                                     for other, word in denied):
                return True
    return False


# 원료가 아닌 말: "정성을 담은", "자연의 향을 담은"
_NOT_SUBSTANCE = re.compile(
    r"(?:정성|마음|사랑|진심|맛|향|향기|풍미|온기|자연|계절|여유|일상|시간|행복|즐거움|편안함|감성|이야기|기쁨|미소|전통|"
    r"손맛|영양|깊이|기운|온정|휴식|하루|것|원료|재료|제품|선물|가치|노력|약속|건강|포|병|정|잔|팩|스틱|캡슐|알|개)")
_NOMINAL = re.compile(r"[가-힣]*(?:함|움|음)$")  # 신선함·고마움처럼 성질을 이름으로 쓴 말
_CONTAINS = re.compile(r"(?:담(?:은|긴|았|아|겼)|넣(?:은|었|어)|함유|더(?:한|해)|채(?:운|워)|들어\s*(?:간|있))")
_ADVERBS = {"함께", "가득", "듬뿍", "한가득", "그대로", "통째로", "아낌없이", "넉넉히", "고스란히", "모두", "직접", "정성껏", "온전히"}
_JOINS = re.compile(r"(?:과|와|랑|하고)$")
_PROCESSED = re.compile(r"(?<=.)(?:농축액|추출액|추출물|농축|추출|분말|가루|진액|원액|엑기스|즙|청|액|차|잎|뿌리|열매)$")


_OBJECT = re.compile(r"(?<=.)(?:을|를)$")
_SUBJECT = re.compile(r"(?<=..)(?:이|가)$")  # "아로니아가 들어간"
_CONNECTIVE = re.compile(r"(?:아|어|여|해|워|려|내)$")  # "도라지를 달여 담은"의 "달여"


def contained_names(text: str) -> list[str]:
    """"A와 B를 담은"에서 담겼다고 말하는 것 (A, B). 목적어 조사가 없으면 "함유"만 본다."""
    found = []
    for verb in _CONTAINS.finditer(text):
        words = re.split(r"(?<=[,·ㆍ/&+])|\s+", re.split(r"[!?\n]|\.(?!\d)", text[:verb.start()])[-1].strip())
        words = [w for w in words if w]
        while words and (words[-1] in _ADVERBS or re.search(r"(?:게|히)$", words[-1])):
            words.pop()
        if not words:
            continue
        head = words.pop()
        marker = _SUBJECT if verb.group().startswith("들어") else _OBJECT
        if not (marker.search(head) or _OBJECT.search(head)) and verb.group() != "함유":
            back = next((i for i in range(len(words) - 1, max(-1, len(words) - 5), -1) if _OBJECT.search(words[i])), None)
            if back is None or not _CONNECTIVE.search(head):
                continue
            head = words[back]
            del words[back:]
        head = marker.sub("", _OBJECT.sub("", head.strip(",·ㆍ/&+")))
        heads = [head]
        while words:  # "홍삼과 도라지를 함께"
            previous = words[-1]
            joined = previous.rstrip(",·ㆍ/&+")
            if joined != previous or previous in ("및", "그리고") or (_JOINS.search(previous) and len(previous) > 1):
                words.pop()
                if previous not in ("및", "그리고"):
                    heads.append(_JOINS.sub("", joined))
                continue
            break
        # 숫자로 시작하는 말("500g을 담은")은 원료가 아니라 수치 대조의 몫이다
        found += [h for h in heads if re.fullmatch(r"[가-힣A-Za-z][가-힣A-Za-z0-9]*", h)]
    return found


def _new_ingredient(text: str, evidence: Sequence[str], ingredient_names: Iterable[str]) -> bool:
    """제품 정보에 없는 원료명. evidence: 제품 정보와 확인된 제품 사실 문장."""
    letters = _squash(" ".join(evidence)).casefold()
    known = {w.casefold() for value in evidence for w in re.findall(r"[가-힣A-Za-z]{2,}", value)}
    known |= {_WORD_JOSA.sub("", w) for w in known}
    single = {w for value in evidence for w in re.findall(r"(?<![가-힣])[가-힣](?![가-힣])", value)}  # "배", "콩"
    for name in contained_names(text):
        name = name.casefold()
        base = name
        while (shorter := _PROCESSED.sub("", base)) != base:  # "배즙", "도라지농축액"은 원 원료로 본다
            base = shorter
        if (name in letters or _NOT_SUBSTANCE.fullmatch(name) or _NOMINAL.fullmatch(name)
                or base in known or base in single
                or any(name.endswith(word) for word in known)):  # "통도라지"
            continue
        return True
    words = [w for w in re.split(r"[^0-9a-z가-힣]+", text.casefold()) if w]
    missing = tuple(key for key in ingredient_names if key not in letters)
    return bool(missing) and any("".join(words[i:]).startswith(missing) for i in range(len(words)))


def check_suggestion(text: str, *, product_info: Iterable[str | None] = (), names: Iterable[str | None] = (),
                     confirmed_facts: Iterable[dict] = (), health_functional: bool = False,
                     ingredient_names: Iterable[str] = ()) -> tuple[str, ...]:
    """걸린 규칙 이름 (위 docstring 순서). 빈 튜플이면 통과.

    names: 제품명(첫 번째)·주원료. 그 이름 안의 효능 낱말은 주장으로 보지 않는다.
    confirmed_facts: 판정 경로가 CONFIRMED로 확인한 제품 사실 {factText, conditions}.
    ingredient_names: 문구에서 찾을 공식 원료명 낱말 (suggestion_info.official_ingredient_keys).
    """
    text = _normalize(text)
    info = [_normalize(v) for v in product_info if v]
    names = [_normalize(n).strip() for n in names if n]
    facts = list(confirmed_facts)
    # 부정한 절("10g 아님", "무첨가는 아닙니다")은 근거에서 뺀다. "국산 여주(중국산 아님)"은 부정한 원산지만 뺀다
    def affirmed(value: str) -> list[str]:
        return [c for c in re.split(r"[!?\n]|(?<!\d)[.,]|[.,](?!\d)", _NEGATED_ORIGIN.sub(" ", value))
                if not _NEGATION.search(c)]

    clauses = [c for v in info for c in affirmed(v)]
    nouns = origin_nouns([*info, *names])
    values = [affirmed(canonical_origins(v, nouns)) for v in info]
    origin_text = canonical_origins(text, nouns)
    denied = [("국산" if m[1] in ("국내산", "한국산") else m[1], (m["object"] or "").strip())
              for v in info for m in _NEGATED_ORIGIN.finditer(canonical_origins(v, nouns))]
    official = [_normalize(" ".join([f.get("factText") or "", *(f.get("conditions") or [])])) for f in facts]
    approved: dict[str, bool] = {}
    for fact in facts:
        for phrase, possible in approved_phrases(fact.get("factText") or "").items():
            approved[phrase] = approved.get(phrase, True) and possible
    unclaimed = _without_approved(text, approved)

    credential = _HFF_LABEL.sub(" ", unclaimed) if health_functional else unclaimed
    if facts:
        credential = _RECOGNIZED_INGREDIENT.sub(" ", credential)
    effects = unclaimed
    for name in sorted(names, key=len, reverse=True):
        if len(name) >= 2 and not FUNCTION_RE.fullmatch(name):
            effects = effects.replace(name, " ")

    # "여주(국산 70%)"로 적은 비율도 "국산 여주 70%"의 근거다
    title = "".join(_words_of(names[0])) if names else ""
    known_amounts = [a for value in [*clauses, *(c for value in values for c in value), *official]
                     for a in extract_amounts(value, title)]
    products = {"".join(_words_of(n)) for n in names}
    known_facts = {_squash(m.group()) for value in clauses for m in FACT_RE.finditer(value)}
    plain = _plain_words(text, [*product_info, *names])
    checks = (
        ("DISEASE", DISEASE_RE.search(unclaimed)),
        ("ABSOLUTE", ABSOLUTE_RE.search(text)),
        ("UNVERIFIED", CREDENTIAL_RE.search(credential)),
        ("NEW_FUNCTION", FUNCTION_RE.search(effects)),
        ("NEW_PROOF", PROOF_RE.search(text)),
        ("NEW_NUMBER", any(not _same_target(a, known_amounts, title, products, plain)
                           for a in extract_amounts(re.sub(r"365\s*일", " ", text), title))),
        ("NEW_FACT", {_squash(m.group()) for m in FACT_RE.finditer(text)} - known_facts
         or _new_origin(origin_text, values, names, {canonical_origins(n, nouns) for n in names[1:]} | set(names[1:]))
         or _unsupported_negation(origin_text, values, denied, names)
         or unsupported_places(origin_text, " , ".join(clauses),
                               {claim[0] for value in values for c in value for claim in _origin_claims(c)})),
        ("NEW_INGREDIENT", _new_ingredient(text, [*info, *names, *official], ingredient_names)),
    )
    return tuple(name for name, hit in checks if hit)
