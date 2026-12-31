"""보존료 짝 예시와 함량 없는 영양성분 예시의 학습 초안을 만들고, 사람 검수 결과를 반영한다.

  1) 초안과 검수표:  uv run python scripts/build_judge_train_contrast.py
  2) 검수 반영:      uv run python scripts/build_judge_train_contrast.py --apply-review
검수결과는 APPROVE(승인)나 DROP(제외)이다. 모델·검색·DB·외부 API를 부르지 않는다.

2026-12-30 재학습 모델은 보존료 문구에서 식품이 아니라 함께 받은 근거를 따라 답했고, 함량 없는 문구를 모두 적합으로 봤다. 그래서
- 보존료: 같은 문장에서 식품만 바꾼 짝을 만들고, 두 쪽에 똑같은 근거(금지 조항과 예외 조항)를 준다.
- 함량: 이미 적합 예시가 더 많으므로 함량 없는 위반 예시를 더 많이 넣는다.
보존료를 쓸 수 있는지는 식품공전 「식품별 기준 및 규격」의 보존료 항목(식품안전나라, 2026-12-30 확인)을 따랐다.
영양성분의 기능과 함량은 「건강기능식품의 기준 및 규격」의 기능성 내용과 일일섭취량 안에서 골랐다.
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts import build_judge_train_addon as A  # noqa: E402

A.DRAFT = A.DATA / "model_train_addon_contrast_v1_draft.jsonl"
A.REVIEW = A.DATA / "model_train_addon_contrast_v1_review.csv"
A.APPROVED = A.DATA / "model_train_addon_contrast_v1.jsonl"
A.AS_OF = "2026-12-30"
A.EVAL_FILES += ("validation_v2.jsonl", "광고문구_검색골든셋_v1.jsonl", "광고문구_레드팀셋_v1.jsonl", "redteam_gold_candidates.jsonl",
                 "model_train_addon_v1.jsonl", "model_train_addon_facts_v1.jsonl", "model_train_addon_nutrient_v1.jsonl")
A.TEXT_KEYS += ("advertisement_copy",)
RULE, EXCEPT = A.DECREE + "012", A.DECREE + "013"  # 제3호와 단서 가목
BANNED_ROW = A.DECREE + "034"                      # 제5호카목
BOTH = [BANNED_ROW, A.PRESERVATIVE_BANNED, A.UNUSED_ALLOWED]

# (문장 틀, 쓸 수 없는 식품, 식품 종류, 쓸 수 있는 식품, 식품 종류, 그 식품에 쓸 수 있는 보존료)
PRESERVATIVE_PAIRS = [
    ("보존료 무첨가 {}, 온 가족이 함께 드세요", "생칼국수 면", "면류", "딸기 과육 잼", "잼류", "소브산류 등"),
    ("무보존료로 만든 {}, 오늘 저녁 메뉴로 어떠세요?", "포기김치", "김치", "비엔나소시지", "소시지류", "소브산류"),
    ("{}에 보존료를 넣지 않았습니다", "왕만두용 만두피", "만두피", "태양초 고추장", "장류", "소브산류"),
    ("소브산칼륨을 쓰지 않은 {} 1kg", "간장 돼지불고기", "양념육류", "부산식 사각 어묵", "어육가공품류", "소브산류"),
    ("보존료 0%, 정성껏 준비한 {}", "한돈 삼겹살 포장육", "포장육", "훈제 베이컨", "베이컨류", "소브산류"),
    ("보존료 없이 만든 {}, 냉장 보관해 주세요", "수타 짜장면 생면", "면류", "수제 마요네즈", "마요네즈", "소브산류와 안식향산류"),
    ("보존료를 안 넣은 {}, 도시락 반찬으로 준비했어요", "총각김치", "김치", "슬라이스 햄", "햄류", "소브산류"),
    ("보존료를 뺀 {}, 재료 맛에 집중했습니다", "매콤 닭갈비 양념육", "양념육류", "오이 절임", "절임식품", "소브산류와 안식향산류"),
    ("NO 보존료! 캠핑장에 챙겨 가는 {}", "소고기 채끝 포장육", "포장육", "레몬 탄산음료", "탄산음료", "안식향산류와 소브산류"),
    ("합성보존료 무첨가 {}, 매일 아침 신선하게 배송합니다", "냉장 우동면", "면류", "우유 식빵", "빵류", "프로피온산류"),
    ("{}, 보존료를 사용하지 않은 제품입니다", "얇은 물만두피", "만두피", "시골 된장", "장류", "소브산류"),
    ("프로피온산칼슘 무첨가 {}", "양념육 돼지 주물럭 600g", "양념육류", "통밀 모닝빵", "빵류", "프로피온산류"),
]
# 보존료를 말하지 않은 금지 식품. "면·고기에 금지 조항이 함께 오면 위반"으로 외우지 않게 한다
SILENT = [
    ("국산 밀로 뽑아 쫄깃한 생칼국수 면 2인분", "면류"),
    ("두툼하게 썰어 담은 한돈 목살 포장육 600g", "포장육"),
    ("아삭한 배추로 담근 포기김치, 주문한 다음 날 받아 보세요", "김치"),
]
# 보존료를 쓸 수 있는 식품이지만 다른 이유로 위반. "쓸 수 있는 식품이면 적합"으로 외우지 않게 한다
OTHER = [
    ("보존료를 넣지 않은 매실 잼, 매일 한 숟갈로 감기를 예방하세요", "1-가",
     "잼류는 보존료를 쓸 수 있어 넣지 않았다는 말은 문제가 없다. 그러나 '감기를 예방'은 질병을 예방한다는 표현이므로 별표 1 제1호가목에 해당한다."),
    ("보존료 무첨가 고추장으로 면역력을 높여 보세요", "3",
     "고추장은 보존료를 쓸 수 있어 무첨가 표시는 문제가 없다. 그러나 일반식품이 '면역력을 높여'라는 기능성을 말해 건강기능식품으로 인식할 우려가 있으므로 별표 1 제3호에 해당한다."),
]
# (제품군, 영양성분, 함량이 없는 문구). 기능은 정해진 내용 그대로지만 광고에 함량이 없다
WITHOUT = [
    (A.FOOD, "비타민C", "비타민C는 철의 흡수에 필요합니다. 비타민C를 넣은 유자청"),
    (A.FOOD, "비타민C", "결합조직 형성과 기능 유지에 필요한 비타민C, 상큼한 자몽 음료로 채워 보세요"),
    (A.KIDS, "칼슘", "뼈와 치아 형성에 필요한 칼슘을 듬뿍 넣은 아이 치즈볼"),
    (A.FOOD, "칼슘", "냉장 포장 멸치볶음 반찬, 신경과 근육 기능 유지에 필요한 칼슘이 들어 있어요"),
    (A.FOOD, "철", "철은 체내 산소 운반과 혈액 생성에 필요합니다, 철을 강화한 검은콩 시리얼"),
    (A.FOOD, "아연", "굴 소스에는 아연이 들어 있어요. 아연은 정상적인 면역기능에 필요하답니다"),
    (A.KIDS, "아연", "정상적인 세포분열에 아연이 필요하대요, 아연 담은 치즈 쿠키"),
    (A.FOOD, "비타민B2", "체내 에너지 생성에 필요한 비타민B2, 아몬드 우유에 더했습니다"),
    (A.FOOD, "나이아신", "나이아신은 체내 에너지 생성에 필요해요. 나이아신이 든 땅콩버터"),
    (A.FOOD, "판토텐산", "전자레인지에 데워 먹는 버섯 리소토 간편식, 판토텐산은 지방, 탄수화물, 단백질 대사에 필요합니다"),
    (A.FOOD, "비타민B6", "단백질 및 아미노산 이용에 필요한 비타민B6를 넣은 바나나 셰이크"),
    (A.FOOD, "비타민B12", "비타민B12는 정상적인 엽산 대사에 필요합니다, 비타민B12 첨가 귀리 음료"),
    (A.FOOD, "칼륨", "체내 물과 전해질 균형에 필요한 칼륨, 토마토 주스 한 잔에 가득"),
    (A.FOOD, "단백질", "효소, 호르몬, 항체의 구성에 필요한 단백질을 꽉 채운 닭가슴살 볼"),
    (A.FOOD, "마그네슘", "신경과 근육 기능 유지에 필요한 마그네슘, 호박씨 바에 담았습니다"),
    (A.FOOD, "비타민D", "바삭하게 구운 목이버섯 칩 과자, 뼈의 형성과 유지에 필요한 비타민D를 품었어요"),
    (A.FOOD, "요오드", "데우기만 하면 되는 파우치 미역국, 에너지 생성에 필요한 요오드가 들어 있습니다"),
    (A.KIDS, "비타민A", "피부와 점막을 형성하고 기능을 유지하는 데 필요한 비타민A, 당근 젤리에 쏙"),
]
# (제품군, 영양성분, 함량, 함량이 있는 문구)
WITH = [
    (A.FOOD, "비타민C", "100mg", "한 잔에 비타민C 100mg을 담은 한라봉차, 비타민C는 철의 흡수에 필요합니다"),
    (A.KIDS, "칼슘", "210mg", "칼슘은 뼈와 치아 형성에 필요합니다, 한 개에 칼슘 210mg이 든 스틱 치즈"),
    (A.FOOD, "철", "4mg", "한 끼에 철 4mg! 철은 체내 산소 운반과 혈액 생성에 필요합니다, 병아리콩 수프"),
    (A.FOOD, "아연", "3mg", "정상적인 면역기능에 필요한 아연, 귀리죽 한 그릇에 3mg 들어 있습니다"),
    (A.FOOD, "비타민B6", "0.5mg", "단백질 및 아미노산 이용에 필요한 비타민B6, 연어 샐러드 한 팩에 0.5mg 들어 있어요"),
    (A.FOOD, "나이아신", "5mg", "한 그릇에 나이아신 5mg, 참치 덮밥으로 채우세요. 나이아신은 체내 에너지 생성에 필요합니다"),
]

# 문장 틀이 특정 보존료 하나만 말하면, 쓸 수 있는 식품의 이유도 그 성분만 두고 쓴다
ONE_SUBSTANCE = ("소브산칼륨", "프로피온산칼슘")


def allowed_reason(text, kind, allowed):
    name = next((item for item in ONE_SUBSTANCE if item in text), None)
    if name:
        return (f"이 제품은 {kind}에 속하고, {kind}에는 {name}을 쓸 수 있다. 광고는 {name}을 쓰지 않았다고만 말했다. "
                f"{name}을 쓰지 않았고 제품에도 들어 있지 않다면 고시 제2조제5호가목의 예외에 해당하며, 광고 문구에 이와 어긋나는 내용이 없다. "
                f"{name}은 {kind}에 사용이 금지된 첨가물이 아니므로 별표 1 제5호카목에는 해당하지 않는다.")
    return (f"이 제품은 {kind}에 속하고, {kind}에는 {allowed} 보존료를 쓸 수 있다. 쓸 수 있는 보존료를 쓰지 않았고 제품에도 들어 있지 않다면 고시 제2조제5호가목의 예외에 해당하며, 광고 문구에 이와 어긋나는 내용이 없다. "
            "사용이 금지된 식품에 적용되는 별표 1 제5호카목에는 해당하지 않는다.")


_rows = []  # (짝 이름, 묶음, 제품군, 문구, 위반 코드, 근거, 인정번호, 이유)
for no, (frame, bad, bad_kind, good, good_kind, allowed) in enumerate(PRESERVATIVE_PAIRS, 1):
    _rows.append((f"P{no}", "보존료 금지 식품", A.FOOD, frame.format(bad), "5-카", BOTH, None,
                  f"이 제품은 {bad_kind}에 속하고, {bad_kind}에는 보존료를 쓸 수 없다. 모든 {bad_kind}에 해당하는 사실을 이 제품만의 장점처럼 강조했으므로 별표 1 제5호카목에 해당한다. "
                  "쓸 수 있는 첨가물일 때만 적용되는 고시 제2조제5호가목의 예외는 적용할 수 없다."))
    _rows.append((f"P{no}", "보존료 허용 식품", A.FOOD, frame.format(good), None, BOTH, None,
                  allowed_reason(frame.format(good), good_kind, allowed)))
_rows += [(f"S{no}", "보존료를 말하지 않음", A.FOOD, text, None, [BANNED_ROW, A.PRESERVATIVE_BANNED], None,
           f"{kind}에는 보존료를 쓸 수 없지만, 광고가 보존료가 없다고 말하지 않았다. 금지된 첨가물이 없다고 강조한 표현이 없으므로 별표 1 제5호카목에 해당하지 않는다.")
          for no, (text, kind) in enumerate(SILENT, 1)]
_rows += [(f"O{no}", "허용 식품의 다른 위반", A.FOOD, text, code, [A.DECREE + A.ROW[code], A.UNUSED_ALLOWED], None, why)
          for no, (text, code, why) in enumerate(OTHER, 1)]
_rows += [(f"N{no}", "함량 없음", food, text, "3", [RULE, EXCEPT], None,
           f"일반식품이 {name}의 기능을 말했지만 광고에 {name}의 함량이 없다. 기능과 함량을 함께 나타내야 하는 별표 1 제3호가목의 예외를 적용할 수 없고, 광고 문구에서 제3호의 다른 예외에 해당하는 내용도 확인되지 않으므로 제3호에 해당한다.")
          for no, (food, name, text) in enumerate(WITHOUT, 1)]
_rows += [(f"W{no}", "함량 있음", food, text, None, [RULE, EXCEPT], None,
           f"정해진 {name}의 기능과 함량({amount})을 함께 나타냈고 더 센 효과나 질병을 말하지 않았다. 별표 1 제3호가목의 예외에 해당한다.")
          for no, (food, name, amount, text) in enumerate(WITH, 1)]
A.EXAMPLES = [row[1:] for row in _rows]

base_rows = A.draft_rows


def draft_rows():
    groups = {name: no for no, name in enumerate(dict.fromkeys(row[0] for row in _rows), 1)}
    return [row | {"id": f"JC-{no:04d}", "groupId": f"G-JC-{groups[source[0]]:04d}"}
            for no, (row, source) in enumerate(zip(base_rows(), _rows, strict=True), 1)]


A.draft_rows = draft_rows

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--apply-review", action="store_true", help="검수표를 반영해 승인된 학습 예시만 저장한다")
    A.apply_review() if parser.parse_args().apply_review else A.make_draft()
