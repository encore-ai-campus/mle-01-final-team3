"""적합 재생 Agent (법무 화면 확인용). 로컬 개발(APP_ENV=local)에서만 실행된다.

진짜 Agent 대신 9000번 포트에서 작업 요청을 받는다. 예전에 실제로 돌았던 심의 1건의 진행 기록(탐색 경로)을
DB에서 읽어 새 실행에 차례로 다시 보내고, 판정만 "적합"으로 바꿔 완료 통지를 보낸다.
적합 판정이 실제로 잘 안 나올 때, 적합 보고서 → 법무 검토 → [AI 탐색 과정] 화면을 확인하는 데 쓴다.

실행 (src/backend 에서, 진짜 Agent 접수 서버는 끈 상태로):
    uv run python -m app.mock_agent_replay_dev             # 진행 기록이 있는 가장 최근 실행을 재생
    uv run python -m app.mock_agent_replay_dev run_073     # 이 실행의 기록을 재생

보고서 요약·사유 앞에는 [테스트]가 붙는다. 기록은 원래 실행에서 읽기만 하고 고치지 않는다.
"""

import sys
import threading
import time
from datetime import datetime, timezone
from urllib.parse import urlparse

import httpx
import uvicorn
from fastapi import FastAPI, Header, HTTPException
from sqlalchemy import func, select

from app.core.config import settings
from app.core.db import SessionLocal
from app.models import Report, ReviewRunEvent

SOURCE_RUN = sys.argv[1] if len(sys.argv) > 1 else ""
TEST_MARK = "[테스트] "
# 진짜 Agent처럼 단계마다 잠깐 쉰다 (초)
PAUSE = {"ACCEPTED": 0.5, "QUERY_EXPANDED": 1.5, "CANDIDATES_FOUND": 1.0, "LEGAL_TRACE": 1.0,
         "EVIDENCE_SELECTED": 0.5, "JUDGING": 4.0, "JUDGED": 1.0}

app = FastAPI(title="적합 재생 Agent (개발용)")


def pick_source() -> str:
    """재생할 실행: 지정한 것, 없으면 판정 기록과 보고서가 모두 있는 가장 최근 실행."""
    if SOURCE_RUN:
        return SOURCE_RUN
    with SessionLocal() as db:
        judged = select(ReviewRunEvent.run_id).where(ReviewRunEvent.step == "JUDGED")
        latest = (select(ReviewRunEvent.run_id).where(ReviewRunEvent.run_id.in_(judged),
                                                      ReviewRunEvent.run_id.in_(select(Report.run_id)))
                  .group_by(ReviewRunEvent.run_id).order_by(func.max(ReviewRunEvent.received_at).desc()).limit(1))
        run_id = db.scalar(latest)
    if not run_id:
        raise RuntimeError("재생할 실행이 없습니다. 진짜 Agent로 심의를 한 번 돌린 뒤 다시 실행해 주세요.")
    return run_id


def load_source(run_id: str) -> tuple[list[dict], Report]:
    with SessionLocal() as db:
        rows = db.scalars(select(ReviewRunEvent).where(ReviewRunEvent.run_id == run_id).order_by(ReviewRunEvent.seq)).all()
        report = db.get(Report, run_id)
        if not rows or report is None:
            raise RuntimeError(f"{run_id}에 진행 기록이나 보고서가 없습니다.")
        db.expunge(report)
        events = [{"seq": r.seq, "step": r.step, "kind": r.kind, "status": r.status, "data": r.data} for r in rows]
    return events, report


def as_suitable(event: dict) -> dict:
    if event["step"] == "JUDGED" and isinstance(event.get("data"), dict):
        event = {**event, "data": {**event["data"], "decision": "SUITABLE", "violationCode": None}}
    return event


def suitable_report(source: Report, text: str) -> dict:
    findings = [{**f, "text": text if len(source.findings) == 1 else f.get("text"), "decision": "SUITABLE",
                 "violationCode": None, "rationale": TEST_MARK + str(f.get("rationale") or ""), "alternativeText": None}
                for f in source.findings]
    return {"decision": "SUITABLE", "summary": TEST_MARK + "판정만 적합으로 바꾼 확인용 보고서입니다.",
            "improvementNote": None, "findings": findings}


def post(url: str, body: dict) -> httpx.Response:
    return httpx.post(url, json=body, headers={"Authorization": f"Bearer {settings.agent_token}"}, timeout=10)


def replay(job: dict) -> None:
    run_id = job["runId"]
    base = f"{settings.public_base_url.rstrip('/')}/internal/v1/review-runs/{run_id}"
    try:
        source = pick_source()
        events, report = load_source(source)
        print(f"[replay-agent] {source}의 기록 {len(events)}건을 {run_id}로 재생합니다.", flush=True)
        # 단계별로 묶어 보낸다 (한 번에 최대 50건)
        groups: list[list[dict]] = []
        for event in events:
            if groups and groups[-1][0]["step"] == event["step"] and len(groups[-1]) < 50:
                groups[-1].append(event)
            else:
                groups.append([event])
        for group in groups:
            time.sleep(PAUSE.get(group[0]["step"], 0.5))
            now = datetime.now(timezone.utc).isoformat()
            body = [{k: v for k, v in {**as_suitable(e), "occurredAt": now}.items() if v is not None} for e in group]
            resp = post(f"{base}/events", {"events": body})
            rejected = resp.json().get("rejected") if resp.status_code == 200 else resp.text
            print(f"[replay-agent] {group[0]['step']} {len(group)}건 → HTTP {resp.status_code}"
                  f"{f' 거절 {rejected}' if rejected else ''}", flush=True)
        resp = post(f"{base}/completion", {"schemaVersion": "1.0", "reviewId": job["reviewId"], "runStatus": "SUCCEEDED",
                                           "report": suitable_report(report, job.get("text") or report.reviewed_text)})
        print(f"[replay-agent] 완료 통지 runId={run_id} → HTTP {resp.status_code}", flush=True)
        if resp.status_code != 200:
            print(f"[replay-agent] 응답 본문: {resp.text}", flush=True)
    except (httpx.HTTPError, RuntimeError) as exc:
        print(f"[replay-agent] 재생 실패 runId={run_id}: {exc}", flush=True)


@app.post("/internal/v1/review-jobs", status_code=202)
def receive_job(job: dict, authorization: str | None = Header(default=None)):
    if authorization != f"Bearer {settings.agent_token}":
        raise HTTPException(401, "토큰이 맞지 않습니다.")
    print(f"[replay-agent] 작업 받음 runId={job.get('runId')} stage={job.get('stage')}", flush=True)
    if job.get("stage") == "RA_SUGGEST":
        print("[replay-agent] RA_SUGGEST(추천 문구)는 지원하지 않습니다.", flush=True)
    else:
        threading.Thread(target=replay, args=(job,), daemon=True).start()
    return {"runId": job.get("runId"), "status": "ACCEPTED"}


def main() -> int:
    if settings.app_env != "local":
        print(f"적합 재생 Agent는 APP_ENV=local에서만 실행할 수 있습니다. (지금: {settings.app_env})", file=sys.stderr)
        return 1
    if not settings.agent_token:
        print(".env에 AGENT_TOKEN이 비어 있습니다. 백엔드와 같은 값을 넣어 주세요.", file=sys.stderr)
        return 1
    port = urlparse(settings.agent_url).port or 9000
    print(f"[replay-agent] 포트={port}, 재생할 실행={SOURCE_RUN or '가장 최근'}", flush=True)
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")
    return 0


if __name__ == "__main__":
    sys.exit(main())
