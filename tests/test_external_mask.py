"""가드레일 ①: 외부 API 전송 직전 개인정보·사내 기밀정보 마스킹. 네트워크 없이 가짜 클라이언트로 돈다."""
from __future__ import annotations

import json

import pytest

from src.guardrail.external_mask import mask_for_external
from src.retrieval.legal_llm_fallback import llm_fallback_queries
from src.retrieval.legal_query_expansion import LegalQuery

from tests.test_legal_llm_fallback import _hypothesizer


@pytest.mark.parametrize("text, kind, value", [
    ("주문 문의 010-1234-5678, 묵은지 1 kg", "PHONE", "010-1234-5678"),
    ("상담 02-123-4567", "PHONE", "02-123-4567"),
    ("고객센터 1588-0000, 즉석밥", "PHONE", "1588-0000"),
    ("신청은 tester.honey@example.com 으로", "EMAIL", "tester.honey@example.com"),
    ("주민번호 900101-1234567 입력", "RRN", "900101-1234567"),
    ("카드 4111-1111-1111-1111 결제", "CARD", "4111-1111-1111-1111"),
    ("입금 국민 123456-01-234567", "ACCOUNT", "123456-01-234567"),
    ("키는 sk-proj-abcdefghijklmnopqrstuvwx 입니다", "API_KEY", "sk-proj-abcdefghijklmnopqrstuvwx"),
    ("접속 postgres://user:pw@db.example.com:5432/app", "DB_URL", "postgres://user:pw@db.example.com:5432/app"),
    ("비밀번호: hunter2!", "SECRET_VALUE", "hunter2!"),
    ("서버 192.168.0.10:8000 에서", "PRIVATE_IP", "192.168.0.10:8000"),
    ("서울시 강남구 테헤란로 1 매장에서 구운 빵", "ADDRESS", "테헤란로 1"),
    ("배송지 경기도 수원시 팔달구 효원로 241, 101동 1203호", "ADDRESS", "1203호"),
    ("강남구 역삼동 123-45 2층 매장", "ADDRESS", "역삼동 123-45"),
    ("입금 국민 예금주 김민지, 양파즙", "PERSON_NAME", "김민지"),
    ("담당자: 박서준 / 상담 환영", "PERSON_NAME", "박서준"),
    ("이수진 님의 후기", "PERSON_NAME", "이수진"),
])
def test_masks_personal_and_secret_values(text, kind, value):
    result = mask_for_external(text)
    assert value not in result.text
    assert result.kinds.get(kind, 0) >= 1
    assert not result.blocked


@pytest.mark.parametrize("text", [
    "제2006-25호 인정 기능성, 2026-12-16 제조, 1일 2회 500 mg",
    "콘드로이친 1,200 mg, 100% 국산, 1회 1포(3 g)를 물 200 mL에",
    "유통기한 2027.03.31, 비타민 C 100 mg, 1588 kcal",
    "전라도 묵은지 1 kg, 제주 감귤 3 kg, 국산 쌀로 2배 고소하게",  # 원산지는 심의 정보
    "Sera Jung, In Min Hwang의 논문으로 확인한 효과",  # 표시 없는 이름(논문 저자)은 광고 주장의 일부
    "선생님이 추천한 두유, 사장님이 직접 담근 김치, 고객님께 드리는 선물",
    "대표 메뉴 김치찌개",
    "시스템 키친에서 만든 수제 잼 250 g",
])
def test_keeps_review_information(text):
    result = mask_for_external(text)
    assert result.text == text and not result.masked and not result.blocked


def test_confidential_mark_blocks():
    result = mask_for_external("대외비 자료: 신제품 단가표")
    assert result.blocked and result.text == ""


def test_llm_receives_masked_text_and_cache_has_no_raw_value(tmp_path):
    hyp, client = _hypothesizer(tmp_path, {"suspects": []})
    llm_fallback_queries("상담 010-9876-5432, 관절에 좋은 상어연골", "GENERAL_FOOD", [], set(), hyp)
    sent = client.calls[0]["messages"][-1]["content"]
    assert "010-9876-5432" not in sent and "[전화번호]" in sent and "상어연골" in sent
    assert "010-9876-5432" not in (tmp_path / "cache.jsonl").read_text(encoding="utf-8")
    assert hyp.masked == 1


def test_clean_text_is_sent_unchanged(tmp_path):
    hyp, client = _hypothesizer(tmp_path, {"suspects": []})
    llm_fallback_queries("국산 아카시아 벌꿀 1 kg", "GENERAL_FOOD", [], set(), hyp)
    assert "광고 문구: 국산 아카시아 벌꿀 1 kg\n" in client.calls[0]["messages"][-1]["content"]
    assert hyp.masked == 0


def test_blocked_text_is_not_sent_and_falls_back_to_rules(tmp_path):
    hyp, client = _hypothesizer(tmp_path, {"suspects": [{"code": "1-가", "reason": "a"}]})
    rules = [LegalQuery("ingredient_confusion", "원재료 효능 오인")]
    out = llm_fallback_queries("사내 기밀 단가표 포함, 여주차", "GENERAL_FOOD", rules, set(), hyp)
    assert out == rules and client.calls == []
    assert hyp.blocked == 1 and hyp.failures == 1
    assert not (tmp_path / "cache.jsonl").exists() or "단가표" not in json.dumps(
        (tmp_path / "cache.jsonl").read_text(encoding="utf-8"), ensure_ascii=False)


class FakeNer:
    """NER 모델 대신: 정해 둔 이름을 사람(PS)으로 돌려준다."""

    def __init__(self, names, score=0.97):
        self.names, self.score = names, score

    def __call__(self, text):
        found = []
        for name in self.names:
            start = text.find(name)
            if start >= 0:
                found.append({"entity_group": "PS", "score": self.score, "start": start, "end": start + len(name)})
        return found


def test_ner_masks_names_without_label():
    from collections import Counter
    from src.guardrail.external_mask import _mask_ner_names
    counts = Counter()
    out = _mask_ner_names("김민지가 매일 아침 추천하는 양파즙", counts, ner=FakeNer(["김민"]))  # 잘린 토큰도 이름 전체를 가린다
    assert out == "[이름]가 매일 아침 추천하는 양파즙" and counts["PERSON_NAME_NER"] == 1


@pytest.mark.parametrize("text, names, score", [
    ("김진경, 조승화, 김은지의 논문 「누룩비율」", ["조승화"], 0.97),  # 논문 저자 나열
    ("이헌주·황인경의 「두부의 질감」", ["이헌주"], 0.97),
    ("시중 제품보다 바삭한 김부각", ["김부각"], 0.5),  # 점수가 낮은 음식 이름
    ("Sera Jung의 논문", ["Sera Jung"], 0.97),  # 한글 이름이 아님
])
def test_ner_keeps_authors_and_low_confidence(text, names, score):
    from collections import Counter
    from src.guardrail.external_mask import _mask_ner_names
    counts = Counter()
    assert _mask_ner_names(text, counts, ner=FakeNer(names, score)) == text and not counts


def test_ner_off_by_default(monkeypatch):
    monkeypatch.delenv("AGENT_MASK_NER", raising=False)
    assert mask_for_external("김민지가 추천하는 양파즙").text == "김민지가 추천하는 양파즙"


def test_ner_missing_model_falls_back_to_rules(monkeypatch, tmp_path):
    from src.guardrail import ner_names
    monkeypatch.setenv("AGENT_MASK_NER", "on")
    monkeypatch.setenv("AGENT_MASK_NER_MODEL", str(tmp_path / "없는 모델"))
    ner_names._reset_for_tests()
    try:
        result = mask_for_external("예금주 김민지, 김민지가 추천하는 양파즙")
        assert result.text == "예금주 [이름], 김민지가 추천하는 양파즙"  # 규칙만 적용
    finally:
        ner_names._reset_for_tests()
