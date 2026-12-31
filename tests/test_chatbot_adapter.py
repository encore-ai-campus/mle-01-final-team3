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


IDS = {"reviewId": "rev_1", "runId": "run_1"}  # 챗봇 요청 형식의 필수 칸 (reviewId·conversationId·clientMessageId)


def test_request_and_context_ignore_fields_not_checked_by_input_guardrail():
    job = {
        **IDS,
        "stage": "RA_SUGGEST",
        "message": "조작된 요청",
        "baseCopy": "검토할 문구",
        "text": "원문 문구",
        "citations": ["조작 인용"],
        "baseReport": {"reviewedText": "검토할 문구"},
    }

    req = ChatbotAdapter.request_from_job(job)
    context = ChatbotAdapter.context_from_job(job)
    assert req.message == "검토할 문구"
    assert context.citations == []


def test_previous_suggestions_from_backend_are_kept_for_dedup():
    # 백엔드가 보내는 이전 추천 문구(최종 검증을 통과한 Agent 문구)는 같은 문구를 다시 추천하지 않는 데 쓴다
    req = ChatbotAdapter.request_from_job({**IDS, "text": "원문", "previousSuggestions": ["이전 추천"]})
    assert req.previous_suggestions == ["이전 추천"]


def test_skipped_info_keeps_only_known_codes():
    req = ChatbotAdapter.request_from_job({**IDS, "text": "원문",
                                           "skippedInfo": ["ORIGIN_MANUFACTURING", "아무 글", 3, "INTAKE_METHOD"]})
    assert req.skipped_info == ["INTAKE_METHOD", "ORIGIN_MANUFACTURING"]


def test_request_message_uses_base_copy_then_text_then_default():
    assert ChatbotAdapter.request_from_job({**IDS, "baseCopy": "기본 문구", "text": "원문"}).message == "기본 문구"
    assert ChatbotAdapter.request_from_job({**IDS, "text": "원문"}).message == "원문"
    assert ChatbotAdapter.request_from_job(IDS).message == "심의 추천 문구를 생성해 주세요."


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
        neededInfo=[{"code": "MAIN_INGREDIENT", "label": "원재료", "reason": "원재료를 알려 주세요."}],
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


def test_openai_generator_streams_drafts_when_listener_is_set(monkeypatch):
    """streaming_drafts 안에서는 stream=True로 받으며 만드는 중인 문구를 넘기고, 다 받은 뒤 같은 후보를 돌려준다."""
    from types import SimpleNamespace

    from src.supervisor import chatbot_agent
    from src.supervisor.chatbot_agent import OpenAIRecommendationGenerator, streaming_drafts

    monkeypatch.setattr(chatbot_agent, "DRAFT_INTERVAL_SECONDS", 0)
    pieces = ['{"suggestions": [{"text": "여주로', ' 만든 즙", "reason": "효능 삭제"}', ', {"text": "둘째"', ', "reason": "이유"}]}']
    calls = []

    def create(**kwargs):
        calls.append(kwargs)
        chunks = [SimpleNamespace(choices=[SimpleNamespace(delta=SimpleNamespace(content=p))], usage=None) for p in pieces]
        return iter(chunks + [SimpleNamespace(choices=[], usage={"prompt_tokens": 10, "completion_tokens": 5})])

    generator = object.__new__(OpenAIRecommendationGenerator)
    generator.model = "mock"
    generator.client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))
    request = SimpleNamespace(emphasis_points=[], base_copy=None, additional_product_info={},
                              product_category="GENERAL_FOOD", main_ingredients=["여주"], legal_opinion=None)
    drafts = []
    with streaming_drafts(drafts.append):
        result = list(generator(request, SimpleNamespace(original_copy="원문", report=None), ()))

    assert calls[0]["stream"] is True and calls[0]["stream_options"] == {"include_usage": True}
    assert drafts[0] == ["여주로"] and drafts[-1] == ["여주로 만든 즙", "둘째"]
    assert [(c.text, c.reason) for c in result] == [("여주로 만든 즙", "효능 삭제"), ("둘째", "이유")]

    calls.clear()
    generator.client.chat.completions.create = lambda **kw: calls.append(kw) or SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(content='{"suggestions": []}'))])
    list(generator(request, SimpleNamespace(original_copy="원문", report=None), ()))
    assert "stream" not in calls[0]  # 감싸지 않으면 예전처럼 한 번에 받는다
