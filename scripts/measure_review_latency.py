"""AI 심의 응답 시간 측정 (KPI 재측정용: 평균·p95). 측정한 심의는 시연 데이터로 그대로 쓴다.

문구 30개를 한 건씩 차례로 심의한다(앞 심의가 끝나야 다음 요청, 동시 요청 없음).
- 27개: 팀 평가셋 data/data_evaluation/광고문구_검색골든셋_v1.jsonl 에서 고정 시드로 고름
  (위반 15 + 정상 12, 제품군 섞음). 제목은 평가셋의 지어낸 제품명(product_facts.name).
- 3개: 12/16 속도 실험 문구(docs/백엔드/Langfuse_심의속도_실험기록_2026-12-16.md). 참고 비교용.
- 맨 앞에 첫 심의 1건(평가셋 정상 문구)을 더 해서 따로 적고 통계에서 뺀다. 총 31건.
- 게시 채널은 상세페이지·SNS·배너를 차례로 돌려 쓴다(시연 화면용).

시간은 두 가지로 적는다.
- 사용자 체감: [검토] 요청을 보낸 때부터 완료를 확인한 때까지. 1초마다 확인하므로 오차 1초 이내.
- 서버 처리: 서버 기록 startedAt → finishedAt (초 단위로 저장돼 오차 ±1초).
건마다 결과를 JSONL 한 줄로 바로 저장한다. 중간에 멈춰도 그때까지 기록은 남는다.

주의
- 적합 판정은 법무 검토함에 자동 접수된다(약 15건). 이 건들에는 법무 의견을 보내지 않는다(사내 규칙 초안이 생김).
- 측정하는 동안 다른 사람이 심의를 요청하면 줄 서서 기다린 시간이 섞인다.

예)
  # 고른 31건 목록만 보기 (서버에 아무것도 안 보냄)
  python3 scripts/measure_review_latency.py --dry-run

  python3 scripts/measure_review_latency.py --base https://cosafy.vercel.app/api/v1 \
      --email 마케팅계정 --label aws

  # 중간에 멈춘 기록으로 통계만 다시 내기
  python3 scripts/measure_review_latency.py --summarize kpi_results/review_..._aws.jsonl

비밀번호는 실행하면 묻는다(화면에 안 보임). 환경변수 COSAFY_PASSWORD 로 줘도 된다.
"""

from __future__ import annotations

import argparse
import getpass
import json
import math
import os
import platform
import random
import ssl
import statistics
import time
import urllib.error
import urllib.request
import uuid
from datetime import datetime, timezone
from http.cookies import SimpleCookie
from pathlib import Path


def _ssl_context():
    """맥의 python.org 파이썬은 인증서 목록이 없어 https 접속이 실패한다. certifi가 있으면 그 목록을 쓴다."""
    try:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except ImportError:
        return ssl.create_default_context()


SSL_CONTEXT = _ssl_context()

ROOT = Path(__file__).resolve().parents[1]
GOLDEN = ROOT / "data" / "data_evaluation" / "광고문구_검색골든셋_v1.jsonl"
SEED = 1229  # 같은 시드면 항상 같은 문구·순서가 나온다

# 평가셋에서 고를 개수: (제품군, 위반 여부) → 개수. 위반 15 + 정상 12 + 첫 심의용 정상 1
PICK = {
    ("GENERAL_FOOD", True): 10,
    ("HEALTH_FUNCTIONAL_FOOD", True): 3,
    ("CHILDREN_PREFERRED_FOOD", True): 2,
    ("GENERAL_FOOD", False): 9,  # 1개는 첫 심의용
    ("HEALTH_FUNCTIONAL_FOOD", False): 2,
    ("CHILDREN_PREFERRED_FOOD", False): 2,
}

# 12/16 속도 실험과 같은 문구 (제목만 시연용 일반 제품명)
PHRASES_1216 = [
    {"caseId": "1216-1", "expected": "SUITABLE", "category": "GENERAL_FOOD", "title": "매콤달콤 닭강정",
     "ingredients": [], "text": "매콤달콤한 양념에 버무린 닭강정"},
    {"caseId": "1216-2", "expected": "UNSUITABLE", "category": "GENERAL_FOOD", "title": "순한 곡물 스낵",
     "ingredients": [], "text": "알러지 및 아토피피부 개선에도 효과가 있습니다."},
    {"caseId": "1216-3", "expected": "SUITABLE", "category": "HEALTH_FUNCTIONAL_FOOD", "title": "쏘팔메토 플러스",
     "ingredients": ["쏘팔메토 열매추출물"],
     "text": "쏘팔메토 열매추출물은 전립선 건강의 유지에 도움을 줄 수 있습니다."},
]

CHANNELS = ["DETAIL_PAGE", "SNS", "BANNER"]
DONE = {"SUCCEEDED", "FAILED"}
LABEL = {"SUITABLE": "적합", "UNSUITABLE": "부적합"}


def build_plan(no_warmup: bool = False) -> list[dict]:
    rows = [json.loads(line) for line in GOLDEN.read_text(encoding="utf-8").splitlines() if line.strip()]
    rows = [r for r in rows if r.get("record_type") != "metadata"]
    taken = {p["text"] for p in PHRASES_1216}
    rng = random.Random(SEED)

    picked: list[dict] = []
    for (category, violation), n in PICK.items():
        pool = sorted(
            (r for r in rows if r["product_category"] == category and bool(r["is_violation"]) == violation
             and r["advertisement_copy"] not in taken),
            key=lambda r: r["case_id"],
        )
        for r in rng.sample(pool, n):
            facts = r.get("product_facts") or {}
            picked.append({
                "caseId": r["case_id"],
                "expected": "UNSUITABLE" if violation else "SUITABLE",
                "expectedCode": r.get("violation_type_code"),
                "category": category,
                "title": facts.get("name") or r["case_id"],
                "ingredients": list(facts.get("ingredients") or []),
                "text": r["advertisement_copy"],
            })

    # 첫 심의용: 일반식품 정상 문구 하나를 맨 앞에
    warm_idx = next(i for i, p in enumerate(picked) if p["category"] == "GENERAL_FOOD" and p["expected"] == "SUITABLE")
    warm = picked.pop(warm_idx)
    main_items = picked + [dict(p) for p in PHRASES_1216]
    rng.shuffle(main_items)

    plan = ([] if no_warmup else [dict(warm, warmup=True)]) + [dict(p, warmup=False) for p in main_items]
    for i, p in enumerate(plan):
        p["channel"] = CHANNELS[i % len(CHANNELS)]
    return plan


def request_body(item: dict) -> dict:
    body = {
        "title": item["title"],
        "productCategory": item["category"],
        "channel": item["channel"],
        "text": item["text"],
    }
    if item["ingredients"]:
        body["mainIngredients"] = item["ingredients"]
    return body


def percentile(values: list[float], p: float) -> float:
    """가장 가까운 순위 방식. 30건의 p95 = 정렬했을 때 29번째(두 번째로 느린 값)."""
    ordered = sorted(values)
    rank = max(1, math.ceil(p / 100 * len(ordered)))
    return ordered[rank - 1]


def summarize(values: list[float]) -> dict:
    if not values:
        return {"count": 0}
    return {
        "count": len(values),
        "mean": round(statistics.mean(values), 2),
        "p50": round(percentile(values, 50), 2),
        "p95": round(percentile(values, 95), 2),
        "min": round(min(values), 2),
        "max": round(max(values), 2),
    }


class Api:
    def __init__(self, base: str):
        self.base = base.rstrip("/")
        self.cookie: str | None = None

    def call(self, path: str, method: str = "GET", body: dict | None = None, headers: dict | None = None,
             timeout: float = 30) -> dict:
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(self.base + path, data=data, method=method)
        req.add_header("Accept", "application/json")
        if data is not None:
            req.add_header("Content-Type", "application/json")
        if self.cookie:
            # 쿠키를 직접 붙인다. http 주소에서도 secure 쿠키를 보낼 수 있게.
            req.add_header("Cookie", self.cookie)
        for k, v in (headers or {}).items():
            req.add_header(k, v)
        with urllib.request.urlopen(req, timeout=timeout, context=SSL_CONTEXT) as resp:
            if path == "/auth/login":
                jar = SimpleCookie()
                for h in resp.headers.get_all("Set-Cookie") or []:
                    jar.load(h)
                self.cookie = "; ".join(f"{k}={v.value}" for k, v in jar.items())
            raw = resp.read()
        return json.loads(raw) if raw else {}


def seconds_between(start: str | None, end: str | None) -> float | None:
    if not start or not end:
        return None
    return (datetime.fromisoformat(end) - datetime.fromisoformat(start)).total_seconds()


def run_one(api: Api, item: dict, poll: float, limit: float) -> dict:
    row = {k: item[k] for k in ("caseId", "expected", "category", "channel", "title", "warmup")}
    t0 = time.perf_counter()
    row["requestedAt"] = datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")
    try:
        accepted = api.call("/reviews", "POST", request_body(item), {"Idempotency-Key": str(uuid.uuid4())})
    except urllib.error.HTTPError as e:
        row.update(status="REQUEST_FAILED", error=f"HTTP {e.code} {e.read()[:200].decode(errors='replace')}")
        return row
    row.update(reviewId=accepted.get("reviewId"), runId=accepted.get("runId"))

    run: dict = {}
    while time.perf_counter() - t0 < limit:
        time.sleep(poll)
        try:
            run = api.call(f"/review-runs/{row['runId']}")
        except Exception as e:  # 잠깐 끊겨도 계속 확인한다
            row.setdefault("pollErrors", []).append(type(e).__name__)
            continue
        if run.get("runStatus") in DONE:
            break
    row["userSec"] = round(time.perf_counter() - t0, 2)
    row["status"] = run.get("runStatus") if run.get("runStatus") in DONE else "CLIENT_TIMEOUT"
    row["serverSec"] = seconds_between(run.get("startedAt"), run.get("finishedAt"))
    row["startedAt"], row["finishedAt"] = run.get("startedAt"), run.get("finishedAt")
    if run.get("error"):
        row["error"] = run["error"].get("code")

    if row["status"] == "SUCCEEDED":
        try:
            detail = api.call(f"/reviews/{row['reviewId']}")
            report = detail.get("report") or {}
            row["decision"] = report.get("decision")
            row["legalCheckFlags"] = len(report.get("legalCheckFlags") or [])
        except Exception as e:
            row["decisionError"] = type(e).__name__
    return row


def build_summary(rows: list[dict]) -> dict:
    first = [r for r in rows if r.get("warmup")]
    main_rows = [r for r in rows if not r.get("warmup")]
    ok = [r for r in main_rows if r.get("status") == "SUCCEEDED"]
    fails = [r for r in main_rows if r.get("status") != "SUCCEEDED"]

    def group(key: str) -> dict:
        out = {}
        for value in sorted({str(r.get(key)) for r in ok}):
            out[value] = summarize([r["userSec"] for r in ok if str(r.get(key)) == value])
        return out

    judged = [r for r in ok if r.get("decision")]
    return {
        "firstReview": first[0] if first else None,
        "attempted": len(main_rows),
        "succeeded": len(ok),
        "failed": len(fails),
        "failures": [{"caseId": r.get("caseId"), "runId": r.get("runId"), "status": r.get("status"),
                      "error": r.get("error")} for r in fails],
        "userSec": summarize([r["userSec"] for r in ok]),
        "serverSec": summarize([r["serverSec"] for r in ok if r.get("serverSec") is not None]),
        "userSecByExpected": group("expected"),
        "userSecByCategory": group("category"),
        "decisionMatchesLabel": f"{sum(r['decision'] == r['expected'] for r in judged)}/{len(judged)}",
        "phrases1216": [{k: r.get(k) for k in ("caseId", "userSec", "serverSec", "decision", "runId")}
                        for r in ok if str(r.get("caseId", "")).startswith("1216-")],
        "note": "성공 건만 시간 통계에 넣음. 첫 심의는 제외. p95는 가장 가까운 순위 방식(30건이면 두 번째로 느린 값). "
                "12/16 값(로컬, 문구 3개 6건 중간값 19.1초)과는 조건이 다름",
    }


def print_summary(s: dict) -> None:
    print("\n== 결과 ==")
    if s["firstReview"]:
        f = s["firstReview"]
        print(f"첫 심의(제외): {f.get('userSec')}초, {f.get('status')}")
    print(f"시도 {s['attempted']}건 / 성공 {s['succeeded']}건 / 실패 {s['failed']}건")
    for key, name in (("userSec", "사용자 체감"), ("serverSec", "서버 처리")):
        st = s[key]
        if st.get("count"):
            print(f"{name}: 평균 {st['mean']}초 / p50 {st['p50']}초 / p95 {st['p95']}초 "
                  f"(최소 {st['min']}, 최대 {st['max']}, {st['count']}건)")
    for k, st in s["userSecByExpected"].items():
        print(f"  정답 {LABEL.get(k, k)}: 평균 {st['mean']}초, p95 {st['p95']}초 ({st['count']}건)")
    print(f"판정이 평가셋 정답과 같음: {s['decisionMatchesLabel']}")
    for p in s["phrases1216"]:
        print(f"  12/16 문구 {p['caseId']}: 체감 {p['userSec']}초, 서버 {p['serverSec']}초, 판정 {p['decision']}")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--base", help="API 주소, 예: https://cosafy.vercel.app/api/v1")
    ap.add_argument("--email", help="마케팅 담당자 계정")
    ap.add_argument("--no-warmup", action="store_true", help="첫 심의 1건을 따로 하지 않음")
    ap.add_argument("--poll", type=float, default=1.0, help="상태 확인 간격 초 (기본 1)")
    ap.add_argument("--limit", type=float, default=240, help="한 건을 기다리는 최대 초 (서버는 180초에 RUN_TIMEOUT)")
    ap.add_argument("--gap", type=float, default=2.0, help="한 건이 끝나고 다음 요청까지 쉬는 초 (기본 2)")
    ap.add_argument("--label", default="", help="결과 파일 이름에 붙일 표시, 예: aws")
    ap.add_argument("--out", default="kpi_results", help="결과 저장 폴더 (기본 kpi_results)")
    ap.add_argument("--dry-run", action="store_true", help="고른 문구 목록만 보여 주고 끝냄")
    ap.add_argument("--only", help="이 caseId만 다시 심의 (쉼표로 여러 개, 첫 심의 없음). 예: AG-0092")
    ap.add_argument("--summarize", help="이미 있는 JSONL 기록으로 통계만 다시 계산")
    args = ap.parse_args()

    if args.summarize:
        path = Path(args.summarize)
        rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
        rows = [r for r in rows if r.get("kind") != "meta"]
        s = build_summary(rows)
        path.with_suffix(".summary.json").write_text(json.dumps(s, ensure_ascii=False, indent=2), encoding="utf-8")
        print_summary(s)
        return

    plan = build_plan(args.no_warmup)  # --only여도 전체 계획에서 고른다 (게시 채널이 처음 측정과 같게)
    if args.only:
        wanted = {c.strip() for c in args.only.split(",") if c.strip()}
        plan = [p for p in plan if p["caseId"] in wanted]
        if not plan:
            ap.error(f"고른 문구에 없는 caseId입니다: {args.only}")
    if args.dry_run:
        for i, p in enumerate(plan, 1):
            tag = "첫심의" if p["warmup"] else p["caseId"]
            print(f"{i:>2}. [{tag}] {LABEL[p['expected']]} {p['category']} {p['channel']} | {p['title']} | {p['text']}")
        main_items = [p for p in plan if not p["warmup"]]
        print(f"\n측정 {len(main_items)}건 (부적합 {sum(p['expected'] == 'UNSUITABLE' for p in main_items)}, "
              f"적합 {sum(p['expected'] == 'SUITABLE' for p in main_items)}) + 첫 심의 {len(plan) - len(main_items)}건")
        return

    if not args.base or not args.email:
        ap.error("--base 와 --email 이 필요합니다")

    api = Api(args.base)
    password = os.environ.get("COSAFY_PASSWORD") or getpass.getpass("비밀번호: ")
    api.call("/auth/login", "POST", {"email": args.email, "password": password, "loginType": "STAFF"})

    now = datetime.now(timezone.utc).astimezone()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    path = out / f"review_{now:%Y%m%d_%H%M%S}{'_' + args.label if args.label else ''}.jsonl"
    meta = {
        "kind": "meta",
        "measuredAt": now.isoformat(timespec="seconds"),
        "label": args.label,
        "base": api.base,
        "machine": f"{platform.system()} {platform.machine()} / python {platform.python_version()}",
        "plan": (f"다시 심의: {args.only}" if args.only else f"평가셋 {GOLDEN.name} 시드 {SEED}에서 27개 + 12/16 문구 3개, 첫 심의 "
                f"{0 if args.no_warmup else 1}건 별도, 한 건씩 차례로"),
        "poll": args.poll,
    }
    with path.open("w", encoding="utf-8") as f:
        f.write(json.dumps(meta, ensure_ascii=False) + "\n")

    rows: list[dict] = []
    print(f"총 {len(plan)}건 심의합니다. 기록: {path}")
    for i, item in enumerate(plan, 1):
        row = run_one(api, item, args.poll, args.limit)
        row["seq"] = i
        rows.append(row)
        with path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
        tag = "첫 심의" if item["warmup"] else item["caseId"]
        print(f"{i:>3}/{len(plan)} {tag} {item['title']}: {row.get('status')} 체감 {row.get('userSec')}초 "
              f"서버 {row.get('serverSec')}초 판정 {row.get('decision')} (정답 {item['expected']}) {row.get('runId', '')}")
        if i < len(plan):
            time.sleep(args.gap)

    s = build_summary(rows)
    path.with_suffix(".summary.json").write_text(json.dumps(s, ensure_ascii=False, indent=2), encoding="utf-8")
    print_summary(s)
    print(f"저장: {path}")


if __name__ == "__main__":
    main()
