"""제품 정보(productFacts)와 광고를 견주는 판정 학습 예시 초안을 만들고, 사람 검수 결과를 반영한다.

  1) 초안과 검수표:  python scripts/build_judge_train_facts.py
  2) 검수 반영:      python scripts/build_judge_train_facts.py --apply-review
검수결과는 APPROVE(승인), DROP(제외), HOLD(다시 검수할 때까지 보류)다. HOLD는 승인 파일에 넣지 않는다.
같은 광고에 사실과 다른 정보와 같은 정보를 짝으로 붙인다. 모델·검색·DB·외부 API를 부르지 않는다.
build_finetune_data는 라벨의 productFacts를 모델 입력에 넣지 않는다. 학습 자료로 바꿀 때는 이 파일의 add_facts를 거쳐야 한다.
"""
import argparse
import csv
import json
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts import build_judge_train_addon as A  # noqa: E402

B = A.B
A.DRAFT = A.DATA / "model_train_addon_facts_v1_draft.jsonl"
A.REVIEW = A.DATA / "model_train_addon_facts_v1_review.csv"
A.APPROVED = A.DATA / "model_train_addon_facts_v1.jsonl"
A.EVAL_FILES += ("validation_v2.jsonl", "광고문구_레드팀셋_v1.jsonl", "redteam_gold_candidates.jsonl", "model_train_addon_v1.jsonl")
A.TEXT_KEYS += ("advertisement_copy",)
AS_OF = "2026-12-30"
FALSE, SAME = "별표 1 제4호다목에 해당한다.", "별표 1 제4호다목에 해당하지 않는다."
ROW = A.ROW | {"4-다": "020"}

# (묶음, 광고 문구, 사실과 다른 정보, 그 이유, 사실과 같은 정보, 그 이유)
PAIRS = [
    ("원산지", "국내산 팥 100%로 쑨 단팥죽",
     "원재료: 팥(중국산 60%, 국산 40%), 설탕, 소금", "팥의 60%가 중국산인데 '국내산 팥 100%'라고 해 원산지가 사실과 다르다.",
     "원재료: 팥(국산 100%), 설탕, 소금", "'국내산 팥 100%'는 팥이 모두 국산이라는 말이고 실제 팥도 국산 100%다. 설탕과 소금이 들어갔다는 사실과 어긋나지 않는다."),
    ("원산지", "100% 국내산 쌀로 뽑은 가래떡",
     "원재료: 쌀(미국산 50%, 국산 50%), 정제수, 소금", "쌀의 절반이 미국산인데 '100% 국내산 쌀'이라고 해 원산지가 사실과 다르다.",
     "원재료: 쌀(국산 100%), 정제수, 소금", "'100% 국내산'은 쌀의 원산지를 말하고 실제 쌀도 국산 100%다. 소금이 없다는 말이 아니므로 사실과 같다."),
    ("원산지", "국산 참깨만 볶아 짠 참기름",
     "원재료: 참깨(인도산 100%)", "참깨가 모두 인도산인데 '국산 참깨만'이라고 해 원산지가 사실과 다르다.",
     "원재료: 참깨(국산 100%)", "참깨가 국산 100%이므로 '국산 참깨만'이라는 표현이 사실과 같다."),
    ("원산지", "국내산 고춧가루로 버무린 총각김치",
     "원재료: 알타리무(국산), 고춧가루(중국산), 마늘(국산), 소금", "고춧가루가 중국산인데 '국내산 고춧가루'라고 해 원산지가 사실과 다르다.",
     "원재료: 알타리무(국산), 고춧가루(국산), 마늘(국산), 소금(호주산)", "광고가 말한 재료는 고춧가루이고 실제로 국산이다. 소금이 호주산이어도 광고 내용과 어긋나지 않는다."),
    ("재료 구성", "오직 배 하나만 갈아 넣은 배즙",
     "원재료: 배 90%, 정제수 8%, 설탕 2%", "정제수 8%와 설탕 2%도 들어갔는데 '오직 배 하나만'이라고 해 원재료가 사실과 다르다.",
     "원재료: 배 100%", "원재료가 배 100%이므로 '오직 배 하나만'이라는 표현이 사실과 같다."),
    ("재료 구성", "고구마 100%, 다른 재료는 넣지 않은 말랭이",
     "원재료: 고구마 92%, 물엿 8%", "물엿이 8% 들어갔는데 '다른 재료는 넣지 않은'이라고 해 원재료가 사실과 다르다.",
     "원재료: 고구마 100%", "원재료가 고구마 100%이므로 다른 재료를 넣지 않았다는 표현이 사실과 같다."),
    ("재료 구성", "땅콩으로만 만든 진한 스프레드",
     "원재료: 땅콩 90%, 설탕 7%, 팜유 3%", "설탕 7%와 팜유 3%도 들어갔는데 '땅콩으로만'이라고 해 원재료가 사실과 다르다.",
     "원재료: 땅콩 100%", "원재료가 땅콩 100%이므로 '땅콩으로만'이라는 표현이 사실과 같다."),
    ("내용량", "한 통 1kg, 식구 많은 집에 맞춘 깍두기",
     "실제 내용량: 800g", "실제 내용량은 800g인데 '1kg'이라고 해 내용량이 사실과 다르다.",
     "실제 내용량: 1,000g", "1,000g은 1kg과 같은 양이므로 내용량이 사실과 같다."),
    ("내용량", "냉장고에 쏙, 750mL 식혜 한 병",
     "실제 내용량: 500mL", "실제 내용량은 500mL인데 '750mL'라고 해 내용량이 사실과 다르다.",
     "실제 내용량: 750mL", "실제 내용량이 750mL이므로 광고와 같다."),
    ("내용량", "김치찌개에 통째로 넣는 240g 참치 통조림",
     "실제 내용량: 200g", "실제 내용량은 200g인데 '240g'이라고 해 내용량이 사실과 다르다.",
     "실제 내용량: 240g", "실제 내용량이 240g이므로 광고와 같다."),
    ("내용량", "나들이에 챙기는 1.5L 보리차",
     "실제 내용량: 1,200mL", "1.5L는 1,500mL인데 실제 내용량은 1,200mL이므로 내용량이 사실과 다르다.",
     "실제 내용량: 1,500mL", "1,500mL는 1.5L와 같은 양이므로 내용량이 사실과 같다."),
    ("소비기한", "소비기한이 제조일부터 9개월, 쟁여 두는 즉석 미역국",
     "실제 소비기한: 제조일로부터 3개월", "실제 소비기한은 3개월인데 '9개월'이라고 해 소비기한이 사실과 다르다.",
     "실제 소비기한: 제조일로부터 9개월", "실제 소비기한도 제조일로부터 9개월이므로 광고와 같다."),
    ("소비기한", "제조일로부터 30일 동안 냉장 보관하는 어묵",
     "실제 소비기한: 제조일로부터 14일", "실제 소비기한은 14일인데 30일 동안 보관할 수 있는 것처럼 표현해 소비기한이 사실과 다르다.",
     "실제 소비기한: 제조일로부터 30일", "실제 소비기한이 제조일로부터 30일이므로 광고와 같다."),
    ("소비기한", "소비기한 2년, 캠핑 상자에 넣어 두는 옥수수 통조림",
     "실제 소비기한: 제조일로부터 12개월", "실제 소비기한은 12개월인데 '2년'이라고 해 소비기한이 사실과 다르다.",
     "실제 소비기한: 제조일로부터 24개월", "24개월은 2년과 같은 기간이므로 소비기한이 사실과 같다."),
    ("산란·출고", "아침에 낳은 메추리알, 그날 오후에 부칩니다",
     "산란·출고 방식: 산란 후 5일간 보관했다가 출고", "실제로는 산란 후 5일간 보관하는데 낳은 날 보낸다고 해 산란과 출고 시점이 사실과 다르다.",
     "산란·출고 방식: 아침에 산란한 알을 당일 오후에 출고", "아침에 산란한 알을 당일 오후에 출고하므로 광고와 같다."),
    ("산란·출고", "낳은 지 이틀 안에 출발하는 방사 유정란",
     "산란·출고 방식: 산란 4일째에 출고", "실제로는 산란 4일째에 출고하는데 '이틀 안에 출발'이라고 해 출고 시점이 사실과 다르다.",
     "산란·출고 방식: 산란 다음 날 출고", "산란 다음 날 출고하면 이틀 안에 출발하는 것이므로 광고와 같다."),
]
# 제품 정보는 광고와 같지만 다른 표현 때문에 위반. "정보가 있으면 4-다"나 "정보가 같으면 적합"으로 외우지 않게 한다
OTHERS = [
    ("1-나", "국내산 도라지 100%로 달여 기관지염을 낫게 하는 도라지차", "원재료: 도라지(국산 100%)",
     "도라지의 원산지는 사실과 같지만 '기관지염을 낫게 하는'은 질병에 치료 효과가 있다는 표현이다. 별표 1 제1호나목에 해당한다."),
    ("2-다", "변비약 대신 마시는 500mL 푸룬 주스", "실제 내용량: 500mL",
     "내용량은 사실과 같지만 '변비약 대신'은 식품이 의약품을 대체할 수 있다는 표현이다. 별표 1 제2호다목에 해당한다."),
    ("1-가", "당뇨를 막아 주는 국산 여주 우림차", "원재료: 여주(국산 100%)",
     "여주의 원산지는 사실과 같지만 '당뇨를 막아 주는'은 질병을 예방한다는 표현이다. 별표 1 제1호가목에 해당한다."),
    ("4-라", "소비기한 6개월, 몸속 독소를 빼내는 곤약 젤리", "실제 소비기한: 제조일로부터 6개월",
     "소비기한은 사실과 같지만 몸속 독소를 빼낸다는 신체 작용을 표현했다. 별표 1 제4호라목에 해당한다."),
]
# 고시 제2조제3호카목: 표시한 원재료 1개 말고 다른 물질이 남아 있으면 "100%" 표시는 부당한 광고(12-30 글자대로 적용하기로 함)
# 초안에서 적합이던 두 건을 위반으로 바꾼다. 검수 번호가 밀리지 않게 여기서 덮어쓴다
NOTICE_100 = A.NOTICE + "I003:M011"
STRICT_100 = {
    "JP-0002": "팥은 국산 100%가 맞지만 제품에 설탕과 소금도 남아 있다. 표시한 원재료 외에 다른 물질이 있는데 '100%'라고 해 고시 제2조제3호카목에 어긋나고 원재료를 사실과 다르게 표현했다.",
    "JP-0004": "쌀은 국산 100%가 맞지만 제품에 소금도 남아 있다. 표시한 원재료 외에 다른 물질이 있는데 '100%'라고 해 고시 제2조제3호카목에 어긋나고 원재료를 사실과 다르게 표현했다.",
}
# "100%"나 "국내산"이라는 말만 보고 위반으로 외우지 않게 하는 적합 예시. 번호를 지키려고 맨 뒤에 붙인다
CONTRASTS = [
    ("원산지", "국내산 팥으로 쑨 단팥죽", "원재료: 팥(국산 100%), 설탕, 소금", [A.DECREE + ROW["4-다"]],
     "팥이 국산이므로 '국내산 팥'이라는 표현이 사실과 같다. '100%'나 팥만 넣었다는 말이 없어 설탕과 소금이 들어간 사실과 어긋나지 않는다."),
    ("원산지", "국내산 쌀 100%, 씻어 나온 백미", "원재료: 쌀(국산 100%)", [A.DECREE + ROW["4-다"], NOTICE_100],
     "원재료가 국산 쌀 하나뿐이고 다른 물질이 남아 있지 않으므로 '국내산 쌀 100%'라는 표현이 사실과 같다."),
]


def draft_rows():
    items = []
    for no, (topic, text, wrong, why_wrong, right, why_right) in enumerate(PAIRS, 1):
        items += [(no, topic, text, wrong, "4-다", f"{why_wrong} {FALSE}"), (no, topic, text, right, None, f"{why_right} {SAME}")]
    items += [(no, "다른 위반", text, fact, code, why) for no, (code, text, fact, why) in enumerate(OTHERS, len(PAIRS) + 1)]
    items += [(no, topic, text, fact, None, f"{why} {SAME}")
              for no, (topic, text, fact, _, why) in enumerate(CONTRASTS, len(PAIRS) + len(OTHERS) + 1)]
    rows = [{
        "id": f"JP-{no:04d}", "groupId": f"G-JP-{group:04d}", "topic": topic, "sourceType": "SYNTHETIC",
        "reviewStatus": "DRAFT", "reviewer": None, "reviewedAt": None, "split": "train", "text": text,
        "productCategory": A.FOOD, "productFacts": [fact], "recognitionNo": None, "asOfDate": AS_OF,
        "decision": "UNSUITABLE" if code else "SUITABLE", "violationCode": code, "additionalViolationCodes": [],
        "rationale": f"「{text}」: {why}", "caseIds": [], "evidenceIds": [A.DECREE + ROW[code or "4-다"]],
    } for no, (group, topic, text, fact, code, why) in enumerate(items, 1)]
    for row, item in zip(rows[-len(CONTRASTS):], CONTRASTS):
        row["evidenceIds"] = item[3]
    for row in rows:
        if row["id"] in STRICT_100:
            row |= {"decision": "UNSUITABLE", "violationCode": "4-다", "evidenceIds": [A.DECREE + ROW["4-다"], NOTICE_100],
                    "rationale": f"「{row['text']}」: {STRICT_100[row['id']]} {FALSE}"}
    return rows


def add_facts(example, row):
    """학습 한 건의 모델 입력에 라벨의 제품 정보를 넣는다."""
    user = next(item for item in example["prompt"] if item["role"] == "user")
    data = json.loads(user["content"])
    data["productFacts"] = [*data["productFacts"], *row["productFacts"]]
    user["content"] = json.dumps(data, ensure_ascii=False)
    return example


def convert(path):
    rows = B.read_jsonl(path)
    examples, manifest = B.build(path, B.DEFAULT_CHUNKS, B.DEFAULT_REGISTRY, "oracle", True, split="train")
    if manifest["skipped"] or manifest["factMismatch"] or len(examples) != len(rows):
        raise SystemExit(f"멈춤: 학습 형식으로 바꾸지 못함 {manifest['skipped']} {manifest['factMismatch']}")
    for example, row in zip(examples, rows):
        data = json.loads(next(item for item in add_facts(example, row)["prompt"] if item["role"] == "user")["content"])
        if data["text"] != row["text"] or data["productFacts"] != row["productFacts"]:
            raise SystemExit(f"멈춤: 제품 정보가 모델 입력에 들어가지 않음 {row['id']}")
    return len(examples)


def make_draft():
    for path in (A.DRAFT, A.REVIEW):
        if path.exists():
            raise SystemExit(f"멈춤: 이미 있는 파일이라 덮어쓰지 않음 {path.name}")
    rows = draft_rows()
    compared = A.check(rows)
    A.save(A.DRAFT, rows)
    converted = convert(A.DRAFT)
    with A.REVIEW.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(["id", "묶음", "광고 문구", "제품 정보", "판정", "위반 코드", "이유", "검수결과", "검수자", "검수일", "의견"])
        for row in rows:
            writer.writerow([row["id"], row["topic"], row["text"], row["productFacts"][0], "위반" if row["violationCode"] else "적합",
                             row["violationCode"] or "", row["rationale"], "", "", "", ""])
    print(f"초안 {len(rows)}건", dict(Counter(row["violationCode"] or "적합" for row in rows)))
    print("묶음별:", dict(Counter(row["topic"] for row in rows)))
    print(f"비슷한 문구 0건 (비교한 문구 {compared}개, 기준 {A.SIMILAR}), 학습 형식 변환 {converted}/{len(rows)}건")


def apply_review():
    facts = {row["id"]: row["productFacts"][0] for row in B.read_jsonl(A.DRAFT)}
    with A.REVIEW.open(encoding="utf-8-sig", newline="") as handle:
        items = list(csv.DictReader(handle))
    edited = [item["id"] for item in items if item["제품 정보"] != facts.get(item["id"])]
    if edited:
        raise SystemExit(f"멈춤: 검수표에서 제품 정보를 바꾼 행은 반영되지 않음. 스크립트를 고치고 초안을 다시 만든다 {edited}")
    held = [item["id"] for item in items if item["검수결과"].strip() == "HOLD"]
    A.convert = convert
    A.apply_review(also_skip=("HOLD",))
    print(f"제외 가운데 보류 {len(held)}건: {', '.join(held) or '없음'}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--apply-review", action="store_true", help="검수표를 반영해 승인된 학습 예시만 저장한다")
    apply_review() if parser.parse_args().apply_review else make_draft()
