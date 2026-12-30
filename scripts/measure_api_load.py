"""로그인·대시보드 부하 테스트. 동시 요청 수를 늘려 가며 어디서 깨지는지 본다.

차례 (기본 10건 → 25건 → 50건 → 100건)
- 한 차례에 N건을 동시에 보낸다(스레드가 모두 준비된 뒤 한 번에 출발). 이것을 --bursts 번 되풀이한다.
- 한 차례 통계 = N × bursts 건.
- 깨짐 기준: 실패가 1건이라도 있거나 p95 가 --break-p95 초(기본 3초)를 넘으면 그 차례를 "깨짐"으로 적는다.
- 깨진 차례가 나오면 거기서 멈춘다(--no-stop 이면 끝까지).

대상
- login:     POST /auth/login 을 같은 계정으로 동시에. 로그인할 때마다 세션 1개, 활동 기록 1줄이 DB에 남는다.
- dashboard: 한 번 로그인한 세션으로 GET /dashboard 를 동시에.

시간: 요청을 보낸 때 → 응답 본문을 다 받은 때. 화면 그리기는 빠진다.
표준 라이브러리만 쓴다. EC2 서버(파이썬 3.9)에서도 그대로 돌릴 수 있다.

예)
  python3 scripts/measure_api_load.py --target dashboard --base https://cosafy.vercel.app/api/v1 \\
      --email 마케팅계정 --label marketing
  python3 scripts/measure_api_load.py --target login --base ... --email 법무계정 --label legal --levels 10 25 50

  # 저장한 기록으로 통계만 다시 내기
  python3 scripts/measure_api_load.py --summarize kpi_results/load_dashboard_..._marketing.jsonl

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
import urllib.error
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from measure_dashboard_latency import login, request, summarize  # noqa: E402  같은 폴더의 KPI 측정 스크립트를 그대로 쓴다


def timed(fn) -> tuple[float | None, str | None, float]:
    """(걸린 초, 실패 이유, 실패까지 걸린 초). 성공이면 실패 이유가 None."""
    start = time.perf_counter()
    try:
        with fn() as resp:
            resp.read()  # 응답 본문을 다 받을 때까지 잰다
        return time.perf_counter() - start, None, 0.0
    except urllib.error.HTTPError as e:
        return None, f"HTTP {e.code}", time.perf_counter() - start
    except Exception as e:  # 네트워크 끊김·시간 초과 등도 실패로 센다
        return None, type(e).__name__, time.perf_counter() - start


def make_call(target: str, base: str, email: str, password: str, cookie: str | None, timeout: float):
    if target == "login":
        body = {"email": email, "password": password, "loginType": "STAFF"}
        return lambda: request(f"{base}/auth/login", "POST", body, timeout=timeout)
    return lambda: request(f"{base}/dashboard", cookie=cookie, timeout=timeout)


def burst(call, n: int) -> list[tuple[float | None, str | None, float]]:
    barrier = threading.Barrier(n)

    def one(_):
        barrier.wait()  # 모든 스레드가 준비되면 한꺼번에 출발
        return timed(call)

    with ThreadPoolExecutor(max_workers=n) as ex:
        return list(ex.map(one, range(n)))


def build_summary(rows: list[dict], break_p95: float) -> dict:
    levels = []
    for n in sorted({r["concurrent"] for r in rows}):
        rs = [r for r in rows if r["concurrent"] == n]
        ok = [r["sec"] for r in rs if r["error"] is None]
        reasons: dict[str, int] = {}
        for r in rs:
            if r["error"]:
                reasons[r["error"]] = reasons.get(r["error"], 0) + 1
        stats = summarize(ok)
        failed = len(rs) - len(ok)
        broken = failed > 0 or (stats.get("p95") or 0) > break_p95
        levels.append({
            "concurrent": n,
            "requests": len(rs),
            "succeeded": len(ok),
            "failed": failed,
            "failRate": round(failed / len(rs), 3) if rs else None,
            "failReasons": reasons,
            "sec": stats,
            "broken": broken,
        })
    first_broken = next((lv["concurrent"] for lv in levels if lv["broken"]), None)
    return {
        "levels": levels,
        "firstBrokenAt": first_broken,
        "breakRule": f"실패 1건 이상 또는 p95 > {break_p95}초",
        "note": "시간 통계는 성공 건만. p95는 가장 가까운 순위 방식",
    }


def print_summary(s: dict) -> None:
    print("\n== 결과 ==")
    print(f"{'동시':>4} | {'요청':>4} | {'실패':>4} | 평균 / p95 / 최대 (초) | 깨짐 | 실패 이유")
    for lv in s["levels"]:
        st = lv["sec"]
        print(f"{lv['concurrent']:>4} | {lv['requests']:>4} | {lv['failed']:>4} | "
              f"{st.get('mean', '-')} / {st.get('p95', '-')} / {st.get('max', '-')} | "
              f"{'예' if lv['broken'] else '-':<2} | {lv['failReasons'] or '-'}")
    print(f"처음 깨진 동시 수: {s['firstBrokenAt'] or '없음'} ({s['breakRule']})")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--target", choices=["login", "dashboard"], help="잴 API")
    ap.add_argument("--base", help="API 주소, 예: https://cosafy.vercel.app/api/v1")
    ap.add_argument("--email", help="로그인 계정(마케팅 또는 법무)")
    ap.add_argument("--levels", type=int, nargs="+", default=[10, 25, 50, 100], help="차례별 동시 요청 수 (기본 10 25 50 100)")
    ap.add_argument("--bursts", type=int, default=3, help="차례마다 되풀이 횟수 (기본 3)")
    ap.add_argument("--gap", type=float, default=5, help="되풀이 사이 쉬는 초 (기본 5)")
    ap.add_argument("--rest", type=float, default=20, help="차례 사이 쉬는 초 (기본 20)")
    ap.add_argument("--timeout", type=float, default=30, help="요청 하나를 기다리는 최대 초 (기본 30)")
    ap.add_argument("--break-p95", type=float, default=3.0, help="이 초를 넘으면 깨짐 (기본 3)")
    ap.add_argument("--no-stop", action="store_true", help="깨진 차례가 나와도 끝까지 진행")
    ap.add_argument("--label", default="", help="결과 파일 이름에 붙일 표시, 예: marketing")
    ap.add_argument("--out", default="kpi_results", help="결과 저장 폴더 (기본 kpi_results)")
    ap.add_argument("--summarize", help="이미 있는 JSONL 기록으로 통계만 다시 계산")
    args = ap.parse_args()

    if args.summarize:
        path = Path(args.summarize)
        lines = [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()]
        meta = next((x for x in lines if x.get("kind") == "meta"), {})
        rows = [x for x in lines if x.get("kind") != "meta"]
        s = build_summary(rows, meta.get("breakP95", args.break_p95))
        path.with_suffix(".summary.json").write_text(json.dumps(s, ensure_ascii=False, indent=2), encoding="utf-8")
        print_summary(s)
        return

    if not args.target or not args.base or not args.email:
        ap.error("--target, --base, --email 이 필요합니다")

    base = args.base.rstrip("/")
    password = os.environ.get("COSAFY_PASSWORD") or getpass.getpass("비밀번호: ")
    cookie = login(base, args.email, password)  # 비밀번호 확인 겸, 대시보드는 이 세션을 쓴다
    call = make_call(args.target, base, args.email, password, cookie, args.timeout)

    # 첫 요청 1건은 따로 (통계에서 뺌)
    first, first_err, _ = timed(call)
    print(f"첫 요청: {first:.3f}초" if first is not None else f"첫 요청 실패: {first_err}")

    now = datetime.now(timezone.utc).astimezone()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    path = out / f"load_{args.target}_{now:%Y%m%d_%H%M%S}{'_' + args.label if args.label else ''}.jsonl"
    meta = {
        "kind": "meta",
        "target": args.target,
        "measuredAt": now.isoformat(timespec="seconds"),
        "label": args.label,
        "base": base,
        "machine": f"{platform.system()} {platform.machine()} / python {platform.python_version()}",
        "plan": f"동시 {args.levels}건, 차례마다 {args.bursts}번 되풀이, 한 계정",
        "firstRequestSec": round(first, 3) if first is not None else None,
        "firstRequestError": first_err,
        "timeout": args.timeout,
        "breakP95": args.break_p95,
    }
    with path.open("w", encoding="utf-8") as f:
        f.write(json.dumps(meta, ensure_ascii=False) + "\n")
    print(f"기록: {path}")

    rows: list[dict] = []
    for k, n in enumerate(args.levels):
        print(f"\n== 동시 {n}건 × {args.bursts}번 ({datetime.now():%H:%M:%S}) ==")
        level_rows = []
        for b in range(1, args.bursts + 1):
            result = burst(call, n)
            batch = [{"concurrent": n, "burst": b, "sec": round(s, 4) if s is not None else None,
                      "error": e, "failSec": round(fs, 3) if e else None} for s, e, fs in result]
            with path.open("a", encoding="utf-8") as f:
                for r in batch:
                    f.write(json.dumps(r, ensure_ascii=False) + "\n")
            level_rows += batch
            ok = sorted(r["sec"] for r in batch if r["error"] is None)
            fails = len(batch) - len(ok)
            print(f"   {b}번째: 성공 {len(ok)} 실패 {fails}" + (f", 가장 느린 건 {ok[-1]:.3f}초" if ok else ""))
            if b < args.bursts:
                time.sleep(args.gap)
        rows += level_rows
        lv = build_summary(level_rows, args.break_p95)["levels"][0]
        print(f"   평균 {lv['sec'].get('mean', '-')}초 / p95 {lv['sec'].get('p95', '-')}초 / 실패 {lv['failed']}건"
              f"{' → 깨짐' if lv['broken'] else ''}")
        if lv["broken"] and not args.no_stop:
            print("   깨진 차례가 나와서 멈춤 (--no-stop 이면 계속)")
            break
        if k < len(args.levels) - 1:
            time.sleep(args.rest)

    s = build_summary(rows, args.break_p95)
    path.with_suffix(".summary.json").write_text(json.dumps(s, ensure_ascii=False, indent=2), encoding="utf-8")
    print_summary(s)
    print(f"저장: {path}")


if __name__ == "__main__":
    main()
