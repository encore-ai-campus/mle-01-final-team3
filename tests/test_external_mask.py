"""외부 API로 보내기 전 개인정보 마스킹 (src/guardrail/external_mask.py, 협의 ①)."""
import json
import sys
from types import SimpleNamespace

import pytest

from src.guardrail.external_mask import mask_external


@pytest.mark.parametrize(("text", "expected"), [
    ("담당자 홍길동이 직접 추천합니다", "담당자 홍00이 직접 추천합니다"),
    ("김철수 원장이 개발한 비법", "김00 원장이 개발한 비법"),
    ("이영희님의 생생한 후기", "이00님의 생생한 후기"),
    ("성함: 박민수", "성함: 박00"),
    ("주민번호 900101-1234567", "주민번호 ******-*******"),
    ("카드 1234 5678 9012 3456", "카드 ****-****-****-****"),
    ("문의 010-1234-5678", "문의 010-****-****"),
    ("작성자: 최지우", "작성자: 최00"),
    ("대표자는 정우성", "대표자는 정00"),
    ("박지민 약사 추천", "박00 약사 추천"),
    ("이준호 교수 연구팀", "이00 교수 연구팀"),
    ("김민지씨 후기", "김00씨 후기"),
    ("남궁민수님", "남궁00님"),  # 두 글자 성은 성을 남긴다
])
def test_personal_values_are_masked(text, expected):
    assert mask_external(text)[0] == expected


@pytest.mark.parametrize("text", [
    "서울시 강남구 테헤란로 1",  # 주소는 가리지 않는다 (팀 결정)
    "고객센터 1588-1234",  # 대표번호는 개인정보가 아니다
    "고객님 만족도 1위", "선생님도 추천하는", "어머님 손맛 그대로", "대표 김치 제품", "정관장 홍삼",
    "이 제품은 정말 좋아요",
    # 단서 낱말 앞뒤의 일반 낱말 (2026-12-18에 잘못 가려지던 예)
    "담당자 연락처로 문의", "담당자 이메일 안내", "담당자 정보 확인", "상담사 연결 가능", "신청자 전원 증정",
    "예약자 전용 혜택", "수령인 주소 입력", "성명 기재 필수", "담당자 변경 시",
    "현직 약사가 추천", "전문 약사 상담", "명예 교수 연구", "한의원 원장이 만든", "마케팅 팀장 추천", "공학 박사 개발",
    "홍삼 원장",
    "구독자님께 드리는 혜택", "이용자님 전용", "주문자님 확인", "임금님 수라상", "조상님 지혜", "하느님 감사",
    "석류씨 추출물", "구기자씨", "유자씨 오일", "오미자씨 분말", "모링가씨 오일",
])
def test_ordinary_text_is_left_alone(text):
    assert mask_external(text) == (text, {})


def test_counts_by_kind_without_values():
    masked, counts = mask_external("담당자 홍길동, 010-1234-5678")
    assert counts == {"NAME": 1, "MOBILE": 1} and "홍길동" not in masked


def test_chatbot_openai_request_is_masked(monkeypatch):
    from src.supervisor.chatbot_agent import AgentContext, ChatbotRequest, OpenAIRecommendationGenerator

    sent = []

    def create(**request):
        sent.append(request)
        content = json.dumps({"suggestions": [{"text": "여주 음료", "reason": "이유"}]}, ensure_ascii=False)
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=content))])

    client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))
    monkeypatch.setitem(sys.modules, "openai", SimpleNamespace(OpenAI=lambda **options: client))
    request = ChatbotRequest.model_validate({
        "schemaVersion": "1.0", "reviewId": "r", "conversationId": "r", "message": "추천", "clientMessageId": "c",
        "userContext": {"userId": "u", "role": "reviewer"}, "baseCopy": "김철수 원장이 만든 여주 음료",
        "productCategory": "GENERAL_FOOD", "mainIngredients": ["여주"]})
    context = AgentContext(original_copy="문의 010-1234-5678", report={})
    list(OpenAIRecommendationGenerator()(request, context, ()))
    user = sent[0]["messages"][1]["content"]
    assert "김철수" not in user and "김00 원장" in user and "010-1234-5678" not in user
