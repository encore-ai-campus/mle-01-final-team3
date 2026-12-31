"""AI 심의 동시 요청 부하 테스트. 여러 건을 한꺼번에 보내고 몇 건까지 180초 안에 끝나는지 본다.

차례 (기본 3건 → 5건 → 10건)
- 한 차례의 요청을 동시에 보낸다(스레드가 모두 준비된 뒤 한 번에 출발).
- 그 차례가 모두 끝나야(성공·실패·제한 시간) 다음 차례로 넘어간다. 사이에 --rest 초 쉰다.
- 맨 앞에 첫 심의 1건을 따로 해서 모델을 깨운다(통계에서 뺌).
- 문구는 measure_review_latency.py 와 같은 30개(같은 시드)를 앞에서부터 차례로 쓴다. 18건이면 겹치지 않는다.

건마다 적는 시간
- 체감(userSec): 요청을 보낸 때 → 완료를 확인한 때. 1초마다 확인.
- 대기(waitSec): 요청을 보낸 때 → 서버 startedAt (워커가 꺼내 간 때). 줄 서서 기다린 시간.
- 처리(serverSec): 서버 startedAt → finishedAt.
서버 시각은 초 단위라 ±1초 오차가 있다.

주의
- 시험한 건은 운영 DB에 남는다. 적합 판정은 법무 검토함에 자동으로 들어간다. 시험용 계정을 쓰는 게 좋다.
- 시험하는 동안 다른 사람이 심의를 요청하거나 main 에 병합하면 결과가 섞이거나 끊긴다.
- 모든 요청을 한 계정으로 보낸다. 서버에 계정별 동시 요청 제한은 없다(12/29 코드 기준).

예)
  # 보낼 문구만 보기 (서버에 아무것도 안 보냄)
  python3 scripts/measure_review_concurrency.py --dry-run

  python3 scripts/measure_review_concurrency.py --base https://cosafy.vercel.app/api/v1 \\
      --email 시험용계정 --label aws

  # 15건, 20건까지 늘려 보기
  python3 scripts/measure_review_concurrency.py --base ... --email ... --rounds 3 5 10 15 20

  # 저장한 기록으로 통계만 다시 내기
  python3 scripts/measure_review_concurrency.py --summarize kpi_results/concurrency_..._aws.jsonl

비밀번호는 실행하면 묻는다(화면에 안 보임). 환경변수 COSAFY_PASSWORD 로 줘도 된다.
"""

from __future__ import annotations

import argparse
import getpass
import json
import os
import platform
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from measure_review_latency import (  # noqa: E402  같은 폴더의 KPI 측정 스크립트를 그대로 쓴다
    GOLDEN,
    SEED,
    Api,
    build_plan,
    run_one,
    seconds_between,
    summarize,
)

TIMEOUT_SEC = 180  # 서버 run_timeout_seconds (src/backend/app/core/config.py)


def plan_rounds(rounds: list[int], warmup: bool) -> tuple[dict | None, list[list[dict]]]:
    """첫 심의 1건과 차례별 문구 목록. 문구가 모자라면 처음부터 다시 쓴다."""
    plan = build_plan(no_warmup=not warmup)
    first = plan[0] if warmup else None
    pool = [p for p in plan if not p["warmup"]]
    out, i = [], 0
    for n in rounds:
        batch = []
        for _ in range(n):
            batch.append(dict(pool[i % len(pool)]))
            i += 1
        out.append(batch)
    return first, out


def run_round(api: Api, items: list[dict], poll: float, limit: float) -> list[dict]:
    """items 를 동시에 보내고 모두 끝날 때까지 기다린다."""
    barrier = threading.Barrier(len(items))

    def one(slot: int, item: dict) -> dict:
        barrier.wait()  # 모든 스레드가 준비되면 한꺼번에 출발
        row = run_one(api, item, poll, limit)
        row["slot"] = slot
        return row

    with ThreadPoolExecutor(max_workers=len(items)) as ex:
        futures = [ex.submit(one, s, it) for s, it in enumerate(items, 1)]
        return [f.result() for f in futures]


def add_wait(row: dict) -> dict:
    row["waitSec"] = seconds_between(row.get("requestedAt"), row.get("startedAt"))
    return row


def build_summary(rows: list[dict]) -> dict:
    rounds = []
    for n in sorted({r["round"] for r in rows if not r.get("warmup")}):
        rs = [r for r in rows if r.get("round") == n and not r.get("warmup")]
        ok = [r for r in rs if r.get("status") == "SUCCEEDED"]
        errors: dict[str, int] = {}
        for r in rs:
            if r.get("status") != "SUCCEEDED":
                key = r.get("error") or r.get("status")
                errors[key] = errors.get(key, 0) + 1
        finished = [r["finishedAt"] for r in rs if r.get("finishedAt")]
        rounds.append({
            "concurrent": len(rs),
            "succeeded": len(ok),
            "failed": len(rs) - len(ok),
            "failReasons": errors,
            "userSec": summarize([r["userSec"] for r in ok]),
            "waitSec": summarize([r["waitSec"] for r in rs if r.get("waitSec") is not None]),
            "serverSec": summarize([r["serverSec"] for r in rs if r.get("serverSec") is not None]),
            "over180": sum(1 for r in rs if (r.get("userSec") or 0) >= TIMEOUT_SEC),
            "lastFinishedAt": max(finished) if finished else None,
            "decisionMatchesLabel": f"{sum(r.get('decision') == r['expected'] for r in ok)}/{len(ok)}",
        })
    first = next((r for r in rows if r.get("warmup")), None)
    return {
        "firstReview": first,
        "rounds": rounds,
        "note": "체감 통계는 성공 건만. 대기·처리는 서버가 시작·종료 시각을 적은 건 모두. "
                "대기 = 요청 시각(PC) → startedAt(서버), ±1초. 서버는 실행을 만든 뒤 180초가 지나면 RUN_TIMEOUT",
    }


def print_round(rows: list[dict]) -> None:
    for r in sorted(rows, key=lambda r: r.get("finishedAt") or "~"):
        print(f"   #{r['slot']:>2} {r.get('status'):<15} 체감 {r.get('userSec')}초 대기 {r.get('waitSec')}초 "
              f"처리 {r.get('serverSec')}초 판정 {r.get('decision')} {r.get('error') or ''} {r.get('runId', '')}")


def print_summary(s: dict) -> None:
    print("\n== 결과 ==")
    if s["firstReview"]:
        print(f"첫 심의(제외): {s['firstReview'].get('userSec')}초, {s['firstReview'].get('status')}")
    print(f"{'동시':>4} | {'성공':>4} | {'실패':>4} | 체감 평균 / 최대 | 대기 최대 | 처리 평균 | 실패 이유")
    for r in s["rounds"]:
        u, w, p = r["userSec"], r["waitSec"], r["serverSec"]
        print(f"{r['concurrent']:>4} | {r['succeeded']:>4} | {r['failed']:>4} | "
              f"{u.get('mean', '-')} / {u.get('max', '-')}초 | {w.get('max', '-')}초 | {p.get('mean', '-')}초 | "
              f"{r['failReasons'] or '-'}")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--base", help="API 주소, 예: https://cosafy.vercel.app/api/v1")
    ap.add_argument("--email", help="마케팅 담당자 계정 (시험용 계정 권장)")
    ap.add_argument("--rounds", type=int, nargs="+", default=[3, 5, 10], help="차례별 동시 요청 수 (기본 3 5 10)")
    ap.add_argument("--rest", type=float, default=30, help="차례 사이에 쉬는 초 (기본 30)")
    ap.add_argument("--no-warmup", action="store_true", help="첫 심의 1건을 따로 하지 않음")
    ap.add_argument("--poll", type=float, default=1.0, help="상태 확인 간격 초 (기본 1)")
    ap.add_argument("--limit", type=float, default=300,
                    help="한 건을 기다리는 최대 초 (기본 300. 서버는 180초에 RUN_TIMEOUT)")
    ap.add_argument("--label", default="", help="결과 파일 이름에 붙일 표시, 예: aws")
    ap.add_argument("--out", default="kpi_results", help="결과 저장 폴더 (기본 kpi_results)")
    ap.add_argument("--dry-run", action="store_true", help="보낼 문구만 보여 주고 끝냄")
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

    first, batches = plan_rounds(args.rounds, not args.no_warmup)
    if args.dry_run:
        if first:
            print(f"[첫 심의] {first['title']} | {first['text']}")
        for n, batch in zip(args.rounds, batches):
            print(f"\n== 동시 {n}건 ==")
            for i, p in enumerate(batch, 1):
                print(f"{i:>3}. {p['caseId']} {p['expected']} {p['category']} {p['channel']} | {p['title']} | {p['text']}")
        print(f"\n총 {sum(args.rounds) + (1 if first else 0)}건이 운영 DB에 남습니다.")
        return

    if not args.base or not args.email:
        ap.error("--base 와 --email 이 필요합니다")

    api = Api(args.base)
    password = os.environ.get("COSAFY_PASSWORD") or getpass.getpass("비밀번호: ")
    api.call("/auth/login", "POST", {"email": args.email, "password": password, "loginType": "STAFF"})

    now = datetime.now(timezone.utc).astimezone()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    path = out / f"concurrency_{now:%Y%m%d_%H%M%S}{'_' + args.label if args.label else ''}.jsonl"
    meta = {
        "kind": "meta",
        "measuredAt": now.isoformat(timespec="seconds"),
        "label": args.label,
        "base": api.base,
        "machine": f"{platform.system()} {platform.machine()} / python {platform.python_version()}",
        "plan": f"평가셋 {GOLDEN.name} 시드 {SEED} 문구를 앞에서부터, 동시 {args.rounds}건 차례로, "
                f"첫 심의 {0 if first is None else 1}건 별도, 한 계정",
        "rest": args.rest,
        "poll": args.poll,
    }
    with path.open("w", encoding="utf-8") as f:
        f.write(json.dumps(meta, ensure_ascii=False) + "\n")

    def save(row: dict) -> None:
        with path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")

    rows: list[dict] = []
    print(f"기록: {path}")
    if first:
        print("첫 심의 1건 (모델 깨우기)...")
        row = add_wait(run_one(api, first, args.poll, args.limit))
        row.update(round=0, slot=1)
        rows.append(row)
        save(row)
        print(f"   {row.get('status')} 체감 {row.get('userSec')}초")
        time.sleep(args.rest)

    for k, (n, batch) in enumerate(zip(args.rounds, batches)):
        print(f"\n== 동시 {n}건 보냄 ({datetime.now():%H:%M:%S}) ==")
        result = [add_wait(r) for r in run_round(api, batch, args.poll, args.limit)]
        for r in result:
            r["round"] = n
            rows.append(r)
            save(r)
        print_round(result)
        if k < len(args.rounds) - 1:
            # 워커는 시간 초과된 건도 꺼내서 끝까지 처리한다. 다음 차례가 그 뒤에 줄 서지 않게 그만큼 더 쉰다.
            timed_out = sum(1 for r in result if r.get("error") == "RUN_TIMEOUT")
            extra = timed_out * 25
            if extra:
                print(f"   시간 초과 {timed_out}건을 워커가 아직 처리 중일 수 있어 {extra}초 더 쉼")
            print(f"   {args.rest + extra:.0f}초 쉼")
            time.sleep(args.rest + extra)

    s = build_summary(rows)
    path.with_suffix(".summary.json").write_text(json.dumps(s, ensure_ascii=False, indent=2), encoding="utf-8")
    print_summary(s)
    print(f"저장: {path}")


if __name__ == "__main__":
    main()
