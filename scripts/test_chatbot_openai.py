from src.supervisor.chatbot_adapter import ChatbotAdapter
from src.supervisor.chatbot_agent import (
    AgentContext,
    ChatbotAgent,
    OpenAIRecommendationGenerator,
    Candidate,
)
from dotenv import load_dotenv
from pathlib import Path
import os

load_dotenv(Path(__file__).resolve().parents[1] / ".env")


def mock_verifier(candidate, request, context):
    """
    실제 Supervisor 검증기를 연결하기 전 사용하는 임시 검증기입니다.
    현재는 모든 후보를 통과시킵니다.
    """
    return True, ""


def send_completion(run_id, payload):
    print("\n[완료 통지]")
    print(f"runId: {run_id}")
    print(payload)


def send_progress(run_id, step):
    print(f"[진행 이벤트] runId={run_id}, step={step}")


def main():
    if not os.getenv("OPENAI_API_KEY"):
        raise SystemExit(
            "OPENAI_API_KEY가 없습니다. 프로젝트 루트 .env에 설정하거나 "
            "PowerShell에서 $env:OPENAI_API_KEY=\"...\"를 설정하세요."
        )
    job = {
        "schemaVersion": "1.0",
        "runId": "run_openai_001",
        "reviewId": "review_openai_001",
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

    generator = OpenAIRecommendationGenerator(
        model="gpt-4o-mini",
        timeout_seconds=60,
    )

    agent = ChatbotAgent(
        generator=generator,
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
