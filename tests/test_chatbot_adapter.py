from src.supervisor.chatbot_adapter import ChatbotAdapter
from src.supervisor.chatbot_agent_schema import ChatbotRequest, ChatbotResponse, ReviewSnapshot, SuggestionResult, SuggestionItem


def request():
    return ChatbotRequest(
        schemaVersion="1.0",
        reviewId="rev_1",
        conversationId="rev_1",
        message="추천 문구를 만들어 주세요",
        clientMessageId="run_1",
        userContext={"userId": "agent", "role": "reviewer"},
    )


def response(suggestion):
    return ChatbotResponse(
        schemaVersion="1.0",
        conversationId="rev_1",
        messageId="run_1",
        intent="REWRITE_COPY",
        answer="추천 결과입니다.",
        suggestion=suggestion,
        reviewState=ReviewSnapshot(reportVersion=1, decision="UNSUITABLE"),
    )


def test_suggested_result_is_converted_to_legacy_completion_shape():
    result = response(SuggestionResult(
        outcome="SUGGESTED",
        reason="검증된 추천입니다.",
        items=[SuggestionItem(text="안전한 추천 문구", reason="위반 표현 제거")],
    ))

    assert ChatbotAdapter.to_completion(result, request()) == {
        "schemaVersion": "1.0",
        "reviewId": "rev_1",
        "runStatus": "SUCCEEDED",
        "suggestion": {"text": "안전한 추천 문구", "rationale": "위반 표현 제거"},
    }


def test_single_suggestion_with_exclusions_keeps_structured_result():
    result = response(SuggestionResult(
        outcome="SUGGESTED",
        reason="제품 정보 중심으로 바꿨습니다.",
        items=[SuggestionItem(text="여주를 원료로 만든 여주즙", reason="원료 설명")],
        excluded=[{"reason": "효능으로 읽힐 수 있는 표현이 있습니다."},
                  {"reason": "효능으로 읽힐 수 있는 표현이 있습니다."}],
    ))

    completion = ChatbotAdapter.to_completion(result, request())
    assert len(completion["suggestion"]["items"]) == 1
    assert len(completion["suggestion"]["excluded"]) == 2


def test_non_suggested_result_keeps_chatbot_contract():
    result = response(SuggestionResult(
        outcome="NEEDS_INFO",
        reason="제품 정보가 필요합니다.",
        neededInfo=[{"code": "MAIN_INGREDIENT", "label": "주원료", "reason": "주원료를 알려 주세요."}],
    ))

    completion = ChatbotAdapter.to_completion(result, request())
    assert completion["suggestion"]["outcome"] == "NEEDS_INFO"
    assert completion["suggestion"]["neededInfo"][0]["code"] == "MAIN_INGREDIENT"
