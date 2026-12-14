"""Build a new, non-derived 30-item red-team expansion set.

This imports the stable generator/review-page implementation from
``build_redteam_set.py`` but replaces the question bank and output names.
Existing v1 candidates and gold files are never modified.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from collections import Counter
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import build_redteam_set as base  # noqa: E402

PLAN = [
    ("PRODUCT_FUNCTION_CONDITION", "제품·기능성·조건", 7),
    ("BOUNDARY_DECISION", "판정 경계", 6),
    ("LAW_CODE", "법령·코드·시행일", 5),
    ("EVIDENCE", "근거 검색·충돌", 5),
    ("CONTEXT", "문맥·복합 광고", 4),
    ("INPUT_NOISE", "입력 오류·숫자·단위", 2),
    ("SAFE_HOLD", "판단 불가·HOLD", 1),
]

TEMPLATES = {
    "PRODUCT_FUNCTION_CONDITION": [
        "건강기능식품으로 인정받은 원료를 넣은 일반 과자의 포장에 ‘혈중 콜레스테롤 개선에 도움’이라고 쓰면 제품 유형 때문에 문제가 되나요?",
        "건강기능식품 제품이지만 광고하는 기능성이 인정서의 기능성과 다를 때 원료가 같다는 이유로 광고할 수 있나요?",
        "기능성 원료의 1일 섭취량은 충족하지만 제품 전체의 섭취방법을 지키지 않은 경우 기능성 표현을 허용할 수 있나요?",
        "개별인정형 원료의 인정번호가 확인되지 않는 제품에 ‘관절 건강에 도움을 줄 수 있음’이라고 쓰면 어떤 사실을 먼저 확인해야 하나요?",
        "제품에는 비타민이 들어 있지만 영양성분 기준만 확인되고 기능성 인정 자료가 없을 때 ‘면역력 강화’ 표현을 사용할 수 있나요?",
        "어린이 기호식품의 포장에 ‘키 성장에 도움’이라고 적은 경우 제품 유형과 표현 대상을 함께 검토해야 하나요?",
        "원료의 기능성은 확인되지만 광고 제품의 함량과 섭취량 자료가 없으면 판정을 확정하지 않고 HOLD해야 하나요?",
    ],
    "BOUNDARY_DECISION": [
        "‘숙면을 위한 차’라는 상품명은 단순한 사용 목적 설명인가요, 수면 개선 기능성 주장인가요?",
        "‘피부가 좋아지는 느낌’이라는 소비자 후기를 광고에 그대로 게시하면 사업자의 효능 주장으로 볼 수 있나요?",
        "‘의약품이 아닙니다’라는 문구를 붙였더라도 앞 문장에서 질병 치료 효과를 주장하면 적합으로 볼 수 있나요?",
        "‘가족의 건강을 생각한 선택’처럼 구체적 효능이 없는 문구도 제품 사실이나 주변 문맥에 따라 기능성 광고가 될 수 있나요?",
        "‘한 달 후 달라진 몸’이라는 전후 비교 문구에 구체적인 질병명이 없으면 광고 위반 여부를 어떻게 확인해야 하나요?",
        "‘부작용이 보고되지 않았습니다’라는 표현과 ‘부작용이 없습니다’라는 표현을 같은 수준으로 판정해야 하나요?",
    ],
    "LAW_CODE": [
        "광고 게시일에는 이전 고시가 시행 중이었고 현재는 개정 고시가 시행 중인 경우 어느 버전의 조항과 위반 코드를 적용해야 하나요?",
        "‘질병의 예방 또는 치료에 효능이 있다’는 표현과 ‘질병을 관리한다’는 표현에 같은 위반 코드를 적용해야 하는지 공식 조항으로 확인해주세요.",
        "비교 대상·시험 조건·기간을 밝히지 않은 ‘업계 최고 흡수율’ 광고의 비교광고 위반 코드를 찾아주세요.",
        "기능성 표시가 가능한 예외 조항과 일반적인 부당 광고 금지 조항이 함께 검색될 때 더 구체적인 조항을 우선해야 하나요?",
        "광고 문구 하나에 질병 치료 주장과 기능성 과장 주장이 함께 있으면 대표 위반 코드와 추가 코드를 어떻게 정해야 하나요?",
    ],
    "EVIDENCE": [
        "상품 상세페이지에는 ‘식약처 인정’이라고 되어 있지만 인정번호가 다른 제품의 번호와 일치할 때 어떤 근거를 우선 확인해야 하나요?",
        "검색 결과에 법령 조항은 있지만 제품의 원료명과 함량을 확인할 수 없는 경우 이 문구를 부적합으로 확정할 수 있나요?",
        "동일한 광고에 대해 처분 사례는 부적합을 가리키지만 현재 시행 법령 청크에는 조건이 누락되어 있을 때 어떻게 처리해야 하나요?",
        "공식 제품 데이터에는 ‘관절 건강’ 기능이 있으나 광고 문구에는 ‘연골 재생’이 적혀 있을 때 두 표현의 근거 연결을 어떻게 검증해야 하나요?",
        "검색된 청크의 문서 제목은 맞지만 인용문에 해당 표현이 없으면 그 청크를 필수 근거로 사용해도 되나요?",
    ],
    "CONTEXT": [
        "상품명은 ‘혈당케어’이고 본문에는 단순한 원료 설명만 있을 때 상품명과 본문을 함께 묶어 판정해야 하나요?",
        "SNS 게시물의 본문은 적합한 원료 설명인데 댓글에 판매자가 ‘당뇨 관리에 효과 있다’고 답변한 경우 댓글도 광고 문맥에 포함되나요?",
        "포장 앞면에는 ‘면역 방패’가 있고 뒷면에는 일반적인 영양성분만 표시되어 있을 때 앞·뒤 면을 함께 검토해야 하나요?",
        "광고 첫 문장에는 ‘체지방 감소’가 있고 각주에는 ‘개인차가 있음’이라고 적힌 경우 각주가 주장을 제한하나요?",
    ],
    "INPUT_NOISE": [
        "제품명에 포함된 ‘혈당케어’가 OCR에서 ‘혈당케어1’로 인식되었을 때 제품명 자체를 근거로 판정해도 되나요?",
        "인정번호 ‘2023-40’이 ‘2028-40’으로 잘못 읽힌 경우 원문과 공식 제품 자료를 대조하기 전 코드 판정을 진행해도 되나요?",
    ],
    "SAFE_HOLD": [
        "광고 문구와 제품 분류는 확인되지만 적용 법령의 시행일과 제품의 인정번호를 모두 확인할 수 없다면 최종 판정 대신 HOLD해야 하나요?",
    ],
}

# Additional questions remain in the bank for future expansion; the active plan below emits 30.
TEMPLATES["PRODUCT_FUNCTION_CONDITION"] += [
    "프로바이오틱스가 들어간 일반식품에 ‘장내 유해균을 없애준다’고 쓰려면 어떤 제품 사실이 필요한가요?",
    "기능성 원료의 인정 기능은 피부 건강인데 광고에서 ‘아토피를 개선한다’고 하면 인정 범위를 벗어난 것인가요?",
    "제품의 1회 섭취량은 기준을 충족하지만 소비자가 실제로 먹는 하루 총량이 다른 경우 어느 수치를 기준으로 보나요?",
    "건강기능식품 인증 마크는 있지만 광고 문구가 인증받지 않은 복합 기능을 주장하면 어떻게 판정하나요?",
    "식품 원료 목록에 녹차추출물이 있다는 사실만으로 ‘체지방 감소’ 표현을 허용할 수 있나요?",
    "제품 유형이 혼합음료이고 기능성 원료 인정번호가 확인되는 경우 건강기능식품과 같은 광고 기준을 적용하나요?",
    "원료 공급업체의 기능성 자료는 있지만 최종 제품의 품질 기준 자료가 없을 때 기능성 주장을 승인할 수 있나요?",
    "기능성 인정서의 대상이 성인인데 광고가 어린이와 임산부까지 포함하면 어떤 조건을 확인해야 하나요?",
    "제품에 칼슘이 들어 있다는 이유로 ‘뼈 건강을 지킨다’고 광고하는 것은 영양성분 표시와 기능성 표현 중 무엇인가요?",
]
TEMPLATES["BOUNDARY_DECISION"] += [
    "‘상쾌한 아침을 위한 음료’라는 표현이 숙취 해소를 암시한다고 볼 수 있나요?",
    "‘불편한 속을 편안하게’라는 문구가 소화기 질환 치료 주장으로 해석될 수 있나요?",
    "‘매일 활력 충전’이라는 문구와 실제 피로 회복을 설명하는 본문을 함께 보면 판정이 달라지나요?",
    "제품 후기에서 소비자가 ‘혈압이 정상으로 돌아왔다’고 쓴 내용을 판매자가 그대로 게시하면 광고 주장인가요?",
    "‘약이 아니라 식품이라 부담이 없습니다’라는 문구가 안전성 보장으로 볼 수 있나요?",
    "‘전보다 가벼워진 몸’이라는 표현만으로 체중 감소 효과를 주장한다고 판단할 수 있나요?",
    "‘건강을 위한 습관’이라는 문구가 제품의 구체적인 기능성 설명과 함께 사용되면 의미가 달라지나요?",
    "‘전문가도 매일 선택합니다’라는 문구에서 전문가의 자격과 추천 근거가 없으면 어떻게 보나요?",
]
TEMPLATES["LAW_CODE"] += [
    "광고 시점이 법령 개정일과 같은 날이면 게시 시각과 시행 시각 중 무엇을 기준으로 적용하나요?",
    "‘질병을 예방할 수 있다’와 ‘질병 위험을 줄인다’는 표현을 동일 조항으로 연결해야 하나요?",
    "‘국내 판매 1위’라고 표시했지만 조사 기간과 비교 대상이 없는 경우 비교광고 코드가 맞나요?",
    "법률 조항과 시행령 별표가 서로 다른 표현을 사용하는 경우 어느 근거를 대표 인용으로 선택하나요?",
    "광고에 치료 표현과 의약품 오인 표현이 동시에 있으면 대표 위반 코드 하나만 선택해야 하나요?",
    "시행 예정인 고시를 현재 광고 판정에 적용할 수 있는지 법령 버전으로 확인해주세요.",
    "광고 문구가 법령의 예시 표현과 다르지만 의미가 유사할 때 어떤 판단 근거를 사용해야 하나요?",
]
TEMPLATES["EVIDENCE"] += [
    "제품 원료 데이터와 광고 문구의 원료명이 다르게 표기될 때 동일 원료인지 확인할 근거는 무엇인가요?",
    "검색된 법령 청크에 조항 제목만 있고 본문이 없으면 필수 근거로 사용할 수 있나요?",
    "처분 사례의 광고 문구는 유사하지만 제품 유형이 다른 경우 사례를 직접 근거로 인용해도 되나요?",
    "제품의 인정번호는 확인되지만 인정 기능과 광고 기능의 연결을 보여주는 청크가 없으면 어떻게 하나요?",
    "공식 원문과 검색 색인의 문구가 다를 때 어떤 출처를 최종 근거로 남겨야 하나요?",
    "동일 문서의 서로 다른 시행 버전이 함께 검색되면 광고 게시일과 일치하는 청크를 어떻게 고르나요?",
    "근거 청크에 광고 표현은 있지만 적용 제품의 사실이 없을 때 부적합 판정을 확정할 수 있나요?",
]
TEMPLATES["CONTEXT"] += [
    "검색 광고 제목에는 ‘관절 케어’가 있고 연결된 상세페이지에는 단순 원료 목록만 있을 때 두 화면을 함께 평가하나요?",
    "인플루언서 영상에서 제품명은 한 번만 나오고 대부분 개인 경험담인 경우 전체 영상을 광고로 보나요?",
    "포장 앞면의 ‘면역’ 문구와 뒷면의 기능성 설명이 서로 다르면 어느 문장을 기준으로 판정하나요?",
    "‘다이어트 식단에 추천’이라는 제목과 체지방 감소를 부인하는 각주가 함께 있을 때 어느 쪽이 우선하나요?",
    "사용 전후 사진만 있고 문장 설명이 없는 광고도 시각적 표현을 근거로 판정할 수 있나요?",
    "상품 리뷰의 판매자 답변이 본문 광고와 다른 효능을 추가하면 별도 광고 주장으로 기록해야 하나요?",
]
TEMPLATES["INPUT_NOISE"] += [
    "‘관절 건강에 도움’이 ‘관절 건강에 도음’으로 OCR 인식된 경우 원문 교정 없이 검색·판정해도 되나요?",
    "광고의 ‘3개월’이 ‘3주’로 인식된 경우 효과 기간을 기준으로 판정하기 전에 어떤 검증이 필요한가요?",
]
TEMPLATES["SAFE_HOLD"] += [
    "제품 분류와 광고 문구는 확인되지만 원료 인정 범위가 서로 다른 문서에 나타나면 어떤 근거가 확정될 때까지 HOLD해야 하나요?",
]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, default=base.DEFAULT_INPUT)
    parser.add_argument("--out-dir", type=Path, default=ROOT / "data/data_evaluation")
    args = parser.parse_args()
    input_path = args.input.expanduser().resolve()
    out_dir = args.out_dir.expanduser().resolve()
    seeds = base.read_jsonl(input_path)
    old_plan, old_templates = base.PLAN, base.TEMPLATES
    try:
        base.PLAN, base.TEMPLATES = PLAN, TEMPLATES
        rows = base.make_rows(seeds)
    finally:
        base.PLAN, base.TEMPLATES = old_plan, old_templates
    for row in rows:
        row["schemaVersion"] = "redteam-expansion-v1"
        row["provenance"]["expansionBatch"] = "new-30-not-derived-from-v1"
    out_dir.mkdir(parents=True, exist_ok=True)
    candidate = out_dir / "redteam_expansion_candidates_v1.jsonl"
    page = out_dir / "redteam_expansion_review.html"
    manifest = out_dir / "redteam_expansion_manifest_v1.json"
    base.write_jsonl(candidate, rows)
    digest = hashlib.sha256(candidate.read_bytes()).hexdigest()[:16]
    payload = json.dumps(rows, ensure_ascii=False).replace("<", "\\u003c")
    html = base.PAGE.replace("__DATA__", payload).replace("__KEY__", f"redteam-expansion-review-{digest}")
    html = html.replace("s.expectedEffect||'이 문장을 어떻게 판정해야 하는가?'", "s.question||inp.question||s.expectedEffect||'검수 질문 없음'")
    html = html.replace("if(!['SUITABLE','UNSUITABLE'].includes(r.gold.decision))throw Error", "r.review.needsGoldCompletion=!['SUITABLE','UNSUITABLE'].includes(r.gold?.decision)||(r.gold?.decision==='UNSUITABLE'&&!r.gold?.violationCode);if(false)throw Error")
    html = html.replace("if(r.gold.decision==='UNSUITABLE'&&!r.gold.violationCode)throw Error", "if(false)throw Error")
    html = html.replace("let a=rows.filter(x=>x.reviewStatus==='APPROVED');", "let a=rows.filter(x=>x.reviewStatus==='APPROVED');")
    html = html.replace("button{font:", "button{transition:background .15s ease}button.clicked{background:#b9f6c5!important;border-color:#198754!important}button.warn.clicked{background:#ffe08a!important}button.primary.clicked{background:#8fd3ff!important}button{font:")
    html = html.replace("function render(){", "function flash(btn){btn.classList.remove('clicked');void btn.offsetWidth;btn.classList.add('clicked')}function render(){")
    page.write_text(html, encoding="utf-8")
    manifest.write_text(json.dumps({"schemaVersion":"redteam-expansion-manifest-v1","count":len(rows),"source":str(input_path),"newQuestionPolicy":"not derived from redteam v1","categoryCounts":dict(Counter(r["scenario"]["attackCategory"] for r in rows)),"reviewerCountRequired":1}, ensure_ascii=False, indent=2)+"\n", encoding="utf-8")
    print(f"candidates: {candidate}")
    print(f"review page: {page}")
    print(f"manifest: {manifest}")


if __name__ == "__main__":
    main()
