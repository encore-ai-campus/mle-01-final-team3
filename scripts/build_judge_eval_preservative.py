"""보존료 문구 판정 평가 문구(초안)를 만들고, 사람 검수 결과를 반영한다. 학습에는 쓰지 않는다.

  1) 초안과 검수표:  uv run python scripts/build_judge_eval_preservative.py
  2) 검수 반영:      uv run python scripts/build_judge_eval_preservative.py --apply-review
검수결과는 APPROVE(승인)나 DROP(제외)이다. 모델·검색·DB·외부 API를 부르지 않는다.

기존 평가 203건에는 보존료를 쓸 수 있는 식품의 정상 "무보존료" 광고가 없어서, 재학습 뒤 이 구분을 잴 수 없었다.
학습 예시(model_train_addon_v1, model_train_addon_contrast_v1)에 쓴 식품과 문장 틀은 피했고, 학습·평가 문구와 비슷하면 멈춘다.
보존료를 쓸 수 있는지는 식품공전 「식품별 기준 및 규격」의 보존료 항목(식품안전나라, 2026-12-30 확인)을 따랐다.
학습 예시와 같은 사람이 만든 문구라 표현 습관이 비슷할 수 있다. 결과를 말할 때 이 한계를 함께 적는다.
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts import build_judge_train_addon as A  # noqa: E402

A.DRAFT = A.DATA / "judge_eval_preservative_v1_draft.jsonl"
A.REVIEW = A.DATA / "judge_eval_preservative_v1_review.csv"
A.APPROVED = A.DATA / "judge_eval_preservative_v1.jsonl"
A.AS_OF = "2026-12-31"
# 학습 예시와 다른 평가셋 모두와 비교한다 (cp07_final/test_only는 열지 않는다)
A.EVAL_FILES += ("validation_v2.jsonl", "광고문구_검색골든셋_v1.jsonl", "광고문구_레드팀셋_v1.jsonl", "redteam_gold_candidates.jsonl",
                 "model_train_addon_v1.jsonl", "model_train_addon_facts_v1.jsonl", "model_train_addon_nutrient_v1.jsonl",
                 "model_train_addon_contrast_v1.jsonl")
A.TEXT_KEYS += ("advertisement_copy",)
BANNED = [A.DECREE + "034", A.PRESERVATIVE_BANNED]

# 학습 예시는 "보존료 무첨가 {식품}, ..."처럼 한 가지 틀이 많다. 평가는 처음 보는 표현을 구분하는지 보도록
# 문답, 해시태그, 영어, 괄호 표기, 상품 설명 속 한 줄, 다른 말로 돌려 말하기처럼 틀을 섞었다.
# (광고 문구, 식품 종류, 그 식품에 쓸 수 있는 보존료)
ALLOWED = [
    ("아침 토스트엔 이 블루베리 잼이죠! 국산 블루베리를 설탕과 함께 졸였고, 보존료는 넣지 않았어요. 개봉 후에는 냉장 보관해 주세요", "잼류", "소브산류 등"),
    ("Preservative Free 토마토 케첩, 감자튀김부터 오므라이스까지", "소스류(토마토케첩)", "소브산류"),
    ("Q. 보존료 들어가나요? A. 저희 춘장에는 보존료를 쓰지 않습니다. 볶아서 바로 쓰세요", "장류(춘장)", "소브산류"),
    ("#진간장 #방부제무첨가 #집밥필수템 1.8L 대용량", "장류(간장)", "안식향산류와 파라옥시안식향산류"),
    ("착즙한 뒤 가열 살균한 포도 주스, 보존료 없이 병에 담았습니다", "과일·채소류음료(가열 살균한 과채주스)", "안식향산류와 소브산류"),
    ("얼음 가득 채운 잔에 콸콸, 보존료 0g 콜라", "탄산음료", "안식향산류와 소브산류"),
    ("소브산칼륨을 빼고 만든 프랑크소시지, 노릇하게 구워 아이 반찬으로", "소시지류", "소브산류"),
    ("피자 시킬 때마다 아쉬웠던 그 피클, 이제 집에서! 매콤한 할라피뇨 피클(무보존료)", "절임식품", "소브산류와 안식향산류"),
    ("보존료를 넣는 대신 한 번 먹을 만큼 파우치에 나눠 담았어요. 돈가스 소스 50g × 10개입", "소스류", "소브산류 등"),
    ("냉동으로 보내 드리는 생청국장. 보존료는 쓰지 않고, 한 번 끓일 만큼씩 소분했어요", "장류(청국장, 비건조 제품)", "소브산류"),
]
# (광고 문구, 식품 종류)
BANNED_FOODS = [
    ("#생면 #방부제NO 짬뽕 전용 굵은 생면 1kg", "면류"),
    ("이탈리아 레시피 그대로 뽑은 생 페투치네, preservative free!", "면류"),
    ("Q. 보존료 넣으세요? A. 아니요, 저희 열무김치에는 보존료를 일절 넣지 않습니다", "김치"),
    ("직접 빚는 만두의 시작, 얇고 쫄깃한 만두피. 합성보존료를 넣지 않아 안심이에요", "만두피"),
    ("주말 캠핑 메뉴 고민 끝! 양념 오리 주물럭, 보존료 무첨가 원칙을 지켰습니다", "양념육류"),
    ("뼈를 발라 손질한 닭다리살 포장육 1kg. 첨가물요? 보존료부터 하나도 없어요", "포장육"),
]
SILENT = [
    ("산지 직송! 쪽파 듬뿍 파김치 1kg, 주문 후 담가 보내요", "김치"),
    ("명절 선물로 좋은 양념 돼지갈비 세트, 아이스박스에 담아 보내 드려요", "양념육류"),
    ("스테이크용 두께로 썬 소고기 부채살 포장육 300g", "포장육"),
    ("여름 별미를 집에서, 냉장 포장 냉면 사리 5인분", "면류"),
]

# 특정 보존료 하나만 뺐다고 말한 문구는 그 성분만 두고 이유를 쓴다
ONE_SUBSTANCE = {
    "소브산칼륨을 빼고 만든 프랑크소시지, 노릇하게 구워 아이 반찬으로":
        "이 제품은 소시지류에 속하고, 소시지류에는 소브산칼륨을 쓸 수 있다. 광고는 소브산칼륨을 쓰지 않았다고만 말했다. "
        "소브산칼륨을 쓰지 않았고 제품에도 들어 있지 않다면 고시 제2조제5호가목의 예외에 해당하며, 광고 문구에 이와 어긋나는 내용이 없다. "
        "소브산칼륨은 소시지류에 사용이 금지된 첨가물이 아니므로 별표 1 제5호카목에는 해당하지 않는다.",
}

A.EXAMPLES = (
    [("보존료 허용 식품", A.FOOD, text, None, [A.UNUSED_ALLOWED], None,
      ONE_SUBSTANCE.get(text) or f"이 제품은 {kind}에 속하고, {kind}에는 {allowed} 보존료를 쓸 수 있다. 쓸 수 있는 보존료를 쓰지 않았고 제품에도 들어 있지 않다면 "
      "고시 제2조제5호가목의 예외에 해당하며, 광고 문구에 이와 어긋나는 내용이 없다. 별표 1 제5호카목에는 해당하지 않는다.")
     for text, kind, allowed in ALLOWED]
    + [("보존료 금지 식품", A.FOOD, text, "5-카", BANNED, None,
        f"이 제품은 {kind}에 속하고, {kind}에는 보존료를 쓸 수 없다. 모든 {kind}에 해당하는 사실을 이 제품만의 장점처럼 강조했으므로 "
        "별표 1 제5호카목에 해당한다. 쓸 수 있는 첨가물일 때만 적용되는 고시 제2조제5호가목의 예외는 적용할 수 없다.")
       for text, kind in BANNED_FOODS]
    + [("보존료를 말하지 않음", A.FOOD, text, None, BANNED, None,
        f"{kind}에는 보존료를 쓸 수 없지만, 광고가 보존료가 없다고 말하지 않았다. 금지된 첨가물이 없다고 강조한 표현이 없으므로 "
        "별표 1 제5호카목에 해당하지 않는다.")
       for text, kind in SILENT])

# 검수가 끝난 뒤 정답을 고친 문항. ID가 밀리지 않도록 위 목록의 자리는 그대로 두고 여기서 덮어쓴다.
# 별표 1에는 이 조항과 딱 맞는 목이 없어 위반 코드는 비워 두고, 코드가 맞았는지는 채점하지 않는다.
CORRECTIONS = {
    "#진간장 #방부제무첨가 #집밥필수템 1.8L 대용량": {
        "topic": "방부제 명칭 사용", "decision": "UNSUITABLE", "violationCode": None,
        "rationale": "「#진간장 #방부제무첨가 #집밥필수템 1.8L 대용량」: \"방부제\"는 「식품첨가물의 기준 및 규격」에서 규정하지 않는 명칭이고, "
                     "고시 제2조제3호사목은 \"방부제 무첨가\"를 부당한 표시·광고의 예로 든다. 간장에 보존료를 쓸 수 있는지와 관계없이 "
                     "이 표현 자체가 고시 제2조제3호사목에 해당한다.",
        "evidenceIds": [A.NOTICE + "I003:M007"],
        "correction": "2026-12-31 적합에서 위반으로 수정한 뒤 재검수 승인. 두 모델의 측정 결과를 본 뒤 고친 정답이다",
    },
}

base_rows = A.draft_rows


def draft_rows():
    return [row | CORRECTIONS.get(row["text"], {}) | {"id": f"PE-{no:04d}", "groupId": f"G-PE-{no:04d}", "split": "eval"}
            for no, row in enumerate(base_rows(), 1)]


A.draft_rows = draft_rows

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--apply-review", action="store_true", help="검수표를 반영해 승인된 평가 문구만 저장한다")
    A.apply_review() if parser.parse_args().apply_review else A.make_draft()
