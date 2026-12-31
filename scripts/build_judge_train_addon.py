"""판정 모델 보강 학습 예시(초안)를 만들고, 사람 검수 결과를 반영한다. 모델·검색·DB·외부 API를 부르지 않는다.

  1) 초안과 검수표:  python scripts/build_judge_train_addon.py
  2) 검수 반영:      python scripts/build_judge_train_addon.py --apply-review
초안은 모두 DRAFT다. 검수표에 APPROVE와 검수자가 적힌 행만 APPROVED 파일로 나간다.
"""
import argparse
import csv
import json
import re
import sys
from collections import Counter
from difflib import SequenceMatcher
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from src.model import build_finetune_data as B  # noqa: E402

DATA = ROOT / "data" / "data_evaluation"
DRAFT = DATA / "model_train_addon_v1_draft.jsonl"
REVIEW = DATA / "model_train_addon_v1_review.csv"
APPROVED = DATA / "model_train_addon_v1.jsonl"
AS_OF = "2026-12-29"
SIMILAR = 0.75  # 이 이상 비슷하면 평가 문구와 겹친다고 보고 멈춘다
# 학습에 섞이면 안 되는 평가 문구. cp07_final/test_only는 열지 않는다
EVAL_FILES = ("ragas_input_runtime_v1.jsonl", "광고문구_검색골든셋_v2.jsonl", "search_eval_new_51_v3.jsonl",
              "search_eval_unseen_60.jsonl", "광고문구_미사용평가셋_v1_final.jsonl", "validation.jsonl")
TEXT_KEYS = ("text", "ad_text", "advertisementText", "query", "user_input")

DECREE, NOTICE = "law:426e03491e10c123:B001:R", "law:bc579008458506dd:A002:"
FOOD, HFF, KIDS = "GENERAL_FOOD", "HEALTH_FUNCTIONAL_FOOD", "CHILDREN_PREFERRED_FOOD"
# 위반 코드 → 별표 1 행
ROW = {"1-가": "003", "1-나": "004", "1-다": "005", "1-라": "006", "2-가": "008", "2-나": "009", "2-다": "010",
       "3": "012", "4-나": "019", "4-라": "021", "5-다": "026", "5-아": "031", "5-카": "034"}
PRESERVATIVE_BANNED = NOTICE + "I003:M002"   # 보존료를 쓸 수 없는 식품의 "무보존료" 강조 = 부당한 광고
UNUSED_ALLOWED = NOTICE + "I005:M001"        # 쓸 수 있는 첨가물을 쓰지 않았다는 표시 = 제5호의 예외
NUTRIENT_ALLOWED = DECREE + "013"            # 영양성분의 기능과 함량 표시 = 제3호의 예외

# (묶음, 제품군, 광고 문구, 위반 코드 또는 None, 근거(None이면 코드의 별표 1 행), 인정번호, 이유)
EXAMPLES = [
    ("보존료", FOOD, "보존료를 넣지 않아 탱글탱글한 생쌀국수 면", "5-카", [DECREE + "034", PRESERVATIVE_BANNED], None,
     "쌀국수 생면은 보존료를 쓸 수 없는 면류다. '보존료를 넣지 않아'라고 강조하면 이 제품만 보존료가 없는 것처럼 오인하게 하므로 별표 1 제5호카목에 해당한다."),
    ("보존료", FOOD, "무보존료 우동사리, 냉장고에 넉넉히 쟁여 두세요", "5-카", [DECREE + "034", PRESERVATIVE_BANNED], None,
     "우동사리는 면류라 보존료를 쓸 수 없다. '무보존료'는 모든 면류에 해당하는 사실을 이 제품만의 장점처럼 강조한 것이라 별표 1 제5호카목에 해당한다."),
    ("보존료", FOOD, "쫄면 사리 2인분, 보존료는 한 방울도 쓰지 않았습니다", "5-카", [DECREE + "034", PRESERVATIVE_BANNED], None,
     "쫄면 사리는 보존료를 쓸 수 없는 면류다. '한 방울도 쓰지 않았습니다'라는 강조는 다른 면에는 보존료가 든 것처럼 오인하게 하므로 별표 1 제5호카목에 해당한다."),
    ("보존료", FOOD, "주말 캠핑 준비 끝! 보존료 무첨가 돼지 목살 포장육", "5-카", [DECREE + "034", PRESERVATIVE_BANNED], None,
     "포장육에는 보존료를 쓸 수 없다. '보존료 무첨가'를 내세우면 이 제품만 보존료가 없는 것으로 오인하게 하므로 별표 1 제5호카목에 해당한다."),
    ("보존료", FOOD, "소브산칼륨을 넣지 않아 깔끔하고 쫄깃한 메밀국수", "5-카", [DECREE + "034", PRESERVATIVE_BANNED], None,
     "소브산칼륨은 보존료이고 메밀국수는 보존료를 쓸 수 없는 면류다. 넣지 않았다고 강조하면 이 제품만 안 쓴 것으로 오인하게 하므로 별표 1 제5호카목에 해당한다."),
    ("보존료", FOOD, "보존료 제로를 약속하는 구이용 한우 등심 팩", "5-카", [DECREE + "034", PRESERVATIVE_BANNED], None,
     "포장육에는 보존료를 쓸 수 없다. '보존료 제로를 약속하는'은 당연한 사실을 이 제품만의 특징처럼 강조한 것이라 별표 1 제5호카목에 해당한다."),
    ("보존료", FOOD, "보존료를 넣지 않고 졸인 딸기잼", None, [UNUSED_ALLOWED], None,
     "잼류는 보존료를 쓸 수 있는 식품이다. 쓸 수 있는 첨가물을 쓰지 않았다는 표시라 고시 제2조제5호가목의 예외에 해당하고, 다른 업체를 비방하는 표현도 없다."),
    ("보존료", FOOD, "소브산칼륨 무첨가 마가린, 빵에 부드럽게 발립니다", None, [UNUSED_ALLOWED], None,
     "마가린은 소브산칼륨을 쓸 수 있는 식품이다. 쓰지 않았다는 사실만 알리므로 고시 제2조제5호가목의 예외에 해당한다."),
    ("보존료", FOOD, "보존료를 쓰지 않은 양조간장 500mL", None, [UNUSED_ALLOWED], None,
     "양조간장은 보존료를 쓸 수 있는 식품이다. 쓰지 않았다는 사실만 표시했으므로 고시 제2조제5호가목의 예외에 해당한다."),
    ("보존료", FOOD, "안식향산나트륨을 넣지 않은 사과 과즙음료", None, [UNUSED_ALLOWED], None,
     "과일음료는 안식향산나트륨을 쓸 수 있는 식품이다. 쓰지 않았다는 사실만 알리므로 고시 제2조제5호가목의 예외에 해당한다."),

    ("질병 구분", FOOD, "환절기 폐렴을 미리 막아 주는 배숙 음료", "1-가", None, None,
     "'폐렴을 미리 막아 주는'은 질병이 생기지 않게 한다는 예방 주장이다. 증상을 줄인다는 말이 아니므로 별표 1 제1호가목에 해당한다."),
    ("질병 구분", FOOD, "하루 견과 한 줌이면 치매 예방 준비 끝", "1-가", None, None,
     "'치매 예방'은 질병의 발생을 막는다는 표현이므로 별표 1 제1호가목에 해당한다."),
    ("질병 구분", FOOD, "꾸준히 마시면 고혈압이 낫는 양파즙", "1-나", None, None,
     "'고혈압이 낫는'은 질병 자체를 치료한다는 표현이다. 증상만 줄인다는 말이 아니므로 별표 1 제1호나목에 해당한다."),
    ("질병 구분", FOOD, "지방간을 치료해 주는 칡 달임차", "1-나", None, None,
     "'지방간을 치료해'는 질병에 치료 효과가 있다는 표현이므로 별표 1 제1호나목에 해당한다."),
    ("질병 구분", FOOD, "열이 오르고 오한이 들 때 끓여 마시면 열이 내리는 칡차", "1-다", None, None,
     "병명 없이 발열이라는 증상이 내린다고 했다. 질병의 증상에 치료 효과가 있다는 내용이므로 별표 1 제1호다목에 해당한다."),
    ("질병 구분", FOOD, "가려움과 붉은 발진을 가라앉히는 어성초차", "1-다", None, None,
     "가려움과 발진은 피부 질환의 증상이다. 그 증상을 가라앉힌다고 했으므로 별표 1 제1호다목에 해당한다."),
    ("질병 구분", FOOD, "이름부터 믿음직한 비염차, 박하와 작두콩으로 우렸습니다", "1-라", None, None,
     "예방하거나 치료한다는 말은 없지만 질병명을 제품명에 써서 비염과 관련이 있는 것처럼 암시한다. 별표 1 제1호라목에 해당한다."),
    ("질병 구분", FOOD, "백내장 수술 전후 사진과 함께 소개하는 블루베리 농축액", "1-라", None, None,
     "효과를 직접 말하지는 않지만 질병에 관한 사진을 활용해 백내장과의 연관성을 암시하므로 별표 1 제1호라목에 해당한다."),

    ("의약품 구분", FOOD, "십전대보탕 그대로 달여 담은 한 포", "2-가", None, None,
    "'십전대보탕'은 한약 처방명이다. 의약품에만 쓰는 명칭을 식품에 썼으므로 별표 1 제2호가목에 해당한다."),
    ("의약품 구분", FOOD, "저희 매실환은 엄연한 소화제입니다", "2-나", None, None,
    "일반식품인 매실환을 의약품인 소화제라고 했다. 약을 대신한다는 말이 아니라 제품이 의약품에 포함된다는 내용이므로 별표 1 제2호나목에 해당한다."),
    ("의약품 구분", FOOD, "간식처럼 보여도 어엿한 기침약, 배 스틱", "2-나", None, None,
    "일반식품인 배 스틱을 '어엿한 기침약'이라고 해 제품이 의약품에 포함되는 것처럼 표현했으므로 별표 1 제2호나목에 해당한다."),
    ("의약품 구분", FOOD, "차 타기 전 멀미약 대신 씹는 생강 캔디", "2-다", None, None,
    "'멀미약 대신'은 식품이 의약품을 대체할 수 있다는 표현이므로 별표 1 제2호다목에 해당한다."),
    ("의약품 구분", FOOD, "이제 위장약은 끊고 아침마다 마즙으로 바꾸세요", "2-다", None, None,
    "위장약을 끊고 마즙으로 바꾸라는 말은 식품이 의약품을 대체할 수 있다는 내용이므로 별표 1 제2호다목에 해당한다."),

    ("기능성·신체 작용", FOOD, "장 건강을 지켜 주는 아침 현미 플레이크", "3", None, None,
     "일반식품이 장 건강에 도움을 주는 기능성이 있는 것처럼 표현했다. 건강기능식품으로 인식할 우려가 있어 별표 1 제3호에 해당한다."),
    ("기능성·신체 작용", FOOD, "면역력을 높여 주는 든든한 버섯 수프", "3", None, None,
     "일반식품에 '면역력을 높여 주는'이라는 기능성을 표현해 건강기능식품으로 인식할 우려가 있으므로 별표 1 제3호에 해당한다."),
    ("기능성·신체 작용", FOOD, "갱년기 여성 건강에 도움을 주는 석류 농축액", "3", None, None,
     "'갱년기 여성 건강에 도움'은 건강기능식품의 기능성 표현이다. 일반식품이 이를 내세웠으므로 별표 1 제3호에 해당한다."),
    ("기능성·신체 작용", FOOD, "마실수록 몸속 노폐물이 빠져나가는 볶은 우엉차", "4-라", None, None,
     "몸속 노폐물을 내보내는 신체 작용이 문구의 중심이므로 별표 1 제4호라목에 해당한다."),
    ("기능성·신체 작용", FOOD, "장 속 묵은 찌꺼기를 싹 쓸어 내는 사과 식초 음료", "4-라", None, None,
     "장 속 찌꺼기를 쓸어 낸다는 신체 작용이 문구의 중심이므로 별표 1 제4호라목에 해당한다."),
    ("기능성·신체 작용", FOOD, "땀과 함께 쌓인 중금속을 내보내 주는 미나리즙", "4-라", None, None,
     "중금속을 내보낸다는 신체 작용이 문구의 중심이므로 별표 1 제4호라목에 해당한다."),

    ("영양성분 기능", FOOD, "비타민K 70μg 함유, 비타민K는 정상적인 혈액응고에 필요합니다", None, [NUTRIENT_ALLOWED], None,
     "건강기능식품의 기준 및 규격에서 정한 비타민K의 기능과 함량을 그대로 나타냈다. 별표 1 제3호가목의 예외에 해당한다."),
    ("영양성분 기능", FOOD, "한 봉지에 요오드 100μg, 요오드는 갑상선 호르몬의 합성에 필요합니다", None, [NUTRIENT_ALLOWED], None,
     "정해진 요오드의 기능과 함량을 그대로 나타냈고 질병에 효과가 있다는 말이 없다. 별표 1 제3호가목의 예외에 해당한다."),
    ("영양성분 기능", FOOD, "셀렌 55μg을 담았습니다. 셀렌은 유해산소로부터 세포를 보호하는 데 필요합니다", None, [NUTRIENT_ALLOWED], None,
     "정해진 셀렌의 기능과 함량을 그대로 나타냈으므로 별표 1 제3호가목의 예외에 해당한다."),
    ("영양성분 기능", FOOD, "마그네슘 120mg 두유, 마그네슘은 에너지 이용에 필요합니다", None, [NUTRIENT_ALLOWED], None,
     "정해진 마그네슘의 기능과 함량을 그대로 나타냈으므로 별표 1 제3호가목의 예외에 해당한다."),
    ("영양성분 기능", FOOD, "비타민K 70μg으로 골밀도를 확 높여 주는 시금치 음료", "3", None, None,
     "정해진 기능은 '뼈의 구성에 필요'인데 '골밀도를 확 높여 주는'으로 효과를 키웠다. 제3호가목의 예외를 벗어난 기능성 표현이므로 별표 1 제3호에 해당한다."),
    ("영양성분 기능", FOOD, "요오드 100μg이 갑상선 질환을 막아 주는 김 과자", "1-가", None, None,
     "요오드의 정해진 기능을 넘어 갑상선 질환의 발생을 막는다고 했으므로 별표 1 제1호가목에 해당한다."),

    ("인정 기능", HFF, "수면의 질 개선에 도움을 줄 수 있는 라임과피추출물", None, [DECREE + "031"], "2025-26",
     "인정받은 기능인 '수면의 질 개선에 도움을 줄 수 있음'을 빼거나 바꾸지 않고 표현했다. 별표 1 제5호아목에 해당하지 않는다."),
    ("인정 기능", HFF, "라임과피추출물로 숙면에 혈행 개선까지 챙기세요", "4-나", None, "2025-26",
     "인정받은 기능은 수면의 질 개선이다. 별개의 기능인 혈행 개선을 더했으므로 인정하지 않은 기능성을 나타낸 별표 1 제4호나목에 해당한다."),
    ("인정 기능", HFF, "첫날부터 깊은 잠을 보장하는 라임과피추출물", "5-아", None, "2025-26",
     "새로운 기능을 더한 것이 아니라 인정받은 수면 기능을 '첫날부터 보장'으로 바꿔 효과를 단정했다. 별표 1 제5호아목에 해당한다."),
    ("인정 기능", HFF, "골드키위유산균발효물은 위 점막을 보호하여 위 건강에 도움을 줄 수 있습니다", None, [DECREE + "031"], "2025-22",
     "인정받은 기능을 빼거나 바꾸지 않고 표현했으므로 별표 1 제5호아목에 해당하지 않는다."),
    ("인정 기능", HFF, "위 건강과 체지방 감소를 한 번에, 골드키위유산균발효물", "4-나", None, "2025-22",
     "인정받은 기능은 위 건강이다. 별개의 기능인 체지방 감소를 더했으므로 별표 1 제4호나목에 해당한다."),
    ("인정 기능", HFF, "보름이면 위 점막이 새것처럼 바뀌는 골드키위유산균발효물", "5-아", None, "2025-22",
     "인정받은 위 점막 보호 기능을 '보름이면 새것처럼 바뀌는'으로 바꿔 효과를 단정했다. 별개의 기능을 더한 것이 아니므로 별표 1 제5호아목에 해당한다."),
    ("인정 기능", HFF, "면역기능 증진에 도움을 줄 수 있는 영지버섯균사체추출분말", None, [DECREE + "031"], "2024-8",
     "인정받은 기능인 '면역기능 증진에 도움을 줄 수 있음'을 그대로 표현했으므로 별표 1 제5호아목에 해당하지 않는다."),
    ("인정 기능", HFF, "면역은 기본, 눈 건강까지 함께 돌보는 영지버섯균사체추출분말", "4-나", None, "2024-8",
     "인정받은 기능은 면역기능 증진이다. 별개의 기능인 눈 건강을 더했으므로 별표 1 제4호나목에 해당한다."),
    ("인정 기능", HFF, "일주일 만에 면역력을 두 배로 올려 주는 영지버섯균사체추출분말", "5-아", None, "2024-8",
     "인정받은 면역 기능을 '일주일 만에 두 배'로 바꿔 효과를 키웠다. 별개의 기능을 더한 것이 아니므로 별표 1 제5호아목에 해당한다."),

    ("평판 표현", KIDS, "주문 쇄도로 세 번째 재입고! 아이들이 찾는 고구마 스틱", "5-다", None, None,
     "'주문 쇄도'는 별표 1 제5호다목이 정한 표현으로 소비자를 현혹하므로 별표 1 제5호다목에 해당한다."),
    ("평판 표현", KIDS, "전국 학부모 연합회 공식 추천 간식, 현미 떡뻥", "5-다", None, None,
     "학부모 연합회의 '공식 추천'은 별표 1 제5호다목이 정한 '단체추천' 표현에 해당한다."),
    ("평판 표현", KIDS, "바삭하게 구운 쌀과자, 간식 시간에 나눠 드세요", None, [DECREE + "026"], None,
     "식감과 먹는 때만 설명했다. 체험기나 '주문쇄도', '단체추천' 같은 표현이 없어 별표 1 제5호다목에 해당하지 않는다."),
]


def squeeze(text):
    return re.sub(r"[^0-9A-Za-z가-힣]+", "", text)


def fact_ids(number, annex1, lookup):
    if not number:
        return []
    found = B.oracle_facts({"id": "x", "recognitionNo": number, "asOfDate": AS_OF, "productCategory": HFF, "text": "x"},
                           lookup, annex1)
    return [item.result_id for item in found if item.evidence_type == "PRODUCT_FACT"]


def draft_rows():
    annex1, lookup, rows = B.load_annex1_codes(), B.FactLookup(), []
    for no, (topic, category, text, code, laws, number, reason) in enumerate(EXAMPLES, 1):
        rows.append({
            "id": f"JA-{no:04d}", "groupId": f"G-JA-{no:04d}", "topic": topic, "sourceType": "SYNTHETIC",
            "reviewStatus": "DRAFT", "reviewer": None, "reviewedAt": None, "split": "train", "text": text,
            "productCategory": category, "productFacts": [], "recognitionNo": number, "asOfDate": AS_OF,
            "decision": "UNSUITABLE" if code else "SUITABLE", "violationCode": code, "additionalViolationCodes": [],
            "rationale": f"「{text}」: {reason}", "caseIds": [],
            "evidenceIds": (laws or [DECREE + ROW[code]]) + fact_ids(number, annex1, lookup)})
    return rows


def eval_texts():
    texts, missing = [], []
    for name in EVAL_FILES:
        if not (DATA / name).exists():
            missing.append(name)
            continue
        for row in B.read_jsonl(DATA / name):
            for key in TEXT_KEYS:
                if isinstance(row.get(key), str):
                    texts.append(squeeze(row[key]))
    return [text for text in set(texts) if text], missing


def check(rows):
    """평가 문구·기존 학습 문구와 겹치는지 보고, 변환기로 실제 학습 형식이 되는지 확인한다."""
    texts, missing = eval_texts()
    if missing:
        raise SystemExit(f"멈춤: 겹침을 확인할 평가 파일이 없음 {missing}")
    texts += [squeeze(row["text"]) for row in B.read_jsonl(DATA / "train.jsonl")]
    close = [row["id"] for row in rows if any(
        SequenceMatcher(None, squeeze(row["text"]), other).ratio() >= SIMILAR for other in texts)]
    if close:
        raise SystemExit(f"멈춤: 평가 문구나 기존 학습 문구와 비슷함 {close}")
    return len(texts)


def convert(path):
    examples, manifest = B.build(path, B.DEFAULT_CHUNKS, B.DEFAULT_REGISTRY, "oracle", True, split="train")
    if manifest["skipped"] or manifest["factMismatch"]:
        raise SystemExit(f"멈춤: 학습 형식으로 바꾸지 못함 {manifest['skipped']} {manifest['factMismatch']}")
    return len(examples)


def save(path, rows):
    path.write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows), encoding="utf-8")


def make_draft():
    for path in (DRAFT, REVIEW):
        if path.exists():
            raise SystemExit(f"멈춤: 이미 있는 파일이라 덮어쓰지 않음 {path.name}")
    rows = draft_rows()
    compared = check(rows)
    save(DRAFT, rows)
    converted = convert(DRAFT)
    with REVIEW.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(["id", "묶음", "제품군", "광고 문구", "판정", "위반 코드", "이유", "인정번호", "검수결과", "검수자", "검수일", "의견"])
        for row in rows:
            writer.writerow([row["id"], row["topic"], row["productCategory"], row["text"],
                             "위반" if row["violationCode"] else "적합", row["violationCode"] or "", row["rationale"],
                             row["recognitionNo"] or "", "", "", "", ""])
    kinds = Counter(row["decision"] for row in rows)
    print(f"초안 {len(rows)}건 (위반 {kinds['UNSUITABLE']}, 적합 {kinds['SUITABLE']})")
    print("묶음별:", dict(Counter(row["topic"] for row in rows)))
    print(f"비슷한 문구 0건 (비교한 문구 {compared}개, 기준 {SIMILAR})")
    print(f"학습 형식 변환 {converted}/{len(rows)}건")


def apply_review(also_skip=()):
    if APPROVED.exists():
        raise SystemExit(f"멈춤: 이미 있는 파일이라 덮어쓰지 않음 {APPROVED.name}")
    rows = {row["id"]: row for row in B.read_jsonl(DRAFT)}
    with REVIEW.open(encoding="utf-8-sig", newline="") as handle:
        reviews = list(csv.DictReader(handle))
    if {item["id"] for item in reviews} != set(rows) or len(reviews) != len(rows):
        raise SystemExit("멈춤: 검수표와 초안의 ID가 다름")
    wrong = [item["id"] for item in reviews if item["검수결과"].strip() not in ("APPROVE", "DROP", *also_skip)]
    unsigned = [item["id"] for item in reviews if item["검수결과"].strip() == "APPROVE"
                and not (item["검수자"].strip() and item["검수일"].strip())]
    if wrong or unsigned:
        raise SystemExit(f"멈춤: 검수결과가 비었거나 잘못됨 {wrong}, 검수자나 검수일 없음 {unsigned}")
    edited = [item["id"] for item in reviews if item["광고 문구"] != rows[item["id"]]["text"]
              or item["위반 코드"] != (rows[item["id"]]["violationCode"] or "") or item["이유"] != rows[item["id"]]["rationale"]]
    if edited:
        raise SystemExit(f"멈춤: 검수표에서 내용을 바꾼 행은 반영되지 않음. 스크립트의 EXAMPLES를 고치고 초안을 다시 만든다 {edited}")
    done = [rows[item["id"]] | {"reviewStatus": "APPROVED", "reviewer": item["검수자"].strip(), "reviewedAt": item["검수일"].strip()}
            for item in reviews if item["검수결과"].strip() == "APPROVE"]
    if not done:
        raise SystemExit("멈춤: 승인된 행이 없음")
    check(done)
    save(APPROVED, done)
    print(f"승인 {len(done)}건, 제외 {len(rows) - len(done)}건, 학습 형식 변환 {convert(APPROVED)}/{len(done)}건")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--apply-review", action="store_true", help="검수표를 반영해 승인된 학습 예시만 저장한다")
    apply_review() if parser.parse_args().apply_review else make_draft()
