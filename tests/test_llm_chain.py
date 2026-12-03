"""LangChain(LCEL) 실행기: 프롬프트 구성, 출력 검증, 토큰 사용량, 실패 처리."""
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage

from src.data_extraction import llm_ner_re as NR
from src.data_extraction import llm_verify as LV
from src.data_extraction.llm_chain import LangChainLLM

CHUNK = {"document_id": "D1", "chunk_id": "D1:C001", "chunk_type": "guide",
         "text": "홍삼은 면역력 증진에 도움을 줄 수 있음으로 표시할 수 있다."}


def _runner(*contents, tokens=(10, 3)):
    msgs = [AIMessage(content=c, usage_metadata={"input_tokens": tokens[0], "output_tokens": tokens[1],
                                                  "total_tokens": sum(tokens)}) for c in contents]
    return LangChainLLM(GenericFakeChatModel(messages=iter(msgs)))


def test_system_prompt_braces_are_not_template_variables():
    runner = _runner()
    prompt = runner.chain(NR.SYSTEM_PROMPT, NR.LLMExtraction).first
    assert prompt.input_variables == ["user_prompt"]
    system, human = prompt.format_messages(user_prompt="질문")
    assert system.content == NR.SYSTEM_PROMPT       # JSON 예시의 중괄호가 그대로 남는다
    assert human.content == "질문"


def test_ner_extraction_goes_through_chain_and_counts_tokens():
    runner = _runner('{"entities":[{"temp_id":"e1","entity_type":"Ingredient","mention":"홍삼",'
                     '"evidence_quote":"홍삼은"}],"relationships":[]}')
    rec = NR.extract(CHUNK, client=runner, model="unused")
    assert [e["mention"] for e in rec["entities"]] == ["홍삼"]
    assert dict(runner.usage) == {"calls": 1, "prompt_tokens": 10, "completion_tokens": 3}


def test_invalid_json_becomes_failed_record():
    rec = NR.extract(CHUNK, client=_runner("JSON 아님"), model="unused")
    assert rec["entities"] == []
    assert any(n.startswith("LLM NER/RE 실패") for n in rec["notes"])


def test_verify_returns_pydantic_verdicts():
    runner = _runner('{"verdicts":[{"candidate":"면역력 강화","verdict":"keep","reason":"광고 문구"}]}')
    resp = LV.verify_with_llm(runner, "unused", "'면역력 강화' 등으로 광고", ["면역력 강화"])
    assert isinstance(resp, LV.VerifyResponse)
    assert resp.verdicts[0].verdict == "keep"
