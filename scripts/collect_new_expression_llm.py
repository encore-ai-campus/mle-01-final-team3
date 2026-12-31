"""새 표현 광고의 의심 조항 LLM 답을 회차별로 받아 둔다 (OpenAI 호출, 2026-12-29 사용자 승인. 가상 문구만 보낸다).

  uv run python -m scripts.collect_new_expression_llm

DB와 검색은 쓰지 않는다. 받은 답은 compare_search_methods ablation --set newexpLlm<회차>가 읽는다. 이미 있는 답은 다시 묻지 않는다.
"""
from __future__ import annotations

import os
from concurrent.futures import ThreadPoolExecutor

from scripts.compare_search_methods import ABLATION_SETS, NEW_EXPRESSION, OPTIONS, REPS, build_request


def main() -> int:
    from dotenv import load_dotenv
    os.environ.update(OPTIONS)
    load_dotenv()
    from scripts.run_retrieval_poc import load_cases
    from src.retrieval.evidence_contract import SearchRequest
    from src.retrieval.legal_llm_fallback import LlmHypothesizer

    NEW_EXPRESSION.mkdir(parents=True, exist_ok=True)
    requests = [SearchRequest.model_validate(build_request(c)) for c in load_cases("all", ABLATION_SETS["newexp"])]
    if any((r.product.identifiers or {}).get("recognitionNo") for r in requests):
        raise SystemExit("인정번호가 있는 문항은 인정 기능까지 넘겨야 하므로 여기서 받지 않습니다")
    for rep in REPS:
        llm = LlmHypothesizer(cache_path=NEW_EXPRESSION / f"llm_answers_r{rep}.jsonl")
        with ThreadPoolExecutor(6) as pool:
            answers = list(pool.map(lambda r: llm.ask(r.claim.text, r.product.productCategory, []), requests))
        print(f"{rep}회차 {llm.model}: 문항 {len(answers)}, 새 호출 {llm.calls}, "
              f"의심 조항 없음 {sum(not a['suspects'] and not a['functional'] for a in answers)}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
