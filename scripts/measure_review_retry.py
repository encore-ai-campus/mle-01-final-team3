"""판정 전 재검색 루프(AGENT_REVIEW_RETRY, retry-v2)를 판정 모델까지 포함해 잰다.

같은 광고마다 두 조건을 돌려 비교한다.
- loop_off: 심의 그래프 + 계획 단계 (지금 사용자가 켜고 쓰는 설정. 루프 대신 안전장치 rescue)
- loop_on : 위 + 재검색 루프 + 3홉 인용 조항 확장 (review_retry)

재는 것
1. 루프 발동: 회차 수, 3홉으로 새로 붙은 인용 조항, 2회차(인용의 인용)까지 간 건수, LLM 재검색 수
2. 판정 정확도: 판정(적합/부적합)과 위반 코드가 정답과 맞는 비율
3. 정답 근거: 판정에 넘긴 법령 근거에 정답 조항(lawIds)이 들어 있는 비율, 루프가 붙인 조항 중 정답 조항
4. 시간: 판정 모델 호출·3홉 확장·루프가 새로 부른 검색 시간

처음 검색은 광고마다 한 번만 하고 두 조건이 같은 결과를 쓴다(캐시). LLM 검색 결과가 실행마다 달라져
조건 차이가 섞이는 것을 막기 위해서다. 그래서 두 조건의 전체 시간은 바로 비교하지 않고, 루프가 더한 시간만 따로 센다.

데이터 규칙
- 기본 입력은 모델 팀 dev78(CP12 dev78, 측정 전용)이다. 이 결과를 보고 검색·판정 규칙을 고치지 않는다.
- CP07 고정 Test(test_only/, CP07_FINAL_TEST_ONLY)는 받지 않는다. 경로에 들어 있으면 바로 멈춘다.
- 결과는 tmp/ 아래(커밋 안 됨)에 쓴다. 판정 모델 주소·키는 기록하지 않는다.

필요한 것: 판정 모델 서버(AGENT_MODEL_BASE_URL·AGENT_MODEL_NAME·AGENT_MODEL_API_KEY), 검색 색인,
Neo4j(3홉용, 없으면 루프가 아무것도 못 붙인다), guarded_v17_llm이면 OPENAI_API_KEY.

    uv run python -m scripts.measure_review_retry --preflight          # 준비 상태만 확인 (판정 안 함)
    uv run python -m scripts.measure_review_retry --limit 3            # 3건만 시험
    uv run python -m scripts.measure_review_retry                      # dev78 전체 (약 15~20분)
    uv run python -m scripts.measure_review_retry --resume --output tmp/experiments/review_retry/<폴더>
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import statistics
import sys
import time
from collections import Counter
from datetime import date, datetime
from functools import partial
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FALLBACK = ROOT / "tmp/experiments/llm_fallback"
DEFAULT_INPUT = FALLBACK / "dev78_input.jsonl"
DEFAULT_ANSWERS = FALLBACK / "dev78_answer.jsonl"
DEFAULT_SET_NAME = "CP12 dev78 (측정 전용)"
CONDITIONS = ("loop_off", "loop_on")
FORBIDDEN = ("test_only", "CP07_FINAL_TEST_ONLY")

logger = logging.getLogger("measure_review_retry")


# ── 입력 ─────────────────────────────────────────────────────────

def refuse_forbidden(*paths: Path) -> None:
    for path in paths:
        if any(word.lower() in str(path).lower() for word in FORBIDDEN):
            raise SystemExit(f"고정 Test 세트는 쓰지 않습니다: {path}")


def read_jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def load_cases(input_path: Path, answers_path: Path, ids: list[str] | None, limit: int | None) -> list[dict]:
    refuse_forbidden(input_path, answers_path)
    answers = {row["id"]: row for row in read_jsonl(answers_path)}
    cases = []
    for row in read_jsonl(input_path):
        if ids and row["id"] not in ids:
            continue
        if row["id"] not in answers:
            raise SystemExit(f"정답 파일에 없는 표본: {row['id']}")
        cases.append({**row, "answer": answers[row["id"]]})
    return cases[:limit] if limit else cases


# ── 채점 ─────────────────────────────────────────────────────────

def finding_of(completion: dict | None) -> dict | None:
    if not completion or completion.get("runStatus") != "SUCCEEDED":
        return None
    findings = (completion.get("report") or {}).get("findings") or []
    return findings[0] if findings else None


def score(completion: dict | None, answer: dict, legal_ids: list[str], retry_log: list[dict]) -> dict:
    """판정·코드 정답 여부와 정답 근거 포함 여부. 정답: 판정이 같고, 부적합이면 위반 코드가 정답 코드 중 하나."""
    finding = finding_of(completion)
    gold_laws = set(answer.get("lawIds") or [])
    added = [cid for entry in retry_log for cid in entry.get("added") or []]
    row = {
        "status": (completion or {}).get("runStatus", "NO_COMPLETION"),
        "error": ((completion or {}).get("error") or {}).get("code"),
        "decision": finding and finding.get("decision"),
        "code": finding and finding.get("violationCode"),
        "goldDecision": answer["decision"],
        "goldCodes": answer.get("codes") or [],
        "legalCount": len(legal_ids),
        "goldLawInEvidence": bool(gold_laws & set(legal_ids)) if gold_laws else None,
        "goldLawAddedByLoop": sorted(gold_laws & set(added)),
        "citedChunkIds": [s.get("chunkId") for s in (finding or {}).get("sources") or []],
        "flags": [f.get("rule") for f in ((completion or {}).get("report") or {}).get("legalCheckFlags") or []],
    }
    row["decisionCorrect"] = finding is not None and row["decision"] == row["goldDecision"]
    row["correct"] = row["decisionCorrect"] and (row["decision"] == "SUITABLE" or row["code"] in row["goldCodes"])
    return row


# ── 실행 ─────────────────────────────────────────────────────────

class Clock:
    """감싼 함수가 쓴 시간을 이름별로 더한다."""

    def __init__(self):
        self.seconds: Counter = Counter()

    def wrap(self, name, fn):
        def run(*args, **kwargs):
            started = time.monotonic()
            try:
                return fn(*args, **kwargs)
            finally:
                self.seconds[name] += time.monotonic() - started
        return run


class CachedSearch:
    """같은 광고·같은 전략의 검색은 한 번만 한다 (두 조건이 같은 처음 검색을 쓰도록)."""

    def __init__(self, search_with):
        self.search_with, self.cache, self.clock = search_with, {}, None

    def reset(self):
        self.cache = {}

    def __call__(self, strategy: str):
        def search(request, **kwargs):
            key = (strategy, json.dumps(request, sort_keys=True, ensure_ascii=False))
            if key not in self.cache:
                started = time.monotonic()
                self.cache[key] = self.search_with(strategy)(request, **kwargs)
                if self.clock is not None:
                    self.clock.seconds["newSearch"] += time.monotonic() - started
            return self.cache[key]
        return search


def build_runtime(args):
    """워커(review_worker._process)와 같은 방식으로 검색기·계획·보완 검색·루프·판정 모델을 준비한다."""
    import httpx

    from src.retrieval.search_evidence import initialize_search, search_evidence
    from src.supervisor.experiment_options import R3bSupplement
    from src.supervisor.fixed_review import judge_with_http
    from src.supervisor.review_plan import plan_review
    from src.supervisor.review_retry import RetryPolicy, make_hop_augmenter
    from src.supervisor.review_worker import _strategy_switch

    strategy = args.legal_strategy
    if strategy == "guarded_v17_llm" and not os.environ.get("OPENAI_API_KEY"):
        logger.warning("OPENAI_API_KEY가 없어 LLM 의심 조항 없이 규칙만으로 검색합니다 (운영 조건과 다름).")
    service = initialize_search(args.index_version, graph_expansion=True, legal_strategy=strategy,
                                retriever=args.retriever)
    model_url, model_name = os.environ.get("AGENT_MODEL_BASE_URL"), os.environ.get("AGENT_MODEL_NAME")
    model_key = os.environ.get("AGENT_MODEL_API_KEY", "")
    penalty = os.environ.get("AGENT_MODEL_FREQUENCY_PENALTY", "").strip()
    client = httpx.Client(timeout=60)

    def judge(job, search):
        return judge_with_http(client, model_url, model_name, job, search, model_key,
                               prompt_variant=args.prompt_variant,
                               frequency_penalty=float(penalty) if penalty else None)

    return {
        "service": service, "strategy": strategy, "client": client, "judge": judge,
        "search_with": CachedSearch(_strategy_switch(service, search_evidence, strategy)),
        "supplement": R3bSupplement(service.annex_items),
        "planner": partial(plan_review, configured_strategy=strategy, supplement_available=True),
        "retry": RetryPolicy(limit=args.retry_limit),
        # --hop-filter: 운영 AGENT_REVIEW_RETRY_HUB_FILTER=on과 같다 (공통 인용 + 적용 대상 열거 조항 제외)
        "hop": make_hop_augmenter(partial(service.hop_items, filter_hubs=True) if args.hop_filter else service.hop_items),
        "model": {"name": model_name, "frequencyPenalty": float(penalty) if penalty else None,
                  "configured": bool(model_url and model_name)},
    }


def run_condition(rt: dict, case: dict, condition: str) -> dict:
    from src.model.build_finetune_data import make_job
    from src.supervisor.review_graph import evaluate_with_graph

    clock, trace = Clock(), {}
    rt["search_with"].clock = clock
    search_with = rt["search_with"]
    options = {}
    if condition == "loop_on":
        options = {"retry": rt["retry"], "hop": clock.wrap("hop", rt["hop"])}
    job = make_job(case)
    started = time.monotonic()
    try:
        completion = evaluate_with_graph(job, search_with(rt["strategy"]), clock.wrap("judge", rt["judge"]),
                                         date.fromisoformat(case["asOfDate"]), supplement=rt["supplement"],
                                         planner=rt["planner"], search_with=search_with, trace=trace, **options)
        crash = None
    except Exception as exc:  # noqa: BLE001 - 한 건 오류로 측정 전체를 멈추지 않는다
        logger.exception("측정 오류 id=%s 조건=%s", case["id"], condition)
        completion, crash = None, f"{type(exc).__name__}: {exc}"
    total = time.monotonic() - started
    retry_log = trace.get("retryLog", [])
    return {
        "id": case["id"], "cond": condition, "category": case.get("productCategory"),
        **score(completion, case["answer"], trace.get("legalChunkIds", []), retry_log),
        "crash": crash,
        "retryLog": retry_log, "retryMethods": trace.get("retryMethods", []),
        "openaiCalls": trace.get("openaiCalls", 0), "planStrategy": (trace.get("plan") or {}).get("strategy"),
        "seconds": {"total": round(total, 2), "judge": round(clock.seconds["judge"], 2),
                    "hop": round(clock.seconds["hop"], 2), "newSearch": round(clock.seconds["newSearch"], 2)},
    }


# ── 요약 ─────────────────────────────────────────────────────────

def p95(values: list[float]) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    return round(ordered[min(len(ordered) - 1, int(round(0.95 * (len(ordered) - 1))))], 2)


def summarize(rows: list[dict]) -> dict:
    by = {c: [r for r in rows if r["cond"] == c] for c in CONDITIONS}
    out: dict = {"conditions": {}}
    for cond, items in by.items():
        if not items:
            continue
        judged = [r for r in items if r["status"] == "SUCCEEDED"]
        gold_known = [r for r in items if r["goldLawInEvidence"] is not None]
        out["conditions"][cond] = {
            "n": len(items), "succeeded": len(judged),
            "failures": dict(Counter(r["error"] or r["status"] for r in items if r["status"] != "SUCCEEDED")),
            "correct": sum(r["correct"] for r in items),
            "decisionCorrect": sum(r["decisionCorrect"] for r in items),
            "goldLawInEvidence": f"{sum(r['goldLawInEvidence'] for r in gold_known)}/{len(gold_known)}",
            "avgLegalCount": round(statistics.mean(r["legalCount"] for r in items), 2),
            "flagged": sum(bool(r["flags"]) for r in items),
            "openaiCallsTotal": sum(r["openaiCalls"] for r in items),
            "judgeSecondsAvg": round(statistics.mean(r["seconds"]["judge"] for r in judged), 2) if judged else None,
            "judgeSecondsP95": p95([r["seconds"]["judge"] for r in judged]),
        }
    on = by["loop_on"]
    if on:
        rounds = Counter(len(r["retryLog"]) for r in on)
        hop_rows = [e for r in on for e in r["retryLog"] if e["method"] == "hop"]
        extra = [r["seconds"]["hop"] + (r["seconds"]["newSearch"] if any(e["method"] != "hop" for e in r["retryLog"])
                                        else 0.0) for r in on]
        out["loop"] = {
            "casesWithRound": sum(1 for r in on if r["retryLog"]),
            "roundsDistribution": {str(k): v for k, v in sorted(rounds.items())},
            "casesWithNewProvision": sum(1 for r in on if any(e.get("added") for e in r["retryLog"])),
            "casesReachingSecondRoundAdd": sum(1 for r in on
                                               if len(r["retryLog"]) >= 2 and r["retryLog"][1].get("added")),
            "addedProvisionsTotal": sum(len(e.get("added") or []) for e in hop_rows),
            "llmResearches": sum(1 for r in on for e in r["retryLog"] if e["method"] != "hop"),
            "casesGoldAddedByLoop": sum(1 for r in on if r["goldLawAddedByLoop"]),
            "loopExtraSecondsAvg": round(statistics.mean(extra), 2),
            "loopExtraSecondsP95": p95(extra),
        }
    pairs = {(r["id"]): {} for r in rows}
    for r in rows:
        pairs[r["id"]][r["cond"]] = r
    changed = []
    for cid, pair in pairs.items():
        off, on_row = pair.get("loop_off"), pair.get("loop_on")
        if off and on_row and (off["decision"], off["code"], off["status"]) != (on_row["decision"], on_row["code"],
                                                                                on_row["status"]):
            changed.append({"id": cid, "off": [off["decision"], off["code"], off["correct"]],
                            "on": [on_row["decision"], on_row["code"], on_row["correct"]],
                            "loopAdded": [c for e in on_row["retryLog"] for c in e.get("added") or []]})
    out["changed"] = changed
    return out


def summary_markdown(manifest: dict, summary: dict) -> str:
    lines = [f"# 재검색 루프 판정 포함 측정 ({manifest['createdAt'][:10]})", "",
             f"- 세트: {manifest['setName']} · {manifest['caseCount']}건 · 정답 파일 `{manifest['answers']}`",
             f"- 전략: `{manifest['strategy']}` · 검색기 `{manifest['retriever']}` · 루프 상한 {manifest['retryLimit']} "
             f"· 규칙 `{manifest['retryRules']}`",
             f"- 판정 모델: `{manifest['model']['name']}` · frequency_penalty {manifest['model']['frequencyPenalty']}",
             f"- 그래프(3홉): {'있음' if manifest['graphAvailable'] else '없음 — 루프가 인용 조항을 붙일 수 없음'}",
             "- 처음 검색은 두 조건이 같은 결과를 쓴다(캐시). 다른 서버·조건의 숫자와 바로 비교하지 않는다.", "",
             "## 조건별 결과", "",
             "| 조건 | 정답 | 판정만 정답 | 성공 | 정답 근거 포함 | 평균 법령 근거 수 | 점검 표시 | 판정 평균(초) | 판정 p95(초) |",
             "|---|---|---|---|---|---|---|---|---|"]
    for cond, c in summary["conditions"].items():
        lines.append(f"| {cond} | {c['correct']}/{c['n']} | {c['decisionCorrect']}/{c['n']} | {c['succeeded']}/{c['n']} "
                     f"| {c['goldLawInEvidence']} | {c['avgLegalCount']} | {c['flagged']} | {c['judgeSecondsAvg']} "
                     f"| {c['judgeSecondsP95']} |")
    if loop := summary.get("loop"):
        lines += ["", "## 루프 발동 (loop_on)", "",
                  f"- 한 회차 이상 돈 건수: {loop['casesWithRound']}",
                  f"- 회차 분포: {loop['roundsDistribution']}",
                  f"- 3홉으로 새 인용 조항이 붙은 건수: {loop['casesWithNewProvision']} (붙은 조항 합계 {loop['addedProvisionsTotal']})",
                  f"- 2회차(인용의 인용)에서도 새 조항이 붙은 건수: {loop['casesReachingSecondRoundAdd']}",
                  f"- LLM 재검색 횟수: {loop['llmResearches']}",
                  f"- 루프가 붙인 조항 중 정답 조항이 있는 건수: {loop['casesGoldAddedByLoop']}",
                  f"- 루프가 더한 시간: 평균 {loop['loopExtraSecondsAvg']}초 · p95 {loop['loopExtraSecondsP95']}초"]
    lines += ["", f"## 판정이 달라진 표본 ({len(summary['changed'])}건)", ""]
    if summary["changed"]:
        lines += ["| id | loop_off (판정, 코드, 정답) | loop_on (판정, 코드, 정답) | 루프가 붙인 조항 |", "|---|---|---|---|"]
        lines += [f"| {c['id']} | {c['off']} | {c['on']} | {', '.join(c['loopAdded']) or '-'} |" for c in summary["changed"]]
    else:
        lines.append("없음")
    return "\n".join(lines) + "\n"


# ── 진입점 ───────────────────────────────────────────────────────

def preflight(rt: dict) -> int:
    """판정 없이 준비 상태만 본다. 주소·키 값은 출력하지 않는다."""
    import httpx

    ok = True
    print(f"검색 전략: {rt['strategy']} · OPENAI_API_KEY {'있음' if os.environ.get('OPENAI_API_KEY') else '없음'}")
    graph = getattr(rt["service"], "graph", None)
    print(f"그래프(Neo4j): {'연결 설정 있음' if graph is not None else '없음 — 3홉 확장 불가'}")
    ok &= graph is not None
    if not rt["model"]["configured"]:
        print("판정 모델: AGENT_MODEL_BASE_URL·AGENT_MODEL_NAME이 비어 있음")
        return 1
    base = os.environ["AGENT_MODEL_BASE_URL"].rstrip("/")
    key = os.environ.get("AGENT_MODEL_API_KEY", "")
    try:
        response = rt["client"].get(f"{base}/models", headers={"Authorization": f"Bearer {key}"} if key else {},
                                    timeout=10)
        served = [m.get("id") for m in response.json().get("data", [])] if response.status_code == 200 else []
        print(f"판정 모델 서버: HTTP {response.status_code} · 제공 모델 {served}")
        if rt["model"]["name"] not in served:
            print(f"  설정한 모델 이름 {rt['model']['name']!r}이 서버 목록에 없음")
            ok = False
    except httpx.HTTPError as exc:
        print(f"판정 모델 서버에 연결하지 못함: {type(exc).__name__}")
        ok = False
    print("준비 완료" if ok else "준비 안 됨")
    return 0 if ok else 1


def main() -> int:
    from dotenv import load_dotenv

    from src.supervisor.review_retry import DEFAULT_RETRY_LIMIT, RETRY_RULES_VERSION

    load_dotenv(ROOT / ".env", override=False)  # 워커와 같은 설정을 읽는다 (값은 출력하지 않는다)
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--input", type=Path, default=DEFAULT_INPUT)
    parser.add_argument("--answers", type=Path, default=DEFAULT_ANSWERS)
    parser.add_argument("--set-name", default=DEFAULT_SET_NAME)
    parser.add_argument("--ids", nargs="*", help="이 표본만 잰다")
    parser.add_argument("--limit", type=int, help="앞에서 N건만 잰다 (시험용)")
    parser.add_argument("--conditions", nargs="+", choices=CONDITIONS, default=list(CONDITIONS))
    parser.add_argument("--legal-strategy", default=os.environ.get("SEARCH_LEGAL_STRATEGY") or "guarded_v17_llm")
    parser.add_argument("--retriever", default=os.environ.get("SEARCH_RETRIEVER") or "neo4j_fused")  # 워커 기본과 같게
    parser.add_argument("--index-version")
    parser.add_argument("--prompt-variant", default="baseline")
    parser.add_argument("--retry-limit", type=int, default=DEFAULT_RETRY_LIMIT)
    parser.add_argument("--hop-filter", action="store_true", help="3홉에서 적용 대상 열거 조항을 거른다 (기본 끔)")
    parser.add_argument("--output", type=Path, help="결과 폴더 (기본 tmp/experiments/review_retry/<시각>)")
    parser.add_argument("--resume", action="store_true", help="결과 폴더의 rows.jsonl에 있는 표본·조건은 건너뛴다")
    parser.add_argument("--preflight", action="store_true", help="준비 상태만 확인하고 끝낸다")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

    cases = load_cases(args.input, args.answers, args.ids, args.limit)
    rt = build_runtime(args)
    if args.preflight:
        return preflight(rt)
    if not rt["model"]["configured"]:
        raise SystemExit("판정 모델 주소·이름(AGENT_MODEL_BASE_URL, AGENT_MODEL_NAME)을 .env에 넣어 주세요.")

    out = args.output or ROOT / "tmp/experiments/review_retry" / datetime.now().strftime("%Y%m%d-%H%M")
    out.mkdir(parents=True, exist_ok=True)
    rows_path = out / "rows.jsonl"
    rows = read_jsonl(rows_path) if args.resume and rows_path.exists() else []
    done = {(r["id"], r["cond"]) for r in rows}
    manifest = {
        "createdAt": datetime.now().isoformat(timespec="seconds"), "setName": args.set_name,
        "input": str(args.input.relative_to(ROOT) if args.input.is_relative_to(ROOT) else args.input),
        "answers": str(args.answers.relative_to(ROOT) if args.answers.is_relative_to(ROOT) else args.answers),
        "caseCount": len(cases), "conditions": args.conditions, "strategy": rt["strategy"],
        "retriever": args.retriever, "indexVersion": getattr(rt["service"], "_default_version", None) or args.index_version,
        "retryLimit": args.retry_limit, "retryRules": RETRY_RULES_VERSION, "hopFilter": args.hop_filter, "model": rt["model"],
        "graphAvailable": getattr(rt["service"], "graph", None) is not None,
        "openaiKey": bool(os.environ.get("OPENAI_API_KEY")),
    }
    if not manifest["graphAvailable"]:
        logger.warning("그래프(Neo4j)가 없어 3홉 확장이 아무것도 붙이지 못합니다. 루프 발동 측정이 의미 없을 수 있습니다.")
    (out / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")

    started = time.monotonic()
    with rows_path.open("a", encoding="utf-8") as sink:
        for i, case in enumerate(cases, 1):
            rt["search_with"].reset()
            for condition in args.conditions:
                if (case["id"], condition) in done:
                    continue
                row = run_condition(rt, case, condition)
                rows.append(row)
                sink.write(json.dumps(row, ensure_ascii=False) + "\n")
                sink.flush()
                added = sum(len(e.get("added") or []) for e in row["retryLog"])
                print(f"[{i}/{len(cases)}] {case['id']} {condition}: {row['decision']} {row['code'] or ''} "
                      f"정답={'O' if row['correct'] else 'X'} 회차={len(row['retryLog'])} 새 조항={added} "
                      f"판정 {row['seconds']['judge']}초", flush=True)
    rt["client"].close()

    summary = summarize(rows)
    (out / "summary.json").write_text(json.dumps({"manifest": manifest, **summary}, ensure_ascii=False, indent=2),
                                      encoding="utf-8")
    (out / "summary.md").write_text(summary_markdown(manifest, summary), encoding="utf-8")
    print(f"\n끝 ({(time.monotonic() - started) / 60:.1f}분). 결과: {out}")
    print(summary_markdown(manifest, summary))
    return 0


if __name__ == "__main__":
    sys.exit(main())
