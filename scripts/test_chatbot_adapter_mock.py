from src.supervisor.chatbot_adapter import ChatbotAdapter
from src.supervisor.chatbot_agent import AgentContext, Candidate, ChatbotAgent


def mock_generator(request, context, previous_suggestions):
    """LLM 대신 추천 문구 3개를 반환한다."""
    return [
        Candidate(
            text="원재료의 특징을 담은 건강 관리 제품",
            reason="효능을 단정하지 않고 원재료 중심으로 표현했습니다.",
        ),
        Candidate(
            text="일상 속 건강 관리를 위한 제품",
            reason="질병 치료를 암시하는 표현을 제거했습니다.",
        ),
        Candidate(
            text="간편하게 섭취할 수 있는 건강 관리 제품",
            reason="섭취 편의성을 중심으로 표현했습니다.",
        ),
    ]


def mock_verifier(candidate, request, context):
    """기존 Supervisor 검증기를 대신하는 Mock이다."""
    if "치료" in candidate.text or "효과" in candidate.text:
        return False, "치료·효능을 직접 암시하는 표현입니다."
    return True, ""


def send_completion(run_id, payload):
    print("\n[완료 통지]")
    print(f"runId: {run_id}")
    print(payload)


def send_progress(run_id, step):
    print(f"[진행 이벤트] runId={run_id}, step={step}")


def main():
    job = {
        "schemaVersion": "1.0",
        "runId": "run_mock_001",
        "reviewId": "review_mock_001",
        "stage": "RA_SUGGEST",

        "text": "혈당 관리에 효과가 있는 여주 제품",
        "baseReport": {
            "version": 1,
            "decision": "UNSUITABLE",
            "reviewedText": "혈당 관리에 효과가 있는 여주 제품",
            "summary": "효능을 직접적으로 표현했습니다.",
        },

        "emphasisPoints": ["원재료", "맛"],
        "baseCopy": None,
        "previousSuggestions": [],
        "additionalProductInfo": {
            "MAIN_INGREDIENT": "여주",
            "PRODUCT_FEATURE": "분말 제품",
        },
    }

    agent = ChatbotAgent(
        generator=mock_generator,
        verifier=mock_verifier,
        timeout_seconds=180,
        regeneration_budget_seconds=90,
        max_rounds=3,
    )

    adapter = ChatbotAdapter(agent)

    result = adapter.run_job(
        job,
        run_id=job["runId"],
        send_completion=send_completion,
        send_progress=send_progress,
    )

    print("\n[최종 결과]")
    print(result)


if __name__ == "__main__":
    main()
