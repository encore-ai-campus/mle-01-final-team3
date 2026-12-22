"""추천 문구 가짜 Agent (AI 추천 문구 창 확인용). 로컬 개발(APP_ENV=local)에서만 실행된다.

진짜 Agent 대신 AGENT_URL의 포트에서 작업 요청을 받고, 정해진 결과를 완료 통지로 돌려준다.
심의·재심의는 항상 부적합 보고서를 보낸다 (적합이면 법무 검토 요청과 알림이 생기기 때문).
문구·보고서 앞에는 [테스트]가 붙는다.

실행 (src/backend 에서, 진짜 Agent 접수 서버는 끈 상태로):
    uv run python -m app.mock_agent_suggest_dev            # auto: 고른 내용에 필요한 제품 정보가 없으면 info, 있으면 three
    uv run python -m app.mock_agent_suggest_dev three      # 추천 문구 3개
    uv run python -m app.mock_agent_suggest_dev one        # 1개만 통과 (제외 사유 2개)
    uv run python -m app.mock_agent_suggest_dev info       # 제품 정보 부족
    uv run python -m app.mock_agent_suggest_dev unsafe     # 통과한 문구 없음
    uv run python -m app.mock_agent_suggest_dev privacy    # 가드레일 거절: 개인정보
    uv run python -m app.mock_agent_suggest_dev harmful    # 가드레일 거절: 유해
    uv run python -m app.mock_agent_suggest_dev failed     # 시스템 오류 (다시 시도 가능)
    uv run python -m app.mock_agent_suggest_dev silent     # 추천 결과를 안 보냄 → 180초 뒤 시간 초과
"""

import sys
import threading
import time
from datetime import datetime, timezone
from urllib.parse import urlparse

import httpx
from fastapi import FastAPI, Header, HTTPException

from app.core.config import settings

MODES = ("auto", "three", "one", "info", "unsafe", "privacy", "harmful", "failed", "silent")
STEP_SECONDS = 1.5  # 생성 중 화면을 볼 수 있게 단계마다 잠깐 쉰다
TEST_MARK = "[테스트]"

LABEL = {
    "MAIN_INGREDIENT": "주원료", "APPROVED_FUNCTION": "인정 기능성", "PRODUCT_FEATURE": "제품 특징",
    "INTAKE_METHOD": "섭취 방법", "ORIGIN_MANUFACTURING": "원산지·제조 정보",
}  # fmt: skip
# 강조할 내용 → 있어야 하는 제품 정보
NEEDS = {
    "원재료": "MAIN_INGREDIENT", "맛": "PRODUCT_FEATURE", "섭취 편의": "INTAKE_METHOD",
    "제조 방식": "ORIGIN_MANUFACTURING", "제품 특징": "PRODUCT_FEATURE", "인정 기능성": "APPROVED_FUNCTION",
}  # fmt: skip
REJECT_MESSAGE = {
    "privacy": "개인정보가 포함된 입력은 처리할 수 없습니다.",
    "harmful": "부적절한 내용이 포함된 입력은 처리할 수 없습니다.",
}

app = FastAPI(title="추천 문구 가짜 Agent (개발용)")
app.state.mode = "auto"


def missing_info(job: dict) -> list[str]:
    known = set(job.get("additionalProductInfo") or {}) | set(job.get("skippedInfo") or [])  # 뺀 정보는 다시 묻지 않는다
    if job.get("mainIngredients"):
        known.add("MAIN_INGREDIENT")
    codes = [NEEDS[point] for point in job.get("emphasisPoints") or []]
    return [code for code in dict.fromkeys(codes) if code not in known]


def suggestion(job: dict, mode: str) -> dict:
    missing = missing_info(job)
    if mode == "auto":
        mode = "info" if missing else "three"
    result = {"outcome": "SUGGESTED", "reason": "문제가 된 표현을 빼고 제품 정보 중심으로 바꿨습니다.", "items": [], "neededInfo": [], "excluded": []}
    excluded = [{"reason": "효능을 단정하는 표현이 있습니다."}, {"reason": "확인되지 않은 제품 정보가 있습니다."}]
    if mode == "info":
        needed = [{"code": c, "label": LABEL[c], "reason": f"{LABEL[c]} 정보가 필요합니다."} for c in missing or ["MAIN_INGREDIENT"]]
        return {**result, "outcome": "NEEDS_INFO", "reason": "제품 정보가 부족합니다.", "neededInfo": needed}
    if mode == "unsafe":
        return {**result, "outcome": "SUGGESTION_UNSAFE", "reason": "검증을 통과한 문구가 없습니다.", "excluded": excluded}
    points = job.get("emphasisPoints") or []
    focus = f"{', '.join(points)} 강조" if points else "기본 소개"
    start = len(job.get("previousSuggestions") or [])  # 이어서 추천받아도 앞선 문구와 겹치지 않게 번호를 잇는다
    based = " 바탕 문구를 이어서 다듬었습니다." if job.get("baseCopy") else ""
    result["items"] = [
        {"text": f"{TEST_MARK} {job['title']} 추천 문구 {start + i} · {focus}", "reason": f"문제가 된 표현을 뺐습니다.{based}"}
        for i in range(1, 2 if mode == "one" else 4)
    ]
    result["excluded"] = excluded if mode == "one" else []
    return result


def report(job: dict) -> dict:
    return {
        "decision": "UNSUITABLE",
        "summary": f"{TEST_MARK} 가짜 Agent가 보낸 부적합 보고서입니다.",
        "improvementNote": "문제가 된 표현을 빼 주세요.",
        "findings": [{
            "sentenceId": "s1", "text": job["text"], "decision": "UNSUITABLE",
            "rationale": f"{TEST_MARK} 화면 확인용 고정 판단입니다.", "violationCode": "3",
            "sources": [{"title": "식품 등의 표시·광고에 관한 법률", "reference": "제8조 제1항", "url": None}],
            "referenceCases": [], "alternativeText": None,
        }],
    }  # fmt: skip


def completion(job: dict, mode: str) -> dict | None:
    """작업 하나의 완료 통지 본문. 보내지 않을 때는 None."""
    body = {"schemaVersion": "1.0", "reviewId": job["reviewId"], "runStatus": "SUCCEEDED"}
    if job["stage"] != "RA_SUGGEST":
        return {**body, "report": report(job)}
    if mode == "silent":
        return None
    if mode == "failed":
        error = {"code": "MODEL_FAILED", "message": "추천 문구를 만들지 못했습니다. 다시 시도해 주세요.", "retryable": True}
        return {**body, "runStatus": "FAILED", "error": error}
    if mode in REJECT_MESSAGE:
        return {**body, "reply": {"type": "REJECTED", "reason": mode.upper(), "message": REJECT_MESSAGE[mode]}}
    return {**body, "suggestion": suggestion(job, mode)}


def progress_events(job: dict) -> list[dict]:
    """추천 진행 기록. 문구 검증은 문구마다 하나씩 보낸다 (1/3 → 2/3 → 3/3)."""
    findings = (job.get("baseReport") or {}).get("findings") or []
    expressions = [f["text"] for f in findings if f["decision"] == "UNSUITABLE"]
    steps = [
        ("ACCEPTED", "DONE", None),
        ("SUGGEST_ANALYZING", "STARTED", {"expressions": expressions}),
        ("SUGGEST_WRITING", "STARTED", {"count": 3}),
        *(("SUGGEST_CHECKING", "STARTED", {"current": i, "total": 3}) for i in (1, 2, 3)),
    ]
    return [{"seq": seq, "step": step, "status": status, "data": data} for seq, (step, status, data) in enumerate(steps, 1)]


def post(job: dict, path: str, body: dict) -> None:
    url = f"{settings.public_base_url.rstrip('/')}/internal/v1/review-runs/{job['runId']}/{path}"
    try:
        resp = httpx.post(url, json=body, headers={"Authorization": f"Bearer {settings.agent_token}"}, timeout=10)
        print(f"[mock-suggest] {path} runId={job['runId']} → HTTP {resp.status_code}", flush=True)
        if resp.status_code != 200:
            print(f"[mock-suggest] 응답 본문: {resp.text}", flush=True)
    except httpx.HTTPError as exc:
        print(f"[mock-suggest] {path} 실패 runId={job['runId']}: {exc}", flush=True)


def process(job: dict, mode: str) -> None:
    if job["stage"] == "RA_SUGGEST":
        for event in progress_events(job):
            post(job, "events", {"events": [{**event, "occurredAt": datetime.now(timezone.utc).isoformat()}]})
            time.sleep(STEP_SECONDS)
    body = completion(job, mode)
    if body is None:
        print("[mock-suggest] silent 모드라 결과를 보내지 않습니다.", flush=True)
    else:
        post(job, "completion", body)


@app.post("/internal/v1/review-jobs", status_code=202)
def receive_job(job: dict, authorization: str | None = Header(default=None)):
    if authorization != f"Bearer {settings.agent_token}":
        raise HTTPException(401, "토큰이 맞지 않습니다.")
    print(f"[mock-suggest] 작업 받음 runId={job['runId']} stage={job['stage']} 강조={job.get('emphasisPoints')}", flush=True)
    threading.Thread(target=process, args=(job, app.state.mode), daemon=True).start()
    return {"runId": job["runId"], "status": "ACCEPTED"}


def main() -> int:
    import uvicorn  # 서버를 켤 때만 필요하다. 테스트 환경(CI)에는 설치돼 있지 않다

    mode = sys.argv[1] if len(sys.argv) > 1 else "auto"
    if settings.app_env != "local":
        print(f"APP_ENV=local에서만 실행할 수 있습니다. (지금: {settings.app_env})", file=sys.stderr)
        return 1
    if not settings.agent_token:
        print(".env에 AGENT_TOKEN이 비어 있습니다. 백엔드와 같은 값을 넣어 주세요.", file=sys.stderr)
        return 1
    if mode not in MODES:
        print(f"모드는 {', '.join(MODES)} 중 하나입니다. (지금: {mode})", file=sys.stderr)
        return 1
    app.state.mode = mode
    port = urlparse(settings.agent_url).port or 9000
    print(f"[mock-suggest] 모드={mode}, 포트={port}. 끄려면 Ctrl+C", flush=True)
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")
    return 0


if __name__ == "__main__":
    sys.exit(main())
