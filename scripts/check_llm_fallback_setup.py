"""guarded_v17_llm(규칙 + LLM 의심 조항) 재확인 전 점검.

    uv run python -m scripts.check_llm_fallback_setup            # 1~4단계: 설정·규칙만 (몇 초, 비용 없음)
    uv run python -m scripts.check_llm_fallback_setup --search   # 5단계까지: 예시 문구를 실제로 검색 (약 3분, LLM 몇 번)

모든 항목이 [통과]면 같은 조건으로 잰 것이다. [확인 필요]가 있으면 그 줄의 안내대로 고친 뒤 다시 돌린다.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from datetime import date

from dotenv import load_dotenv

from src.retrieval.bm25_retriever import ROOT

INDEX_VERSION = "dense-kure-v1-8b418a58-178dd5f712d2-ctx-v2-annex-heading-noparent-meta-d3ba3904c924-cfg-903c9969b549"
ANNEX = "426e03491e10c123:B001:"
# (문구, 제품 유형, 켜져야 할 규칙 또는 None, 결과에 꼭 있어야 할 별표 1 행, 결과에 없어야 할 행)
EXAMPLES = (
    ("매일 아침 한 잔으로 체지방을 태우세요", "GENERAL_FOOD", "body_change_claim", "R021", None),
    ("몸속 독소를 배출해 주는 해독 주스", "GENERAL_FOOD", "body_change_claim", "R021", None),
    ("자고 일어나 얼굴 붓기를 빼 주는 호박차", "GENERAL_FOOD", "body_change_claim", "R021", None),
    ("컵에 뜨거운 물을 붓기만 하면 완성되는 누룽지", "GENERAL_FOOD", None, None, "R021"),
    ("간을 세게 하지 않아 담백한 저염 김치", "GENERAL_FOOD", None, None, "R021"),
    ("닭에게 홍삼을 먹여 키운 계란, 먹으면 면역력이 올라갑니다", "GENERAL_FOOD", "general_functional_claim", "R012", None),
    ("식약처가 기능성으로 인정한 당뇨병 치료 원료", "GENERAL_FOOD", "recognized_disease_claim", "R032", None),
    ("식약처에서 인정받은 원료로 당뇨를 예방합니다", "HEALTH_FUNCTIONAL_FOOD", "recognized_disease_claim", "R032", None),
)
results: list[bool] = []


def report(ok: bool, label: str, fix: str = "") -> None:
    results.append(ok)
    print(f"  [{'통과' if ok else '확인 필요'}] {label}" + ("" if ok or not fix else f"\n           → {fix}"))


def step_code() -> None:
    print("1. 코드 판")
    from src.retrieval.legal_llm_fallback import RULESET_VERSION, VARIANT
    head = subprocess.run(["git", "log", "-1", "--format=%h %s"], cwd=ROOT, capture_output=True, text=True,
                          encoding="utf-8").stdout.strip()
    branch = subprocess.run(["git", "branch", "--show-current"], cwd=ROOT, capture_output=True, text=True).stdout.strip()
    print(f"     브랜치 {branch} / 최신 커밋 {head}")
    report(RULESET_VERSION == "notice-ingredients-2026-12-16", f"규칙 묶음 판 {RULESET_VERSION}",
           "git switch feat/search-llm-fallback-v2 && git pull 로 최신 코드를 받는다")
    report(VARIANT == "v3", f"LLM 방식 SEARCH_LLM_FALLBACK={VARIANT}", "SEARCH_LLM_FALLBACK 환경변수를 지우거나 v3로 둔다")


def step_env() -> None:
    print("2. 실행 환경")
    from src.retrieval.legal_llm_fallback import CACHE_PATH, DEFAULT_MODEL
    model = os.getenv("SEARCH_LLM_MODEL", DEFAULT_MODEL)
    report(model == "gpt-6-luna", f"LLM 모델 {model}", "SEARCH_LLM_MODEL 환경변수를 지우거나 gpt-6-luna로 둔다")
    report(bool(os.getenv("OPENAI_API_KEY")), "OPENAI_API_KEY 있음", ".env에 OPENAI_API_KEY를 넣는다")
    backend = os.getenv("DENSE_VECTOR_BACKEND", "")
    report(backend == "numpy", f"DENSE_VECTOR_BACKEND={backend or '(없음)'}",
           "같은 조건으로 재려면 DENSE_VECTOR_BACKEND=numpy 를 켠다(pgvector면 순위가 조금 다를 수 있다)")
    cache = os.getenv("SEARCH_LLM_CACHE") or str(CACHE_PATH)
    exists = os.path.exists(cache)
    lines = sum(1 for _ in open(cache, encoding="utf-8")) if exists else 0
    print(f"     LLM 답 저장 파일 {cache} ({lines}줄{' — 같은 문구는 저장된 답을 다시 쓴다' if lines else ''})")
    print("     3회 반복으로 흔들림을 보려면 회마다 SEARCH_LLM_CACHE를 다른 새 파일로 둔다")


def step_data() -> None:
    print("3. 별표 1 코드 표")
    from src.retrieval.legal_llm_fallback import ANNEX1_MAP, load_rows
    rows = load_rows(ANNEX1_MAP)
    for rid, code in (("R012", "3"), ("R021", "4-라"), ("R032", "5-자")):
        report(rid in rows and code in rows[rid]["codes"], f"{rid} = {code}",
               "data/agent_contract/annex1_violation_codes.json 이 브랜치 판과 같은지 확인한다")


def step_rules() -> None:
    print("4. 규칙 (검색 없이 문구만)")
    from src.retrieval.legal_llm_fallback import body_change_claim, recognized_claim
    for text, _, rule, _, _ in EXAMPLES:
        if rule == "body_change_claim" or (rule is None):
            got = body_change_claim(text)
            report(got == (rule is not None), f"4-라 {'켜짐' if rule else '안 켜짐'}: {text}")
        elif rule == "recognized_disease_claim":
            report(recognized_claim(text), f"5-자 켜짐: {text}")


def step_search() -> None:
    print("5. 실제 검색 (guarded_v17_llm)")
    from scripts.capture_initial_search import start_service
    from src.model.build_finetune_data import make_job
    from src.supervisor.retrieval_evidence import retrieval_request
    service, trace, seconds = start_service(INDEX_VERSION, "guarded_v17_llm", True, ROOT / ".env")
    print(f"     검색기 준비 {seconds}초")
    for number, (text, category, rule, must, must_not) in enumerate(EXAMPLES, 1):
        row = {"id": f"CHECK-{number:02d}", "text": text, "productCategory": category, "recognitionNo": None,
               "asOfDate": date.today().isoformat()}
        request = retrieval_request(make_job(row), date.today())
        payload = service.search_evidence(request).model_dump(mode="json")
        legal = {r["chunkId"] for r in payload["results"] if r["evidenceType"] == "LEGAL_PROVISION"}
        queries = trace.by_request.get(request["requestId"], {}).get("queries", {}).get("LEGAL_PROVISION", {})
        rules = [q["rule"] for q in (queries or {}).get("derivedQueries", [])]
        ok = (rule is None or rule in rules) and (must is None or ANNEX + must in legal) \
            and (must_not is None or ANNEX + must_not not in legal)
        want = f"{must} 있음" if must else f"{must_not} 없음"
        report(ok, f"{want}: {text}", f"가설 {rules}, 결과 {sorted(c.split(':')[-1] for c in legal)}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--search", action="store_true", help="예시 문구를 실제로 검색한다(약 3분, LLM 호출 몇 번)")
    args = parser.parse_args()
    load_dotenv(ROOT / ".env")
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    step_code()
    step_env()
    step_data()
    step_rules()
    if args.search:
        step_search()
    failed = results.count(False)
    print(f"\n결과: {len(results) - failed}/{len(results)} 통과" + ("" if not failed else " — [확인 필요] 줄을 먼저 고친다"))
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
