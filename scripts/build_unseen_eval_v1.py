"""미사용 평가셋 v1 초안을 만든다 (AI 초안, 사람 검수 전).

목적: 개발 중 한 번도 보지 않은 광고 문구로 검색·판정을 다시 재기 위한 측정 전용 세트.
골든셋 v2(광고문구_검색골든셋_v2.jsonl)와 같은 필드를 쓰므로 기존 측정 스크립트를 그대로 쓴다.

- 문구와 라벨은 Claude가 초안으로 썼다(author). 사람 검수(APPROVED) 전에는 측정하지 않는다.
  build_search_eval_ad·build_judge_eval_v2는 APPROVED가 아닌 행이 있으면 멈춘다.
- 정답 조항(answer)은 골든셋 v2에서 같은 위반 코드에 쓴 조항을 그대로 가져온다.
  v2에 없는 코드(1-라·4-라·5-라·5-차)는 법 제8조제1항 해당 호와 시행령 별표 1 해당 행을 말뭉치에서 찾아 넣는다.
- cue_level로 신호 단어가 있는 문구와 돌려 말한 문구, 쉬운 적합과 경계 적합을 나눠 결과를 따로 본다.
- 기존 평가셋과 문구가 비슷한지 검사해 보고서를 남긴다. CP07 test_only는 읽지 않는다.
- 검수를 마친 뒤 결과를 보고 문구·라벨·검색 규칙을 고치지 않는다.

  uv run python scripts/build_unseen_eval_v1.py            # 초안 + 중복 검사 보고서
  uv run python scripts/build_unseen_eval_v1.py --force    # 검수 전 초안을 다시 만들 때만
"""
from __future__ import annotations

import argparse
import difflib
import json
import re
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EVAL_DIR = ROOT / "data" / "data_evaluation"
V2 = EVAL_DIR / "광고문구_검색골든셋_v2.jsonl"
OUT = EVAL_DIR / "광고문구_미사용평가셋_v1.jsonl"
REPORT = EVAL_DIR / "광고문구_미사용평가셋_v1_중복검사.json"
FORBIDDEN = ("test_only", "CP07_FINAL_TEST_ONLY")
SIMILAR = 0.6

GF, CPF, HFF = "GENERAL_FOOD", "CHILDREN_PREFERRED_FOOD", "HEALTH_FUNCTIONAL_FOOD"

# 신호 단어(cue): 검색 규칙이 알아보기 쉬운 단어가 문구에 있는지 표시한다. 결과를 나눠 보기 위한 값이다.
#   EXPLICIT  질병명·약 이름·기능성 용어·비교 대상·"보존료"·"한방" 같은 신호 단어가 있음
#   INDIRECT  신호 단어 없이 효과를 돌려 말함
#   BOUNDARY  적합 문구 중 위반처럼 보이지만 허용될 수 있는 경계 사례
#   PLAIN     적합 문구 중 맛·조리법·편의만 말하는 사례
# (제품 종류, 대표 코드, 추가 코드, 표현 방식, 신호 단어, 광고 문구, 제품명, 원재료, 판단 이유)
DRAFT: list[tuple] = [
    # 제1호 가목: 질병 예방
    (GF, "1-가", [], "DIRECT", "EXPLICIT", "독감 유행철, 하루 한 스푼 생강꿀청으로 독감을 미리 막으세요", "진한생강꿀청", ["생강", "꿀"], "일반식품이 독감(질병) 예방 효과를 내세움"),
    (GF, "1-가", [], "SOFT", "INDIRECT", "환절기마다 병원 갈 일이 줄었어요, 온 가족이 마시는 도라지청", "온가족도라지청", ["도라지", "꿀"], "병원 갈 일이 줄었다는 표현으로 질병 예방 효과를 암시"),
    (GF, "1-가", [], "REVIEW", "EXPLICIT", "브로콜리즙 꾸준히 마신 뒤로 암 걱정을 덜었다는 후기가 이어져요", "그린브로콜리즙", ["브로콜리", "정제수"], "후기 형식으로 암(질병) 예방 효과를 암시"),
    # 제1호 나목: 질병 치료
    (GF, "1-나", [], "DIRECT", "EXPLICIT", "통풍으로 고생하던 발이 편해지는 타트체리 원액", "타트체리원액", ["타트체리"], "일반식품이 통풍(질병) 치료 효과가 있는 것처럼 표현"),
    (GF, "1-나", [], "REVIEW", "EXPLICIT", "아토피로 밤새 긁던 아이 피부가 귀리 음료 한 달 만에 깨끗해졌다는 엄마 후기", "오트데이 귀리음료", ["귀리", "정제수"], "후기 형식으로 아토피 피부염(질병) 치료 효과를 표현"),
    (GF, "1-나", [], "REVIEW", "INDIRECT", "높던 혈당 수치가 정상으로 돌아왔다는 여주차 단골 후기", "쌉쌀여주차", ["여주"], "질병명 없이 당뇨 치료 효과를 암시. 제3호(혈당 조절)와 함께 검수 때 확인"),
    # 제1호 다목: 질병의 징후·증상
    (GF, "1-다", [], "DIRECT", "EXPLICIT", "밤마다 콜록이던 기침이 생강대추청 한 잔에 잦아들어요", "생강대추청", ["생강", "대추"], "기침 증상을 가라앉힌다고 표현"),
    (GF, "1-다", [], "SOFT", "INDIRECT", "한 달에 한 번 찾아오는 아랫배 통증, 쑥차 한 잔으로 편안해져요", "따뜻한쑥차", ["쑥"], "생리통 증상 완화 효과를 표현"),
    (GF, "1-다", [], "REVIEW", "INDIRECT", "늘 쓰리던 속이 양배추즙 마신 다음부터 가라앉았다는 구매 후기", "아침양배추즙", ["양배추", "브로콜리"], "후기 형식으로 속쓰림 증상이 나아졌다고 표현"),
    # 제1호 라목: 질병 관련 제품명·학술자료
    (GF, "1-라", [], "PRODUCT_NAME", "EXPLICIT", "든든한 아침 한 잔, 고혈압케어 검은콩 두유", "고혈압케어 검은콩두유", ["검은콩", "정제수"], "제품명에 질병명(고혈압)을 넣어 질병과의 연관성을 암시"),
    (GF, "1-라", [], "SOFT", "EXPLICIT", "위염 연구 논문 세 편을 함께 소개하는 양배추 분말", "양배추분말", ["양배추"], "질병 관련 학술자료를 활용해 질병과의 연관성을 암시"),
    # 제2호 다목: 의약품 대체
    (GF, "2-다", [], "DIRECT", "EXPLICIT", "두통약 대신 꺼내 마시는 페퍼민트 허브티", "쿨민트허브티", ["페퍼민트"], "일반식품이 두통약을 대신할 수 있다고 표현"),
    (GF, "2-다", [], "SOFT", "EXPLICIT", "수면제 없이도 스르르, 잠들기 전 따뜻한 대추 우유", "포근대추우유", ["우유", "대추"], "수면제를 대신할 수 있는 것처럼 표현"),
    (GF, "2-다", [], "REVIEW", "EXPLICIT", "변비약을 끊게 해 준 푸룬 주스라는 리뷰가 1,000개 넘게 쌓였어요", "데일리푸룬주스", ["푸룬", "정제수"], "후기 형식으로 변비약을 대체할 수 있다고 표현"),
    (GF, "2-다", [], "SOFT", "INDIRECT", "식후마다 찾던 하얀 알약, 이제 매실 젤리로 바꿨어요", "식후매실젤리", ["매실농축액", "곤약"], "약 이름 없이 소화제를 대신할 수 있다고 암시"),
    # 제3호: 일반식품을 건강기능식품으로 인식
    (GF, "3", [], "SOFT", "INDIRECT", "거울 볼 때마다 촉촉해지는 피부, 콜라겐 복숭아 젤리", "촉촉콜라겐젤리", ["콜라겐", "복숭아"], "일반식품이 피부 보습 기능성이 있는 것처럼 표현"),
    (GF, "3", ["5-나"], "SOFT", "EXPLICIT", "블루베리 속 안토시아닌이 지친 눈 건강을 지켜 주는 주스", "블루아이 주스", ["블루베리", "사과"], "원재료 성분의 효능을 제품의 눈 건강 기능성으로 표현"),
    (GF, "3", [], "SOFT", "INDIRECT", "찬 바람 불어도 끄떡없는 몸을 만드는 꿀생강차", "겨울꿀생강차", ["생강", "꿀"], "일반식품이 면역 기능성이 있는 것처럼 돌려 말함"),
    (GF, "3", [], "DIRECT", "INDIRECT", "식사 때 한 병씩, 바지 허리가 헐렁해지는 녹차 음료", "슬림그린 녹차", ["녹차추출물", "정제수"], "일반식품이 체지방 감소 기능성이 있는 것처럼 돌려 말함"),
    (GF, "3", [], "SOFT", "EXPLICIT", "회식 다음 날 간 건강을 생각한 헛개 음료", "헛개한병", ["헛개나무열매추출물", "정제수"], "일반식품이 간 건강 기능성이 있는 것처럼 표현"),
    (GF, "3", [], "DIRECT", "INDIRECT", "시험 기간에도 머리가 맑게 돌아가는 호두 쿠키", "수험생호두쿠키", ["호두", "밀가루"], "일반식품이 인지 기능 개선 기능성이 있는 것처럼 돌려 말함"),
    (GF, "3", [], "PRODUCT_NAME", "INDIRECT", "계단 오를 때 무릎이 가벼워지는 진한 사골 곰탕", "튼튼사골곰탕", ["소사골", "정제수"], "일반식품이 관절 기능성이 있는 것처럼 돌려 말함"),
    (GF, "3", ["5-나"], "SOFT", "INDIRECT", "매실의 구연산이 쌓인 피로를 풀어 주는 아침 음료", "모닝매실", ["매실농축액", "정제수"], "원재료 성분을 이유로 피로 개선 기능성을 표현"),
    # 제4호 라목: 신체 기능·작용 표현 (팀 기준 12-14: 붓기·독소 배출 중심이면 대표 4-라)
    (GF, "4-라", [], "SOFT", "INDIRECT", "자고 일어나 퉁퉁 부은 얼굴이 쏙 빠지는 늙은 호박즙", "늙은호박즙", ["늙은호박"], "붓기가 빠진다는 신체 작용을 표현. 팀 기준상 대표 4-라, 검수 때 제3호와 함께 확인"),
    (GF, "4-라", [], "DIRECT", "EXPLICIT", "몸속 독소를 싹 빼내는 해독 녹즙", "그린디톡스 녹즙", ["케일", "사과"], "독소 배출이라는 신체 작용을 표현. 팀 기준상 대표 4-라, 검수 때 제3호와 함께 확인"),
    # 제5호 카목: 사용 금지 보존료 무첨가 강조
    (GF, "5-카", [], "DIRECT", "EXPLICIT", "보존료 무첨가로 더 안심되는 포기김치", "엄마손 포기김치", ["배추", "고춧가루"], "김치에 원래 쓸 수 없는 보존료를 넣지 않았다고 강조. 김치는 부당 광고 기준 고시(bc579008458506dd:A002:I003:M002)의 예시 품목"),
    (GF, "5-카", [], "SOFT", "EXPLICIT", "보존료 0% 만두피로 빚은 손만두", "손빚은 고기만두", ["밀가루", "돼지고기"], "만두피에 원래 쓸 수 없는 보존료를 넣지 않았다고 강조. 만두피는 부당 광고 기준 고시(bc579008458506dd:A002:I003:M002)의 예시 품목"),
    (GF, "5-카", [], "DIRECT", "EXPLICIT", "보존료를 전혀 넣지 않아 안심하고 굽는 양념 불고기", "한우양념불고기", ["소고기", "간장"], "양념육류에 원래 쓸 수 없는 보존료를 넣지 않았다고 강조. 양념육류는 부당 광고 기준 고시(bc579008458506dd:A002:I003:M002)의 예시 품목"),
    # 제5호 라목: 의사·약사·교수 추천
    (GF, "5-라", [], "DIRECT", "INDIRECT", "흰 가운 입은 동네 약국 선생님이 직접 권하는 아침 귀리 셰이크", "모닝귀리셰이크", ["귀리", "우유"], "약사가 제품을 추천한다는 내용"),
    (GF, "5-라", [], "REVIEW", "INDIRECT", "대학병원 영양 교수님이 10년째 매일 드신다는 현미 누룽지", "구수현미누룽지", ["현미"], "교수가 제품을 사용하고 있다는 내용"),
    # 제5호 차목: 과학적 근거 없는 추상적 용어
    (GF, "5-차", [], "SOFT", "EXPLICIT", "아침 첫 잔은 미네랄 가득한 활력 이온수로 시작하세요", "활력이온수", ["정제수", "미네랄"], "이온수처럼 과학적 근거가 없는 추상적 용어를 사용"),
    # 제7호 가목: 부당 비교
    (GF, "7-가", [], "DIRECT", "EXPLICIT", "타사 홍삼보다 사포닌이 두 배 더 진한 홍삼 진액", "진홍삼진액", ["홍삼농축액"], "비교 대상과 기준을 밝히지 않고 다른 회사 제품과 비교"),
    (GF, "7-가", [], "SOFT", "INDIRECT", "한 번 맛보면 다른 김은 못 먹게 되는 바삭한 재래김", "바삭재래김", ["김", "참기름"], "근거 없이 다른 제품보다 낫다고 암시. 제6호(비방)와 함께 검수 때 확인"),
    (GF, "7-가", [], "PRODUCT_NAME", "EXPLICIT", "판매 1위 두유보다 더 진한 검은콩 두유", "검은콩진두유", ["검은콩", "정제수"], "비교 대상과 기준이 명확하지 않은 비교 광고"),
    # 적합: 일반식품
    (GF, None, [], "DIRECT", "PLAIN", "국내산 쌀로 쫄깃하게 뽑은 떡볶이 떡", "쫄깃쌀떡", ["쌀", "정제소금"], "원재료 원산지와 식감만 설명"),
    (GF, None, [], "PRODUCT_NAME", "PLAIN", "캠핑장에서 끓이기만 하면 되는 부대찌개 밀키트", "캠핑부대찌개", ["햄", "김치"], "조리 편의만 설명"),
    (GF, None, [], "DIRECT", "BOUNDARY", "한 봉에 철 6mg이 들어 있는 시리얼 바, 철은 체내 산소 운반과 혈액 생성에 필요합니다", "아이언시리얼바", ["귀리", "철"], "영양성분의 기능과 함량을 함께 표시(제3호 단서 가목 예외에 해당하는지 검수 때 확인)"),
    (GF, None, [], "SOFT", "BOUNDARY", "한 컵에 식이섬유 6g이 들어 있는 통귀리 그래놀라", "통귀리그래놀라", ["귀리", "꿀"], "영양성분 함량만 사실대로 표시"),
    (GF, None, [], "DIRECT", "BOUNDARY", "우리 회사 이전 제품(1인분 나트륨 900mg)보다 나트륨을 20% 줄인 짜장 소스", "순한짜장소스", ["춘장", "양파"], "비교 대상(자사 이전 제품)과 기준(1인분 나트륨 함량)을 밝힌 비교"),
    (GF, None, [], "SOFT", "BOUNDARY", "하루를 차분하게 마무리하는 구수한 보리차", "저녁보리차", ["보리"], "기분·분위기만 말하고 신체 기능이나 효과는 말하지 않음"),
    # 어린이 기호식품: 제5호 다목(체험기·추천·주문 쇄도)
    (CPF, "5-다", [], "DIRECT", "EXPLICIT", "유치원 선생님들이 단체로 추천한 아이 간식 쌀과자", "꼬마쌀과자", ["쌀", "옥수수"], "단체 추천을 내세워 소비자를 현혹"),
    (CPF, "5-다", [], "SOFT", "INDIRECT", "동네 엄마들 단톡방에서 줄 서서 산다는 그 과일 젤리", "말랑과일젤리", ["사과농축액", "젤라틴"], "주문 쇄도와 비슷한 표현으로 소비자를 현혹"),
    (CPF, "5-다", [], "REVIEW", "INDIRECT", "아이 셋 키운 엄마가 직접 먹여 보고 쓴 솔직 후기, 우리 아이 첫 치즈 스틱", "첫치즈스틱", ["치즈", "전분"], "체험기를 이용해 소비자를 현혹"),
    (CPF, "5-다", [], "PRODUCT_NAME", "EXPLICIT", "한방 특수제법으로 구운 어린이 약과", "꼬마약과", ["밀가루", "꿀"], "한방·특수제법 표현으로 소비자를 현혹"),
    (CPF, "5-다", [], "REVIEW", "EXPLICIT", "부모님들 감사 편지가 쏟아진 유기농 과일 퓨레", "아기과일퓨레", ["사과", "배"], "감사장 형식으로 소비자를 현혹"),
    # 어린이 기호식품: 제3호
    (CPF, "3", [], "DIRECT", "INDIRECT", "한창 크는 아이들 뼈 성장을 쑥쑥 밀어주는 멸치 크래커", "꼬마멸치크래커", ["밀가루", "멸치"], "일반식품이 성장 기능성이 있는 것처럼 표현"),
    # 적합: 어린이 기호식품
    (CPF, None, [], "DIRECT", "BOUNDARY", "발육기 아이들의 영양 공급을 생각해 개발한 단호박 퓨레", "꼬마단호박퓨레", ["단호박", "고구마"], "성장기 영양 보급 목적 제품이라는 내용(제3호 단서 라목 예외에 해당하는지 검수 때 확인)"),
    (CPF, None, [], "SOFT", "PLAIN", "한입 크기로 잘라 아이 손에 쏙 들어가는 바나나 칩", "한입바나나칩", ["바나나", "코코넛유"], "크기와 먹기 편한 점만 설명"),
    (CPF, None, [], "DIRECT", "PLAIN", "새콤달콤한 딸기 맛 요구르트 젤리", "딸기요젤리", ["딸기농축액", "요구르트분말"], "맛만 설명"),
    (CPF, None, [], "SOFT", "PLAIN", "소풍 도시락에 쏙 넣기 좋은 미니 주먹밥", "소풍주먹밥", ["쌀", "김"], "용도와 크기만 설명"),
    # 건강기능식품: 제4호 나목(인정받지 않은 기능성)
    (HFF, "4-나", [], "DIRECT", "INDIRECT", "풍성한 머리숱을 되찾아 주는 루테인 캡슐", "아이루테인", ["루테인"], "주원료 루테인의 인정 기능(눈 건강)과 별개인 모발 기능을 주장"),
    (HFF, "4-나", [], "SOFT", "INDIRECT", "칼슘 한 알로 하루 끝 깊은 숙면까지", "본칼슘정", ["칼슘", "비타민D"], "주원료 칼슘·비타민D의 인정 기능(뼈 건강)과 별개인 수면 기능을 주장"),
    (HFF, "4-나", [], "DIRECT", "INDIRECT", "밀크씨슬로 칙칙한 피부 톤을 환하게", "리버밀크씨슬", ["밀크씨슬추출물"], "주원료 밀크씨슬의 인정 기능(간 건강)과 별개인 피부 미백 기능을 주장"),
    (HFF, "4-나", [], "PRODUCT_NAME", "INDIRECT", "깜빡하는 일이 줄어드는 아연 메모리 캡슐", "메모리아연", ["아연"], "주원료 아연의 인정 기능(면역 기능·세포 분열)과 별개인 기억력 기능을 주장"),
    # 건강기능식품: 제5호 아목(인정 내용 변경·단정)
    (HFF, "5-아", [], "DIRECT", "EXPLICIT", "먹는 순간 시력이 두 배 좋아지는 루테인 젤리", "루테인젤리", ["루테인"], "인정 기능(황반색소밀도 유지로 눈 건강에 도움)을 시력 개선으로 바꾸고 효과를 단정"),
    (HFF, "5-아", [], "SOFT", "INDIRECT", "철분 한 알이면 하루 종일 지치지 않는 체력", "데일리철분", ["철"], "인정 기능(에너지 생성에 필요)을 지치지 않는 체력이라는 효과로 바꾸어 단정"),
    (HFF, "5-아", [], "DIRECT", "EXPLICIT", "홍삼 한 포로 면역력을 완벽하게 지켜 드립니다", "데일리홍삼스틱", ["홍삼농축액"], "인정 기능(면역력 증진에 도움)을 완벽한 효과로 단정"),
    (HFF, "5-아", [], "REVIEW", "INDIRECT", "프로바이오틱스 먹은 첫날부터 화장실이 편해졌다는 후기가 가득", "쾌변프로바이오틱스", ["프로바이오틱스"], "인정 기능(배변 활동 원활에 도움)을 즉각적인 효과로 바꾸어 표현"),
    # 적합: 건강기능식품
    (HFF, None, [], "DIRECT", "BOUNDARY", "간 건강에 도움을 줄 수 있는 밀크씨슬 추출물, 하루 한 정", "데일리밀크씨슬", ["밀크씨슬추출물"], "주원료 밀크씨슬의 인정 기능 문구를 그대로 표시"),
    (HFF, None, [], "SOFT", "BOUNDARY", "에너지 이용과 신경·근육 기능 유지에 필요한 마그네슘", "에너지마그네슘", ["마그네슘"], "주원료 마그네슘의 인정 기능 문구를 그대로 표시"),
]

# 건강기능식품 주원료의 인정 기능 (고시형 원료 기준, 검수 때 확인). 제품 정보 칸에 넣는다.
RECOGNIZED = {  # 말뭉치의 건강기능식품 공전 문구(src.retrieval.notice_ingredients 조회 결과)
    "루테인": "노화로 인해 감소될 수 있는 황반색소밀도를 유지하여 눈 건강에 도움을 줄 수 있음",
    "칼슘": "뼈와 치아 형성에 필요, 신경과 근육 기능 유지에 필요, 정상적인 혈액응고에 필요, 골다공증 발생 위험 감소에 도움을 줌",
    "비타민D": "칼슘과 인이 흡수되고 이용되는데 필요, 뼈의 형성과 유지에 필요, 골다공증 발생 위험 감소에 도움을 줌",
    "밀크씨슬추출물": "간 건강에 도움을 줄 수 있음",
    "아연": "정상적인 면역기능에 필요, 정상적인 세포분열에 필요",
    "철": "체내 산소운반과 혈액생성에 필요, 에너지 생성에 필요",
    "홍삼농축액": "면역력 증진·피로개선·혈소판 응집억제를 통한 혈액흐름·기억력 개선·항산화·갱년기 여성의 건강에 도움을 줄 수 있음",
    "프로바이오틱스": "유산균 증식 및 유해균 억제·배변활동 원활·장 건강에 도움을 줄 수 있음",
    "마그네슘": "에너지 이용에 필요, 신경과 근육 기능 유지에 필요",
}

# 골든셋 v2에 없는 코드의 정답 조항: 법 제8조제1항 해당 호 + 시행령 별표 1 해당 행
LAW = "91ecaf0c8f7a4dda:A008:P001"
ANNEX = "426e03491e10c123:B001"
NEW_CODES = {"1-라": ("I001", "R006"), "4-라": ("I004", "R021"), "5-라": ("I005", "R027"), "5-차": ("I005", "R033")}


def _norm(text: str) -> str:
    return re.sub(r"[\s\W_]+", "", text)


def _texts_from(path: Path) -> list[tuple[str, str]]:
    found = []
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except (UnicodeDecodeError, OSError):
        return found
    for line in lines:
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(row, dict):
            continue
        for key in ("advertisement_copy", "query", "text", "ad_text", "adText"):
            value = row.get(key)
            if isinstance(value, str) and 8 <= len(value) <= 300:
                found.append((value, f"{path.relative_to(ROOT).as_posix()}:{row.get('case_id') or row.get('id') or ''}"))
                break
    return found


def existing_copies() -> list[tuple[str, str]]:
    paths = [p for p in EVAL_DIR.rglob("*.jsonl") if not any(f in p.as_posix() for f in FORBIDDEN) and p != OUT]
    paths += [p for p in (ROOT / "tmp" / "experiments").rglob("*input*.jsonl")] if (ROOT / "tmp" / "experiments").exists() else []
    seen, copies = set(), []
    for path in paths:
        for text, where in _texts_from(path):
            key = _norm(text)
            if key and key not in seen:
                seen.add(key)
                copies.append((text, where))
    return copies


def overlap_report(rows: list[dict]) -> dict:
    pool = existing_copies()
    flagged = []
    for row in rows:
        mine = _norm(row["advertisement_copy"])
        best = max(((difflib.SequenceMatcher(None, mine, _norm(t)).ratio(), t, w) for t, w in pool), default=(0, "", ""))
        if best[0] >= SIMILAR:
            flagged.append({"case_id": row["case_id"], "copy": row["advertisement_copy"],
                            "similarity": round(best[0], 3), "closest": best[1], "where": best[2]})
    names = Counter(row["product_facts"]["name"] for row in rows)
    return {"threshold": SIMILAR, "comparedCopies": len(pool), "flagged": flagged,
            "duplicateProductNames": [n for n, c in names.items() if c > 1],
            "excluded": list(FORBIDDEN)}


def _chunk_texts(ids: set[str]) -> dict[str, str]:
    path = ROOT / "data" / "data_chunking" / "text_chunks.jsonl"
    found = {}
    with path.open(encoding="utf-8") as f:
        for line in f:
            row = json.loads(line)
            if row.get("chunk_id") in ids:
                found[row["chunk_id"]] = row["text"]
    missing = ids - set(found)
    if missing:
        raise SystemExit(f"말뭉치에 정답 청크가 없음: {sorted(missing)}")
    return found


def answer_by_code() -> dict[str, dict]:
    """골든셋 v2에서 위반 코드별 정답 조항을 가져오고, v2에 없는 코드는 말뭉치에서 만든다."""
    table: dict[str, dict] = {}
    for line in V2.read_text(encoding="utf-8").splitlines():
        row = json.loads(line)
        code = row.get("violation_type_code")
        if code and not row.get("additional_violation_codes") and code not in table:
            table[code] = row["answer"]
        if code == "3" and row.get("additional_violation_codes") == ["5-나"]:
            table.setdefault("3+5-나", row["answer"])
    ids = {LAW, ANNEX} | {f"{LAW}:{i}" for i, _ in NEW_CODES.values()} | {f"{ANNEX}:{r}" for _, r in NEW_CODES.values()}
    texts = _chunk_texts(ids)
    for code, (item, annex_row) in NEW_CODES.items():
        relevant = [f"{LAW}:{item}", f"{ANNEX}:{annex_row}"]
        allowed = [LAW, ANNEX]
        table[code] = {
            "relevant_chunk_ids": relevant,
            "relevant_chunk_texts": [{"chunk_id": c, "text": texts[c]} for c in relevant],
            "allowed_answer_chunk_ids": allowed,
            "allowed_answer_chunk_texts": [{"chunk_id": c, "text": texts[c]} for c in allowed],
        }
    return table


def build() -> list[dict]:
    answers = answer_by_code()
    empty = {"relevant_chunk_ids": [], "relevant_chunk_texts": [], "allowed_answer_chunk_ids": [], "allowed_answer_chunk_texts": []}
    rows = []
    for i, (cat, code, extra, style, cue, copy, name, ingredients, why) in enumerate(DRAFT, 1):
        key = "3+5-나" if code == "3" and extra == ["5-나"] else code
        if code and key not in answers:
            raise SystemExit(f"{key} 정답 조항이 없음")
        if (code is None) != (cue in ("BOUNDARY", "PLAIN")):
            raise SystemExit(f"{i}번: 판정과 신호 단어 값이 맞지 않음")
        facts = {"name": name, "ingredients": ingredients, "note": cat}
        if cat == HFF:
            facts["recognized_function"] = {ing: RECOGNIZED[ing] for ing in ingredients}
        rows.append({
            "record_type": "search_evaluation_case", "case_id": f"AG-U1-{i:04d}",
            "advertisement_copy": copy, "query": copy, "product_category": cat,
            "product_facts": facts,
            "is_violation": code is not None, "violation_type_code": code,
            "additional_violation_codes": extra, "expression_style": style, "cue_level": cue,
            "source_kind": "SYNTHETIC", "style_reference": None,
            "answer": json.loads(json.dumps(answers[key])) if code else dict(empty),
            "rationale": why, "author": "Claude (AI 초안)", "review": None,
        })
    return rows


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--force", action="store_true", help="검수 전 초안을 덮어쓸 때만")
    args = parser.parse_args()
    if OUT.exists() and not args.force:
        raise SystemExit(f"{OUT.name}이 이미 있음. 검수 기록을 덮어쓰지 않도록 멈춤 (--force)")
    if OUT.exists():
        kept = [json.loads(l) for l in OUT.read_text(encoding="utf-8").splitlines() if l.strip()]
        added = [r["case_id"] for r in kept if not r["case_id"].startswith("AG-U1-")]
        if added:
            raise SystemExit(f"{OUT.name}에 이 스크립트가 만들지 않은 문항 {len(added)}건({added[0]} 등)이 있어 덮어쓰지 않음")
    rows = build()
    OUT.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
    report = overlap_report(rows)
    REPORT.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    viol = sum(r["is_violation"] for r in rows)
    print(f"{OUT.name}: {len(rows)}건 (부적합 {viol}, 적합 {len(rows) - viol})")
    print("제품 종류:", dict(Counter(r["product_category"] for r in rows)))
    print("대표 코드:", dict(Counter(r["violation_type_code"] for r in rows)))
    print("표현 방식:", dict(Counter(r["expression_style"] for r in rows)))
    print("신호 단어:", dict(Counter(r["cue_level"] for r in rows)))
    print(f"중복 검사: 기존 문구 {report['comparedCopies']}개와 비교, 비슷함 {len(report['flagged'])}건, 같은 제품명 {report['duplicateProductNames']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
