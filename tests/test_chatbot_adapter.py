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


def test_openai_payload_carries_only_report_fields_needed_for_suggestions():
    import json
    from types import SimpleNamespace

    from src.supervisor.chatbot_agent import OpenAIRecommendationGenerator

    sent = []

    def create(**kwargs):
        sent.append(kwargs["messages"][-1]["content"])
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content='{"suggestions": []}'))])

    generator = object.__new__(OpenAIRecommendationGenerator)
    generator.model = "mock"
    generator.client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))
    report = {"runId": "run_1", "version": 1, "decision": "UNSUITABLE", "reviewedText": "원문",
              "findings": [{"text": "원문", "rationale": "이유", "violationCode": "1-나",
                            "sources": [{"title": "별표", "reference": "제1호", "chunkId": "c1", "lawText": "법령 원문"}],
                            "candidateAudit": {"rejected": [{"score": 0.1234567890123456, "requestId": "run_1:s1"}]},
                            "evidencePaths": [["c1"]]}]}
    request = SimpleNamespace(emphasis_points=[], base_copy=None, additional_product_info={},
                              product_category="GENERAL_FOOD", main_ingredients=["여주"], legal_opinion=None)
    list(generator(request, SimpleNamespace(original_copy="원문", report=report), ()))

    latest = json.loads(sent[0])["latestReport"]  # 마스킹이 점수 숫자를 건드려 본문이 깨지면 안 된다
    assert latest["findings"][0] == {"text": "원문", "decision": None, "rationale": "이유", "violationCode": "1-나",
                                     "sources": ["별표 제1호"], "alternativeText": None}
    for hidden in ("candidateAudit", "evidencePaths", "chunkId", "requestId", "lawText", "run_1"):
        assert hidden not in sent[0]
