"""판정·추천 요청 본문: 반복 억제 값(frequency_penalty)은 로컬 모델 요청에만, 값을 줄 때만 넣는다."""

from src.supervisor.model_http import chat_payload

MESSAGES = [{"role": "user", "content": "x"}]


def test_frequency_penalty_is_added_only_when_given():
    assert "frequency_penalty" not in chat_payload("http://pod/v1", "m", MESSAGES, {}, "s", 512)
    assert chat_payload("http://pod/v1", "m", MESSAGES, {}, "s", 512, 0.5)["frequency_penalty"] == 0.5


def test_openai_request_never_gets_frequency_penalty():
    assert "frequency_penalty" not in chat_payload("https://api.openai.com/v1", "m", MESSAGES, {}, "s", 512, 0.5)
