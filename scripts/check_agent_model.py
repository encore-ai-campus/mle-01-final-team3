"""Agent가 판정 모델(vLLM)을 실제로 부를 수 있는지 운영 코드 그대로 확인한다.

운영 워커(review_worker)와 같은 환경 변수(AGENT_MODEL_BASE_URL·AGENT_MODEL_NAME·AGENT_MODEL_API_KEY)와
같은 호출(fixed_review.judge_with_http, 조건부 응답 스키마 v3)로 판정 한 건을 돌린다. DB·백엔드는 쓰지 않는다.

  1. 인증: 키 없는 요청이 거절되는지, 키를 붙인 요청으로 모델 목록을 받는지
  2. 모델: AGENT_MODEL_NAME이 서버가 제공하는 모델인지
  3. 판정: 고정 근거(천연벌꿀 스냅샷) 또는 --live 검색기 근거로 판정해 완료 통지 본문이 SUCCEEDED인지, 걸린 시간

사용 (저장소 루트):
  uv run python scripts/check_agent_model.py                 # .env의 AGENT_MODEL_*, 고정 근거
  uv run python scripts/check_agent_model.py --repeat 5      # 같은 판정 5번(응답 시간·결과 일관성)
  uv run python scripts/check_agent_model.py --live --text "당뇨 예방에 좋은 여주차"   # 운영 검색기(v8.1+그래프)로 근거를 찾아 판정
키 값은 출력하지도, 파일에 남기지도 않는다.
"""

import argparse
import json
import logging
import os
import statistics
import sys
import time
from pathlib import Path

import httpx
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.supervisor.fixed_review import evaluate, judge_with_http  # noqa: E402
from src.supervisor.review_jobs import ReviewJob  # noqa: E402
from src.supervisor.review_worker import DEFAULT_SNAPSHOT  # noqa: E402


def check_auth(client: httpx.Client, base_url: str, model: str, api_key: str) -> tuple[list[str], str]:
    """(서버가 제공하는 모델 id 목록, 인증 상태 설명). 연결·인증 실패는 SystemExit."""
    models_url = f"{base_url.rstrip('/')}/models"
    headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
    try:
        anonymous = client.get(models_url).status_code
        response = client.get(models_url, headers=headers)
    except (httpx.HTTPError, httpx.InvalidURL) as exc:
        raise SystemExit(f"[실패] 판정 모델 서버에 연결하지 못했습니다 ({base_url}): {type(exc).__name__}: {exc}")
    if response.status_code in (401, 403):
        raise SystemExit(f"[실패] 서버가 키를 거절했습니다(HTTP {response.status_code}). "
                         "AGENT_MODEL_API_KEY를 Pod의 VLLM_API_KEY와 같은 값으로 설정하세요.")
    if response.status_code != 200:
        raise SystemExit(f"[실패] 모델 목록 요청이 HTTP {response.status_code}로 끝났습니다: {response.text[:200]}")
    served = [item["id"] for item in response.json().get("data", [])]
    if api_key and anonymous in (401, 403):
        auth = f"적용됨 (키 없는 요청 HTTP {anonymous} 거절, 키 붙인 요청 200)"
    elif api_key:
        auth = f"확인 필요: 키 없는 요청도 HTTP {anonymous}로 통과 (서버에 VLLM_API_KEY가 없음)"
    else:
        auth = "키 없음 (AGENT_MODEL_API_KEY 미설정, Pod 밖에서 부를 때는 키를 써야 함)"
    return served, auth


def review_job(title: str, category: str, text: str) -> ReviewJob:
    return ReviewJob.model_validate({
        "schemaVersion": "1.0", "runId": "run_check_agent_model", "reviewId": "revw_check_agent_model",
        "stage": "AI_SCREENING", "title": title, "productCategory": category, "channel": "DETAIL_PAGE", "text": text,
    })


def summarize(completion: dict) -> dict:
    if completion["runStatus"] != "SUCCEEDED":
        return {"runStatus": completion["runStatus"], "error": completion["error"]["code"]}
    finding = completion["report"]["findings"][0]
    return {"runStatus": "SUCCEEDED", "decision": finding["decision"], "violationCode": finding["violationCode"],
            "sources": [item["reference"] for item in finding["sources"]],
            "referenceCases": [item["caseRef"] for item in finding["referenceCases"]]}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--env-file", type=Path, default=ROOT / ".env")
    parser.add_argument("--snapshot", type=Path, default=DEFAULT_SNAPSHOT, help="고정 근거 파일 (기본: 천연벌꿀)")
    parser.add_argument("--live", action="store_true", help="고정 근거 대신 운영 검색기(v8.1+그래프)로 근거를 찾는다")
    parser.add_argument("--index-version", help="--live 색인 버전. 없으면 검색기가 최신 전체 색인을 고른다")
    parser.add_argument("--title", default="점검용 광고")
    parser.add_argument("--category", default="GENERAL_FOOD",
                        choices=("GENERAL_FOOD", "HEALTH_FUNCTIONAL_FOOD", "CHILDREN_PREFERRED_FOOD"))
    parser.add_argument("--text", help="--live에서 판정할 광고 문구")
    parser.add_argument("--repeat", type=int, default=1, help="같은 판정을 몇 번 부를지 (응답 시간·결과 일관성)")
    parser.add_argument("--out", type=Path, help="결과 요약 JSON 저장 경로 (키는 저장하지 않음)")
    args = parser.parse_args()
    if args.live and not args.text:
        parser.error("--live에는 --text가 필요합니다.")
    if args.repeat < 1:
        parser.error("--repeat는 1 이상입니다.")
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(message)s")  # 실패 원인(_fail 로그)을 보여 준다
    load_dotenv(args.env_file)

    base_url = os.environ.get("AGENT_MODEL_BASE_URL", "")
    model = os.environ.get("AGENT_MODEL_NAME", "")
    api_key = os.environ.get("AGENT_MODEL_API_KEY", "")
    print(f"AGENT_MODEL_BASE_URL = {base_url or '(없음)'}")
    print(f"AGENT_MODEL_NAME     = {model or '(없음)'}")
    print(f"AGENT_MODEL_API_KEY  = {'설정됨' if api_key else '(없음)'}")
    if not base_url or not model:
        parser.error("AGENT_MODEL_BASE_URL과 AGENT_MODEL_NAME을 .env에 설정하세요.")

    with httpx.Client(timeout=60) as client:  # 운영 워커와 같은 제한 시간
        served, auth = check_auth(client, base_url, model, api_key)
        print(f"인증: {auth}")
        print(f"서버 제공 모델: {served}")
        if model not in served:
            raise SystemExit(f"[실패] 서버에 '{model}' 모델이 없습니다. AGENT_MODEL_NAME을 위 목록 중 하나로 바꾸세요.")

        if args.live:
            from src.retrieval.search_evidence import initialize_search, search_evidence
            from src.supervisor.retrieval_evidence import evaluate_with_search
            initialize_search(args.index_version, graph_expansion=True, legal_strategy="guarded_v17_llm")
            job = review_job(args.title, args.category, args.text)
            run = lambda judge: evaluate_with_search(job, search_evidence, judge)  # noqa: E731
            source = "운영 검색기 (guarded_v17_llm + 결합 검색 + 그래프)"
        else:
            request = json.loads(args.snapshot.read_text(encoding="utf-8"))["request"]
            job = review_job(request["title"], request["productCategory"], request["text"])
            run = lambda judge: evaluate(job, args.snapshot, judge)  # noqa: E731
            source = f"고정 근거 {args.snapshot.name}"
        print(f"판정 대상: [{job.product_category}] {job.text}  (근거: {source})")

        latencies: list[float] = []

        def judge(job, search):
            started = time.perf_counter()
            try:
                return judge_with_http(client, base_url, model, job, search, api_key)
            finally:
                latencies.append(time.perf_counter() - started)

        results = []
        for attempt in range(1, args.repeat + 1):
            result = summarize(run(judge))
            results.append(result)
            took = f"{latencies[-1]:.2f}초" if len(latencies) == attempt else "모델 호출 전 종료"
            print(f"[{attempt}/{args.repeat}] {took}  {json.dumps(result, ensure_ascii=False)}")

    succeeded = sum(r["runStatus"] == "SUCCEEDED" for r in results)
    distinct = {json.dumps(r, ensure_ascii=False, sort_keys=True) for r in results}
    summary = {
        "model": model, "baseUrl": base_url, "auth": auth, "servedModels": served, "source": source,
        "calls": len(results), "succeeded": succeeded, "sameResultEveryCall": len(distinct) == 1,
        "latencySeconds": {"median": round(statistics.median(latencies), 2), "max": round(max(latencies), 2)} if latencies else None,
        "results": results,
    }
    print(f"결과: 성공 {succeeded}/{len(results)}, 매번 같은 결과 {summary['sameResultEveryCall']}, "
          f"응답 시간 {summary['latencySeconds']}")
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(f"저장: {args.out}")
    return 0 if succeeded == len(results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
