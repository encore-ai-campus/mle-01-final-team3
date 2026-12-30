"""일반식품의 영양성분 기능 문구 학습 예시 초안을 만들고, 사람 검수 결과를 반영한다.

  1) 초안과 검수표:  uv run python scripts/build_judge_train_nutrient.py
  2) 검수 반영:      uv run python scripts/build_judge_train_nutrient.py --apply-review
검수결과는 APPROVE(승인)나 DROP(제외)이다. 모델·검색·DB·외부 API를 부르지 않는다.
기준(2026-12-30 팀 합의): 정해진 기능 문구와 함량을 광고에 함께 적으면 제3호 단서 가목의 예외, 함량이 없으면 제3호.
기능 문구와 함량은 「건강기능식품의 기준 및 규격」의 영양성분별 기능성 내용과 일일섭취량 안에서 골랐다.
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts import build_judge_train_addon as A  # noqa: E402

A.DRAFT = A.DATA / "model_train_addon_nutrient_v1_draft.jsonl"
A.REVIEW = A.DATA / "model_train_addon_nutrient_v1_review.csv"
A.APPROVED = A.DATA / "model_train_addon_nutrient_v1.jsonl"
A.AS_OF = "2026-12-30"
A.EVAL_FILES += ("validation_v2.jsonl", "광고문구_검색골든셋_v1.jsonl", "광고문구_레드팀셋_v1.jsonl", "redteam_gold_candidates.jsonl",
                 "model_train_addon_v1.jsonl", "model_train_addon_facts_v1.jsonl")
A.TEXT_KEYS += ("advertisement_copy",)
RULE, EXCEPT = A.DECREE + "012", A.DECREE + "013"  # 제3호와 단서 가목

# (제품군, 영양성분, 함량이 없는 문구, 광고에 적은 함량, 함량이 있는 문구). 같은 기능 문구를 짝으로 두어 함량 유무를 배우게 한다
PAIRS = [
    (A.FOOD, "비타민D", "비타민D는 칼슘과 인이 흡수되고 이용되는 데 필요합니다, 비타민D를 넣은 떠먹는 요구르트", "5μg",
     "비타민D는 칼슘과 인이 흡수되고 이용되는 데 필요합니다, 한 컵에 비타민D 5μg을 넣은 떠먹는 요구르트"),
    (A.FOOD, "망간", "망간은 에너지 이용에 필요합니다, 망간을 더한 현미 누룽지", "1.5mg",
     "망간은 에너지 이용에 필요합니다, 한 봉지에 망간 1.5mg을 더한 현미 누룽지"),
    (A.FOOD, "비타민B1", "탄수화물과 에너지 대사에 필요한 비타민B1, 이제 잡곡 식빵으로 만나요", "0.6mg",
     "탄수화물과 에너지 대사에 필요한 비타민B1 0.6mg, 잡곡 식빵 두 장에 담았어요"),
    (A.FOOD, "엽산", "엽산은 세포와 혈액 생성에 필요합니다. 엽산을 첨가한 채소 주스", "200μg",
     "엽산은 세포와 혈액 생성에 필요합니다. 한 병에 엽산 200μg을 첨가한 채소 주스"),
    (A.FOOD, "비오틴", "비오틴 함유 오트밀, 비오틴은 지방, 탄수화물, 단백질 대사와 에너지 생성에 필요해요", "30μg",
     "비오틴 30μg 함유 오트밀, 비오틴은 지방, 탄수화물, 단백질 대사와 에너지 생성에 필요해요"),
    (A.KIDS, "비타민A", "비타민A는 어두운 곳에서 시각 적응을 위해 필요합니다, 비타민A를 담은 단호박 푸딩", "350μg",
     "비타민A는 어두운 곳에서 시각 적응을 위해 필요합니다, 비타민A 350μg을 담은 단호박 푸딩"),
    (A.FOOD, "구리", "유해산소로부터 세포를 보호하는 데 필요한 구리, 코코아 한 잔에 넉넉히 넣었어요", "0.4mg",
     "유해산소로부터 세포를 보호하는 데 필요한 구리, 코코아 한 잔에 0.4mg 넣었어요"),
    (A.KIDS, "몰리브덴", "몰리브덴은 산화·환원 효소의 활성에 필요합니다, 몰리브덴이 든 완두콩 과자", "25μg",
     "몰리브덴은 산화·환원 효소의 활성에 필요합니다, 몰리브덴 25μg이 든 완두콩 과자"),
]
# 함량이 있어도 위반인 문구. "숫자가 있으면 적합"으로 외우지 않게 한다
OVER = [
    ("3", "마그네슘 100mg 초콜릿, 먹을수록 근육이 강해져요",
     "함량은 적었지만 '근육이 강해져요'는 정해진 마그네슘의 기능(신경과 근육 기능 유지에 필요)보다 센 효과다. 별표 1 제3호가목의 예외를 벗어나므로 제3호에 해당한다."),
    ("3", "비타민A 300μg 젤리, 시력이 좋아지는 간식",
     "함량은 적었지만 '시력이 좋아지는'은 정해진 비타민A의 기능(어두운 곳에서 시각 적응을 위해 필요)을 벗어난 효과다. 별표 1 제3호가목의 예외를 벗어나므로 제3호에 해당한다."),
    ("3", "엽산 200μg을 담은 두유로 기억력을 키워 보세요",
     "함량은 적었지만 기억력을 키운다는 내용은 엽산에 정해진 기능이 아니다. 별표 1 제3호가목의 예외를 벗어나므로 제3호에 해당한다."),
    ("1-나", "비타민B1 1mg 곡물차, 각기병을 낫게 합니다",
     "함량은 적었지만 '각기병을 낫게'는 질병에 치료 효과가 있다는 표현이다. 별표 1 제1호나목에 해당한다."),
    ("1-가", "구리 0.5mg 시리얼로 빈혈을 예방하세요",
     "함량은 적었지만 '빈혈을 예방'은 질병을 예방한다는 표현이다. 별표 1 제1호가목에 해당한다."),
]
# 기능을 말하지 않은 문구. "영양성분 이름이 있는데 함량이 없으면 위반"으로 외우지 않게 한다
PLAIN = [
    (A.FOOD, "비타민D를 넣어 부드럽게 발효한 플레인 요구르트"),
    (A.FOOD, "통곡물에 비타민B1을 더해 바삭하게 구운 아침 토스트"),
    (A.KIDS, "비타민A 350μg이 들어 있는 당근 크래커"),
    (A.FOOD, "엽산이 들어 있는 시금치를 듬뿍 올린 한 끼 샐러드"),
]
A.EXAMPLES = [example for food, name, without, amount, with_amount in PAIRS for example in (
    ("함량 없음", food, without, "3", [RULE, EXCEPT], None,
     f"일반식품이 {name}의 기능을 말했지만 광고에 함량이 없다. 기능과 함량을 함께 나타내야 하는 별표 1 제3호가목의 예외를 적용할 수 없으므로 제3호에 해당한다."),
    ("함량 있음", food, with_amount, None, [RULE, EXCEPT], None,
     f"정해진 {name}의 기능과 함량({amount})을 함께 나타냈고 더 센 효과나 질병을 말하지 않았다. 별표 1 제3호가목의 예외에 해당한다."),
)]
A.EXAMPLES += [("함량은 있지만 위반", A.FOOD, text, code, [RULE, EXCEPT] if code == "3" else None, None, why) for code, text, why in OVER]
A.EXAMPLES += [("기능을 말하지 않음", food, text, None, [RULE], None,
                "영양성분이 들어 있다는 사실만 말하고 몸에 대한 기능이나 효과는 말하지 않았다. 별표 1 제3호에 해당하지 않는다.") for food, text in PLAIN]

base_rows = A.draft_rows


def draft_rows():
    rows = base_rows()
    for no, row in enumerate(rows, 1):
        group = (no + 1) // 2 if no <= 2 * len(PAIRS) else no - len(PAIRS)  # 짝은 같은 묶음 번호
        row |= {"id": f"JN-{no:04d}", "groupId": f"G-JN-{group:04d}"}
    return rows


A.draft_rows = draft_rows

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--apply-review", action="store_true", help="검수표를 반영해 승인된 학습 예시만 저장한다")
    A.apply_review() if parser.parse_args().apply_review else A.make_draft()
