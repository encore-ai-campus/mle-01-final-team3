"""대시보드 API 응답 시간 측정 (KPI 재측정용).

로그인한 뒤 GET /dashboard 를 여러 번 차례로 호출해 평균·p50·p95를 구한다.
- 첫 호출은 '첫 요청'으로 따로 적고 통계에서 뺀다.
- 브라우저가 화면을 그리는 시간은 포함하지 않는다(API 응답 시간만).
- 표준 라이브러리만 쓴다. EC2 서버(파이썬 3.9)에서도 그대로 돌릴 수 있다.

예)
  # Mac에서, 사용자가 쓰는 배포 주소로 (사용자 체감)
  python3 scripts/measure_dashboard_latency.py --base https://cosafy.vercel.app/api/v1 \
      --email 계정 --label mac-vercel

  # EC2 안에서, 백엔드에 바로 (서버 자체)
  python3 measure_dashboard_latency.py --base http://127.0.0.1:8000/api/v1 \
      --email 계정 --label ec2-local

비밀번호는 실행하면 묻는다(화면에 안 보임). 환경변수 COSAFY_PASSWORD 로 줘도 된다.
결과는 --out 폴더에 JSON(원본 값 포함)으로 저장한다.
"""

from __future__ import annotations

import argparse
import getpass
import json
import math
import os
import platform
import ssl
import statistics
import time
import urllib.error
import urllib.request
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
        "mean": round(statistics.mean(values), 3),
        "p50": round(percentile(values, 50), 3),
        "p95": round(percentile(values, 95), 3),
        "min": round(min(values), 3),
        "max": round(max(values), 3),
    }


def request(url: str, method: str = "GET", body: dict | None = None, cookie: str | None = None, timeout: float = 30):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method)
    req.add_header("Accept", "application/json")
    if data is not None:
        req.add_header("Content-Type", "application/json")
    if cookie:
        # 쿠키를 직접 붙인다. EC2 안(http)에서도 secure 쿠키를 보낼 수 있게.
        req.add_header("Cookie", cookie)
    return urllib.request.urlopen(req, timeout=timeout, context=SSL_CONTEXT)


def login(base: str, email: str, password: str) -> str:
    resp = request(f"{base}/auth/login", "POST", {"email": email, "password": password, "loginType": "STAFF"})
    jar = SimpleCookie()
    for header in resp.headers.get_all("Set-Cookie") or []:
        jar.load(header)
    if not jar:
        raise SystemExit("로그인은 됐지만 세션 쿠키를 못 받았습니다.")
    return "; ".join(f"{k}={v.value}" for k, v in jar.items())


def timed_get(url: str, cookie: str) -> tuple[float | None, str | None]:
    start = time.perf_counter()
    try:
        with request(url, cookie=cookie) as resp:
            resp.read()  # 응답 본문을 다 받을 때까지 잰다
        return time.perf_counter() - start, None
    except urllib.error.HTTPError as e:
        return None, f"HTTP {e.code}"
    except Exception as e:  # 네트워크 끊김·시간 초과 등도 실패 건수로 센다
        return None, type(e).__name__


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--base", required=True, help="API 주소, 예: https://cosafy.vercel.app/api/v1")
    ap.add_argument("--email", required=True, help="로그인 계정(마케팅 또는 법무)")
    ap.add_argument("--count", type=int, default=30, help="첫 요청을 뺀 측정 횟수 (기본 30)")
    ap.add_argument("--gap", type=float, default=0.5, help="호출 사이 쉬는 초 (기본 0.5)")
    ap.add_argument("--label", default="", help="결과 파일 이름에 붙일 표시, 예: mac-vercel")
    ap.add_argument("--out", default="kpi_results", help="결과 저장 폴더 (기본 kpi_results)")
    args = ap.parse_args()

    base = args.base.rstrip("/")
    password = os.environ.get("COSAFY_PASSWORD") or getpass.getpass("비밀번호: ")
    cookie = login(base, args.email, password)
    url = f"{base}/dashboard"

    first, first_err = timed_get(url, cookie)
    print(f"첫 요청: {first:.3f}초" if first is not None else f"첫 요청 실패: {first_err}")

    times: list[float] = []
    errors: list[str] = []
    for i in range(1, args.count + 1):
        time.sleep(args.gap)
        sec, err = timed_get(url, cookie)
        if sec is None:
            errors.append(err)
            print(f"{i:>3}/{args.count}  실패 ({err})")
        else:
            times.append(sec)
            print(f"{i:>3}/{args.count}  {sec:.3f}초")

    stats = summarize(times)
    now = datetime.now(timezone.utc).astimezone()
    result = {
        "kind": "dashboard",
        "measuredAt": now.isoformat(timespec="seconds"),
        "label": args.label,
        "base": base,
        "machine": f"{platform.system()} {platform.machine()} / python {platform.python_version()}",
        "condition": "로그인 후 GET /dashboard 를 차례로 호출, 응답 본문 수신 완료까지. 화면 그리기 제외. p95는 가장 가까운 순위 방식",
        "firstRequestSec": round(first, 3) if first is not None else None,
        "firstRequestError": first_err,
        "stats": stats,
        "failures": len(errors),
        "errors": errors,
        "rawSec": [round(t, 4) for t in times],
    }

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    name = f"dashboard_{now:%Y%m%d_%H%M%S}{'_' + args.label if args.label else ''}.json"
    (out / name).write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")

    print("\n== 결과 ==")
    if stats["count"]:
        print(f"평균 {stats['mean']}초 / p50 {stats['p50']}초 / p95 {stats['p95']}초 "
              f"(최소 {stats['min']}, 최대 {stats['max']}, {stats['count']}건)")
    print(f"실패 {len(errors)}건")
    print(f"저장: {out / name}")


if __name__ == "__main__":
    main()
