from src.supervisor.chatbot_adapter import ChatbotAdapter
from src.supervisor.chatbot_agent_schema import ChatbotRequest, ChatbotResponse, ReviewSnapshot, SuggestionItem, SuggestionResult


def test_chatbot_suggested_result_matches_backend_legacy_completion_contract():
    request = ChatbotRequest(
        schemaVersion="1.0", reviewId="rev_backend", conversationId="rev_backend",
        message="추천 문구", clientMessageId="run_backend",
        userContext={"userId": "agent", "role": "reviewer"},
    )
    result = ChatbotResponse(
        schemaVersion="1.0", conversationId="rev_backend", messageId="run_backend",
        intent="REWRITE_COPY", answer="완료",
        suggestion=SuggestionResult(
            outcome="SUGGESTED", reason="검증 완료",
            items=[SuggestionItem(text="안전한 문구", reason="위반 표현 제거")],
        ),
        reviewState=ReviewSnapshot(reportVersion=1, decision="UNSUITABLE"),
    )

    assert ChatbotAdapter.to_completion(result, request)["suggestion"] == {
        "text": "안전한 문구", "rationale": "위반 표현 제거"
    }
