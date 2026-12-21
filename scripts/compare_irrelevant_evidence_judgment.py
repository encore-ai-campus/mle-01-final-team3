"""관련성이 낮아 보이는 법령 근거가 판정을 바꾸는지 비교한다 (개인 점검용, 운영 코드는 건드리지 않는다).

같은 광고를 판정 모델에 두 조건으로 넣는다.
  원본: 저장해 둔 검색 결과 그대로
  제거: 검색 결과에서 제목에 FILTER_TITLES(기본 어린이·유기식품)가 든 법령 근거를 뺀 것
검색은 다시 하지 않고 저장한 스냅샷(initial_search.jsonl)을 그대로 쓴다. 판정 서버만 부른다.

  1) 검색 스냅샷 점검만 (판정 서버 없이, 몇 초):
     python -m scripts.compare_irrelevant_evidence_judgment --dry-run
  2) 판정 비교 (판정 서버가 켜져 있어야 한다. 서버가 안 열리면 바로 멈춘다):
     python -m scripts.compare_irrelevant_evidence_judgment

결과: out-dir/judgment_compare.jsonl (조건별 판정), summary.md (달라진 광고 표).
결과가 다른 광고는 같은 조건을 한 번 더 돌려, 모델의 우연한 흔들림인지 구분한다.
키 값은 출력하지도 파일에 남기지도 않는다.
"""
from __future__ import annotations

import argparse
import copy
import json
import os
import time
from datetime import date
from pathlib import Path

import httpx
from dotenv import load_dotenv

from src.model.build_finetune_data import make_job
from src.retrieval.search_snapshot import ReplaySearch, read_jsonl, response_json
from src.supervisor.fixed_review import judge_with_http
from src.supervisor.retrieval_evidence import evaluate_with_search, retrieval_request, search_from_retrieval

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DIR = ROOT / "tmp" / "search_relevance"


def remove_titles(response: dict, titles: list[str]) -> tuple[dict, list[str]]:
    """제목에 titles 중 하나가 든 법령 근거를 뺀 사본과 빠진 chunkId."""
    clean = copy.deepcopy(response)
    kept, removed = [], []
    for item in clean["results"]:
        title = item.get("documentTitle") or ""
        if item["evidenceType"] == "LEGAL_PROVISION" and any(t in title for t in titles):
            removed.append(item["chunkId"])
        else:
            kept.append(item)
    clean["results"] = kept
    legal = sum(1 for r in kept if r["evidenceType"] == "LEGAL_PROVISION")
    if "LEGAL_PROVISION" in clean.get("targetStatuses", {}):
        clean["targetStatuses"]["LEGAL_PROVISION"]["count"] = legal
    return clean, removed


def summarize(completion: dict) -> dict:
    if completion["runStatus"] != "SUCCEEDED":
        return {"runStatus": completion["runStatus"], "error": (completion.get("error") or {}).get("code")}
    finding = completion["report"]["findings"][0]
    return {"runStatus": "SUCCEEDED", "decision": finding["decision"], "violationCode": finding["violationCode"],
            "sources": [item["reference"] for item in finding["sources"]],
            "referenceCases": [item["caseRef"] for item in finding["referenceCases"]]}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--snapshot", type=Path, default=DEFAULT_DIR / "initial_search.jsonl")
    parser.add_argument("--input", type=Path, default=DEFAULT_DIR / "golden34.jsonl")
    parser.add_argument("--env-file", type=Path, default=ROOT / ".env")
    parser.add_argument("--out-dir", type=Path, default=None)
    parser.add_argument("--titles", default="어린이,유기식품", help="쉼표로 구분. 제목에 들어 있으면 제거")
    parser.add_argument("--ids", help="쉼표로 구분한 광고 ID만 (없으면 해당 근거가 나온 광고 전체)")
    parser.add_argument("--no-recheck", action="store_true", help="결과가 달라진 광고를 다시 돌리지 않는다")
    parser.add_argument("--dry-run", action="store_true", help="판정 서버를 부르지 않고 스냅샷·제거 결과만 점검")
    parser.add_argument("--filtered-snapshot", type=Path,
                        help="제목으로 빼는 대신, 거르기 옵션(SEARCH_NOISE_FILTER)을 켜고 다시 검색한 스냅샷을 '제거' 조건으로 쓴다")
    args = parser.parse_args(argv)
    titles = [t for t in args.titles.split(",") if t]

    rows = {r["id"]: r for r in (json.loads(l) for l in args.input.read_text(encoding="utf-8").splitlines() if l.strip())}
    records = read_jsonl(args.snapshot, "initial_search")
    by_id = {r["sampleId"]: r for r in records}
    filtered = ({r["sampleId"]: r for r in read_jsonl(args.filtered_snapshot, "initial_search")}
                if args.filtered_snapshot else None)
    legal_ids = lambda response: [r["chunkId"] for r in response["results"] if r["evidenceType"] == "LEGAL_PROVISION"]
    plan = []
    for sample_id, record in by_id.items():
        if args.ids and sample_id not in args.ids.split(","):
            continue
        if filtered is not None:
            clean = filtered[sample_id]["response"]
            before, after = legal_ids(record["response"]), legal_ids(clean)
            removed = [c for c in before if c not in after]
            if before == after:
                continue
        else:
            clean, removed = remove_titles(record["response"], titles)
            if not removed:
                continue
        plan.append((sample_id, record, clean, removed))
    print(f"스냅샷 {len(records)}건 중 제거 대상 근거가 있는 광고 {len(plan)}건")

    def search_for(record: dict, response: dict) -> ReplaySearch:
        return ReplaySearch([{**record, "response": response, "responseSha256": record["responseSha256"]}])

    # 점검: 두 조건 모두 운영 코드가 근거로 읽을 수 있는지(스키마)·요청이 스냅샷과 맞는지 본다
    for sample_id, record, clean, removed in plan:
        row, job = rows[sample_id], make_job(rows[sample_id])
        as_of = date.fromisoformat(row["asOfDate"])
        for label, response in (("원본", record["response"]), ("제거", clean)):
            search = search_for(record, response)
            payload = response_json(search(retrieval_request(job, as_of)))
            evidence = search_from_retrieval(payload, job)
            assert not search.misses, f"{sample_id} {label}: 스냅샷 요청 불일치"
        print(f"  {sample_id}: 법령 근거 {sum(1 for r in record['response']['results'] if r['evidenceType'] == 'LEGAL_PROVISION')}"
              f" → {sum(1 for r in clean['results'] if r['evidenceType'] == 'LEGAL_PROVISION')}개 (뺀 것 {len(removed)})")
    if args.dry_run:
        print("점검 통과 (판정 서버는 부르지 않았습니다)")
        return 0

    load_dotenv(args.env_file)
    base_url, model = os.environ.get("AGENT_MODEL_BASE_URL"), os.environ.get("AGENT_MODEL_NAME")
    api_key = os.environ.get("AGENT_MODEL_API_KEY", "")
    if not base_url or not model:
        raise SystemExit("AGENT_MODEL_BASE_URL과 AGENT_MODEL_NAME이 필요합니다 (.env)")
    penalty = os.environ.get("AGENT_MODEL_FREQUENCY_PENALTY", "").strip()
    penalty = float(penalty) if penalty else None
    headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
    try:
        alive = httpx.get(f"{base_url.rstrip('/')}/models", headers=headers, timeout=20)
    except httpx.HTTPError as exc:
        raise SystemExit(f"판정 서버에 연결하지 못했습니다: {type(exc).__name__}")
    if alive.status_code != 200:
        raise SystemExit(f"판정 서버가 아직 열리지 않았습니다 (모델 목록 응답 {alive.status_code}). 켜진 뒤 다시 실행하세요")

    out_dir = args.out_dir or DEFAULT_DIR / f"judge_{time.strftime('%Y%m%d_%H%M%S')}"
    out_dir.mkdir(parents=True)
    results = []

    def run(sample_id, record, response, label, attempt):
        row, job = rows[sample_id], make_job(rows[sample_id])
        search = search_for(record, response)
        started = time.perf_counter()
        completion = evaluate_with_search(
            job, search, lambda j, s: judge_with_http(http, base_url, model, j, s, api_key, frequency_penalty=penalty),
            date.fromisoformat(row["asOfDate"]))
        item = {"id": sample_id, "condition": label, "attempt": attempt, **summarize(completion),
                "seconds": round(time.perf_counter() - started, 1)}
        results.append(item)
        print(sample_id, label, attempt, item.get("decision") or item.get("error"), item.get("violationCode") or "",
              f"{item['seconds']}s", flush=True)
        return item

    with httpx.Client(timeout=180) as http:
        for sample_id, record, clean, removed in plan:
            a = run(sample_id, record, record["response"], "원본", 1)
            b = run(sample_id, record, clean, "제거", 1)
            if not args.no_recheck and (a.get("decision"), a.get("violationCode")) != (b.get("decision"), b.get("violationCode")):
                run(sample_id, record, record["response"], "원본", 2)
                run(sample_id, record, clean, "제거", 2)
    (out_dir / "judgment_compare.jsonl").write_text(
        "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in results), encoding="utf-8")

    # 요약: 원본과 제거의 판정·위반코드가 다른 광고, 원본이 뺀 근거를 인용했는지
    basis = (f"거르기 옵션 스냅샷: {args.filtered_snapshot}" if args.filtered_snapshot
             else f"제거 기준 제목: {', '.join(titles)}")
    lines = ["# 관련성 낮은 근거 제거 전후 판정 비교", "", basis, "",
             "| 광고 | 원본 판정 | 제거 후 판정 | 원본이 뺀 근거를 인용 | 재실행 |", "|---|---|---|---|---|"]
    changed = cited = failed = 0
    for sample_id, record, clean, removed in plan:
        runs = [r for r in results if r["id"] == sample_id]
        orig = [r for r in runs if r["condition"] == "원본"]
        cleaned = [r for r in runs if r["condition"] == "제거"]
        if any("decision" not in r for r in runs):
            failed += 1
        o, c = orig[0], cleaned[0]
        same = (o.get("decision"), o.get("violationCode")) == (c.get("decision"), c.get("violationCode"))
        uses = any(any(chunk.split(":", 1)[-1] in ref or chunk in ref for chunk in removed) for ref in o.get("sources", []))
        changed += (not same)
        cited += uses
        again = "" if len(orig) == 1 else f"원본 {orig[1].get('decision')}/{orig[1].get('violationCode')}, 제거 {cleaned[1].get('decision')}/{cleaned[1].get('violationCode')}"
        lines.append(f"| {sample_id} | {o.get('decision')} {o.get('violationCode') or ''} | {c.get('decision')} {c.get('violationCode') or ''}"
                     f" | {'예' if uses else '아니오'} | {again} |")
    lines += ["", f"- 비교한 광고 {len(plan)}건, 판정이나 위반코드가 달라진 광고 {changed}건, 원본이 뺀 근거를 인용한 광고 {cited}건, 실행 실패 {failed}건"]
    (out_dir / "summary.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))
    print(f"\n결과 폴더: {out_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
