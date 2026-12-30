"""법무 검토 의견 [전송] 부하 테스트. 의견을 동시에 몇 건까지 보내도 버티는지 본다.

준비 (시간 재지 않음)
- 법무 검토함에서 '검토 대기(PENDING)' 건을 가져와 한 건씩 [검토 시작]을 눌러 내 담당으로 만든다.
- 이미 내 담당이고 '검토 중(IN_REVIEW)'인 건도 같이 쓴다(앞선 시도에서 남은 건).
- 의견 1건마다 검토 건 1개가 필요하다. 필요한 수 = 차례별 동시 수의 합. 모자라면 시작하지 않는다.
  검토 대기 건은 마케팅 심의 부하 테스트에서 '적합' 판정이 나온 건이 자동으로 들어온 것이다.

측정
- 한 차례에 N건의 POST /legal-submissions/{id}/opinion 을 동시에 보낸다(모두 준비된 뒤 한 번에 출발).
- 시간: 요청을 보낸 때 → 응답 본문을 다 받은 때.
- 깨짐 기준: 실패 1건 이상 또는 p95 > --break-p95 초(기본 3초). 깨진 차례가 나오면 멈춘다(--no-stop 이면 끝까지).
- 의견 문구는 "문제없습니다." 로 고정. 괜찮다는 의견은 사내 규칙 초안을 만들지 않아서 OpenAI 호출이 없다.

주의
- 보낸 의견은 되돌릴 수 없다. 운영 DB에 남고, 마케팅 담당자에게 알림이 간다. 시연 데이터를 밀기 전에만 쓴다.

예)
  # 쓸 수 있는 건 수만 보기 (아무것도 바꾸지 않음)
  python3 scripts/measure_opinion_load.py --base https://cosafy.vercel.app/api/v1 --email 법무계정 --dry-run

  python3 scripts/measure_opinion_load.py --base https://cosafy.vercel.app/api/v1 --email 법무계정 \\
      --levels 5 10 20 --label aws

  # 저장한 기록으로 통계만 다시 내기
  python3 scripts/measure_opinion_load.py --summarize kpi_results/load_opinion_..._aws.jsonl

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
import urllib.parse
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from measure_api_load import build_summary, print_summary  # noqa: E402  통계·깨짐 기준을 로그인·대시보드와 똑같이
from measure_review_latency import Api  # noqa: E402

OPINION = "문제없습니다."


def list_all(api: Api, status: str) -> list[dict]:
    items, cursor = [], None
    while True:
        q = {"status": status, "limit": 100}
        if cursor:
            q["cursor"] = cursor
        page = api.call(f"/legal-submissions?{urllib.parse.urlencode(q)}")
        items += page.get("items") or []
        cursor = page.get("nextCursor")
        if not cursor:
            return items


def prepare(api: Api, need: int, dry_run: bool) -> list[str]:
    """내 담당·검토 중인 건 id 를 need 개 모은다. 모자라면 검토 대기 건을 [검토 시작]으로 채운다."""
    mine = [i["submissionId"] for i in list_all(api, "IN_REVIEW") if "SEND_OPINION" in (i.get("allowedActions") or [])]
    pending = [i["submissionId"] for i in list_all(api, "PENDING")]
    pending.reverse()  # 오래된 건부터
    print(f"내 담당 검토 중 {len(mine)}건, 검토 대기 {len(pending)}건, 필요 {need}건")
    if len(mine) + len(pending) < need:
        raise SystemExit(f"건이 모자랍니다 ({len(mine) + len(pending)} < {need}). --levels 를 줄이거나 마케팅 심의를 더 하세요.")
    if dry_run:
        return []
    ids = mine[:need]
    for sid in pending:
        if len(ids) >= need:
            break
        r = api.call(f"/legal-submissions/{sid}/start", "POST")
        if r.get("legalStatus") == "IN_REVIEW" and "SEND_OPINION" in (r.get("allowedActions") or []):
            ids.append(sid)
        else:
            print(f"   {sid}: 내 담당으로 못 만듦 ({r.get('legalStatus')}), 건너뜀")
    if len(ids) < need:
        raise SystemExit(f"담당으로 만든 건이 모자랍니다 ({len(ids)} < {need}).")
    print(f"준비 완료: {need}건을 내 담당·검토 중으로 만듦")
    return ids


def send(api: Api, sid: str, timeout: float) -> tuple[float | None, str | None, float]:
    start = time.perf_counter()
    try:
        api.call(f"/legal-submissions/{sid}/opinion", "POST", {"reason": OPINION},
                 {"Idempotency-Key": str(uuid.uuid4())}, timeout=timeout)
        return time.perf_counter() - start, None, 0.0
    except urllib.error.HTTPError as e:
        return None, f"HTTP {e.code}", time.perf_counter() - start
    except Exception as e:  # 네트워크 끊김·시간 초과 등도 실패로 센다
        return None, type(e).__name__, time.perf_counter() - start


def burst(api: Api, ids: list[str], timeout: float) -> list[tuple[float | None, str | None, float]]:
    barrier = threading.Barrier(len(ids))

    def one(sid):
        barrier.wait()  # 모든 스레드가 준비되면 한꺼번에 출발
        return send(api, sid, timeout)

    with ThreadPoolExecutor(max_workers=len(ids)) as ex:
        return list(ex.map(one, ids))


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--base", help="API 주소, 예: https://cosafy.vercel.app/api/v1")
    ap.add_argument("--email", help="법무 담당자 계정")
    ap.add_argument("--levels", type=int, nargs="+", default=[5, 10, 20], help="차례별 동시 요청 수 (기본 5 10 20)")
    ap.add_argument("--rest", type=float, default=20, help="차례 사이 쉬는 초 (기본 20)")
    ap.add_argument("--timeout", type=float, default=30, help="요청 하나를 기다리는 최대 초 (기본 30)")
    ap.add_argument("--break-p95", type=float, default=3.0, help="이 초를 넘으면 깨짐 (기본 3)")
    ap.add_argument("--no-stop", action="store_true", help="깨진 차례가 나와도 끝까지 진행")
    ap.add_argument("--label", default="", help="결과 파일 이름에 붙일 표시, 예: aws")
    ap.add_argument("--out", default="kpi_results", help="결과 저장 폴더 (기본 kpi_results)")
    ap.add_argument("--dry-run", action="store_true", help="쓸 수 있는 건 수만 보고 끝냄")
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

    if not args.base or not args.email:
        ap.error("--base 와 --email 이 필요합니다")

    api = Api(args.base)
    password = os.environ.get("COSAFY_PASSWORD") or getpass.getpass("비밀번호: ")
    api.call("/auth/login", "POST", {"email": args.email, "password": password, "loginType": "STAFF"})

    ids = prepare(api, sum(args.levels), args.dry_run)
    if args.dry_run:
        return

    now = datetime.now(timezone.utc).astimezone()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    path = out / f"load_opinion_{now:%Y%m%d_%H%M%S}{'_' + args.label if args.label else ''}.jsonl"
    meta = {
        "kind": "meta",
        "target": "opinion",
        "measuredAt": now.isoformat(timespec="seconds"),
        "label": args.label,
        "base": api.base,
        "machine": f"{platform.system()} {platform.machine()} / python {platform.python_version()}",
        "plan": f"동시 {args.levels}건, 건마다 다른 검토 건, 한 법무 계정, 의견 '{OPINION}'",
        "timeout": args.timeout,
        "breakP95": args.break_p95,
    }
    with path.open("w", encoding="utf-8") as f:
        f.write(json.dumps(meta, ensure_ascii=False) + "\n")
    print(f"기록: {path}")
    time.sleep(args.rest)  # [검토 시작] 요청이 끝나고 서버가 조용해진 뒤 출발

    rows: list[dict] = []
    pos = 0
    for k, n in enumerate(args.levels):
        batch_ids = ids[pos:pos + n]
        pos += n
        print(f"\n== 동시 {n}건 ({datetime.now():%H:%M:%S}) ==")
        result = burst(api, batch_ids, args.timeout)
        batch = [{"concurrent": n, "submissionId": sid, "sec": round(s, 4) if s is not None else None,
                  "error": e, "failSec": round(fs, 3) if e else None} for sid, (s, e, fs) in zip(batch_ids, result)]
        with path.open("a", encoding="utf-8") as f:
            for r in batch:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
        rows += batch
        lv = build_summary(batch, args.break_p95)["levels"][0]
        print(f"   성공 {lv['succeeded']} 실패 {lv['failed']} / 평균 {lv['sec'].get('mean', '-')}초 "
              f"p95 {lv['sec'].get('p95', '-')}초{' → 깨짐' if lv['broken'] else ''} {lv['failReasons'] or ''}")
        if lv["broken"] and not args.no_stop:
            print("   깨진 차례가 나와서 멈춤 (남은 건은 내 담당·검토 중으로 남음, 다음 실행 때 다시 씀)")
            break
        if k < len(args.levels) - 1:
            time.sleep(args.rest)

    s = build_summary(rows, args.break_p95)
    path.with_suffix(".summary.json").write_text(json.dumps(s, ensure_ascii=False, indent=2), encoding="utf-8")
    print_summary(s)
    print(f"저장: {path}")


if __name__ == "__main__":
    main()
