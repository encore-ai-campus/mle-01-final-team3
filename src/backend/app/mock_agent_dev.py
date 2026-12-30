"""고정 응답 Agent (로컬 연동 확인용). 로컬 개발(APP_ENV=local)에서만 실행된다.

진짜 Agent 대신 9000번 포트에서 작업 요청을 받고, 정해진 결과를 완료 통지로 돌려준다.
토큰·주소는 백엔드와 같은 최상위 .env 에서 읽으므로 따로 맞출 필요가 없다.

실행 (src/backend 에서):
    uv run python -m app.mock_agent_dev            # 적합 보고서를 보냄 (기본)
    uv run python -m app.mock_agent_dev silent     # 요청만 받고 결과를 안 보냄 → 180초 타임아웃 확인용

연결 실패(AGENT_UNAVAILABLE)를 보려면 이 프로그램을 끈 채로 검토 요청을 보내면 된다.
"""

import sys
import threading
import time
from urllib.parse import urlparse

import httpx
import uvicorn
from fastapi import FastAPI, Header, HTTPException

from app.core.config import settings

MODE = sys.argv[1] if len(sys.argv) > 1 else "suitable"
REPLY_DELAY_SECONDS = 3  # 바로 답하면 RUNNING 상태를 볼 틈이 없어서 잠깐 기다린다

app = FastAPI(title="고정 응답 Agent (개발용)")


def fixed_report(job: dict) -> dict:
    return {
        "decision": "SUITABLE",
        "summary": "고정 응답 Agent가 보낸 테스트 보고서입니다.",
        "improvementNote": None,
        "findings": [
            {
                "sentenceId": "s1",
                "text": job["text"],
                "decision": "SUITABLE",
                "rationale": "연동 확인용 고정 판단입니다.",
                "violationCode": None,
                "sources": [],
                "referenceCases": [],
                "alternativeText": None,
            }
        ],
    }


def send_completion(job: dict) -> None:
    time.sleep(REPLY_DELAY_SECONDS)
    run_id = job["runId"]
    url = f"{settings.public_base_url.rstrip('/')}/internal/v1/review-runs/{run_id}/completion"
    body = {"schemaVersion": "1.0", "reviewId": job["reviewId"], "runStatus": "SUCCEEDED", "report": fixed_report(job)}
    try:
        resp = httpx.post(url, json=body, headers={"Authorization": f"Bearer {settings.agent_token}"}, timeout=10)
        print(f"[mock-agent] 완료 통지 보냄 runId={run_id} → HTTP {resp.status_code}", flush=True)
        if resp.status_code != 200:
            print(f"[mock-agent] 응답 본문: {resp.text}", flush=True)
    except httpx.HTTPError as exc:
        print(f"[mock-agent] 완료 통지 실패 runId={run_id}: {exc}", flush=True)


@app.post("/internal/v1/review-jobs", status_code=202)
def receive_job(job: dict, authorization: str | None = Header(default=None)):
    if authorization != f"Bearer {settings.agent_token}":
        print("[mock-agent] 토큰이 맞지 않아 거절 (401)", flush=True)
        raise HTTPException(401, "토큰이 맞지 않습니다.")
    print(f"[mock-agent] 작업 받음 runId={job.get('runId')} stage={job.get('stage')} mode={MODE}", flush=True)
    if job.get("stage") == "RA_SUGGEST":
        print("[mock-agent] RA_SUGGEST는 지원하지 않아 결과를 보내지 않습니다.", flush=True)
    elif MODE != "silent":
        threading.Thread(target=send_completion, args=(job,), daemon=True).start()
    return {"runId": job.get("runId"), "status": "ACCEPTED"}


def main() -> int:
    if settings.app_env != "local":
        print(f"고정 응답 Agent는 APP_ENV=local에서만 실행할 수 있습니다. (지금: {settings.app_env})", file=sys.stderr)
        return 1
    if not settings.agent_token:
        print(".env에 AGENT_TOKEN이 비어 있습니다. 백엔드와 같은 값을 넣어 주세요.", file=sys.stderr)
        return 1
    if MODE not in ("suitable", "silent"):
        print(f"모드는 suitable 또는 silent만 됩니다. (지금: {MODE})", file=sys.stderr)
        return 1
    port = urlparse(settings.agent_url).port or 9000
    print(f"[mock-agent] 모드={MODE}, 포트={port}", flush=True)
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")
    return 0


if __name__ == "__main__":
    sys.exit(main())
