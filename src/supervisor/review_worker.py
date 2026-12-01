"""지정된 Agent 심의 작업 한 건을 처리하고 완료 통지를 전송한다."""

import argparse
import logging
import os
from collections.abc import Callable
from pathlib import Path
from urllib.parse import quote

import httpx
from dotenv import load_dotenv

from .fixed_review import Judge, ModelUnavailable, evaluate, failure, judge_with_http
from .review_jobs import ReviewJobStore, job_database_url


ROOT = Path(__file__).resolve().parents[2]
DEFAULT_SNAPSHOT = ROOT / "data" / "agent_contract" / "natural_honey_fixed_evidence.json"
logger = logging.getLogger(__name__)


def run_one(store: ReviewJobStore, run_id: str, snapshot: Path, judge: Judge,
            notify: Callable[[str, dict], None]) -> bool:
    completion = store.pending_completion(run_id)
    if completion is None:
        job = store.claim_review(run_id)
        if job is None:
            return False

        completion = evaluate(job, snapshot, judge)
        if not store.mark_completed(run_id, completion["runStatus"], completion):
            raise RuntimeError("심의 실행 결과를 저장하지 못했습니다.")

    try:
        notify(run_id, completion)
    except httpx.HTTPStatusError as exc:
        if exc.response.status_code != 422 or completion["runStatus"] != "SUCCEEDED":
            raise
        # 백엔드 보고서 검증(422)을 통과하지 못한 결과. fieldErrors는 로그에만 남긴다
        logger.warning("심의 실패 runId=%s code=INVALID_MODEL_OUTPUT 원인=백엔드 422 %s", run_id, exc.response.text[:1000])
        rejected = {
            "schemaVersion": completion["schemaVersion"], "reviewId": completion["reviewId"], "runStatus": "FAILED",
            "error": failure("INVALID_MODEL_OUTPUT"),
        }
        store.replace_rejected_report(run_id, completion, rejected)
        pending = store.pending_completion(run_id)
        if pending is not None:
            notify(run_id, pending)
    store.mark_delivered(run_id)
    return True


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run_id")
    parser.add_argument("--snapshot", type=Path, default=DEFAULT_SNAPSHOT)
    parser.add_argument("--env-file", type=Path, default=ROOT / "src" / "backend" / ".env")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    load_dotenv(args.env_file)

    token = os.environ.get("AGENT_TOKEN")
    if not token:
        parser.error("AGENT_TOKEN이 필요합니다.")
    if not os.environ.get("AGENT_DATABASE_URL"):
        parser.error("AGENT_DATABASE_URL이 필요합니다. 접수 서버와 같은 Agent 전용 DB를 지정하세요.")
    backend_url = os.environ.get("AGENT_BACKEND_BASE_URL", "http://127.0.0.1:8000").rstrip("/")
    model_url = os.environ.get("AGENT_MODEL_BASE_URL")
    model_name = os.environ.get("AGENT_MODEL_NAME")
    model_key = os.environ.get("AGENT_MODEL_API_KEY", "")

    with httpx.Client(timeout=60) as client:
        def judge(job, search):
            if not model_url or not model_name:
                raise ModelUnavailable
            return judge_with_http(client, model_url, model_name, job, search, model_key)

        def notify(run_id: str, payload: dict) -> None:
            response = client.post(
                f"{backend_url}/internal/v1/review-runs/{quote(run_id, safe='')}/completion",
                headers={"Authorization": f"Bearer {token}"}, json=payload, timeout=10,
            )
            response.raise_for_status()
            if response.status_code != 200:
                raise httpx.HTTPStatusError("Backend did not acknowledge the result.", request=response.request, response=response)

        try:
            sent = run_one(ReviewJobStore(job_database_url()), args.run_id, args.snapshot, judge, notify)
        except (httpx.HTTPError, httpx.InvalidURL) as exc:
            status = f" HTTP {exc.response.status_code}" if isinstance(exc, httpx.HTTPStatusError) else ""
            print(f"완료 통지 전송에 실패했습니다.{status} 저장한 결과는 같은 runId로 다시 전송할 수 있습니다.")
            return 1

    print("완료 통지를 전송했습니다." if sent else "처리할 심의 작업이나 보류 중인 완료 통지가 없습니다.")
    return 0 if sent else 1


if __name__ == "__main__":
    raise SystemExit(main())
