"""광고 문구에 법령 검색 규칙이 걸리는지만 확인한다 (검색·LLM·DB를 쓰지 않는다).

  uv run python -m scripts.check_expression_rules data/data_evaluation/search_new_expression_candidates_v1.jsonl

서비스의 `_search_target`을 그대로 부르고, 검색을 시작하기 직전에 멈춰 추가 질문 목록만 꺼낸다.
규칙은 guarded_v18(운영 전략에서 LLM 질문만 뺀 것)을 쓴다. 검색 결과를 보지 않으므로 문항 선별에 써도 된다.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from types import SimpleNamespace


class _Stop(Exception):
    pass


class _Capture:
    """진행 표시 자리에 끼워 추가 질문 목록을 받고 바로 멈춘다."""

    def queries(self, _query, expansions):
        self.rules = [q.rule for q in expansions]
        raise _Stop


class RuleChecker:
    def __init__(self):
        from src.data_chunking import chunk_store as CS
        from src.retrieval import search_evidence as SE
        chunks = list(CS.iter_chunks(source=CS.TEXT_PATH))
        self.service = SE.EvidenceSearchService(legal_strategy="guarded_v18", retriever="neo4j_fused")
        self.bundle = SimpleNamespace(nutrients=SE.nutrient_requirements(chunks), herbal=SE.herbal_names(chunks),
                                      notice=SE.build_notice_table(chunks))

    def rules(self, case: dict) -> list[str]:
        from scripts.compare_search_methods import build_request
        from src.retrieval.evidence_contract import SearchRequest
        request = build_request(case)
        parsed = request if isinstance(request, SearchRequest) else SearchRequest.model_validate(request)
        capture = _Capture()
        try:
            self.service._search_target(self.bundle, parsed, "LEGAL_PROVISION", parsed.claim.text, progress=capture)
        except _Stop:
            return capture.rules
        raise RuntimeError("추가 질문 목록을 받지 못했습니다")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("path", type=Path)
    args = parser.parse_args(argv)
    checker = RuleChecker()
    for line in args.path.read_text(encoding="utf-8").splitlines():
        case = json.loads(line) if line.strip() else {}
        if "case_id" in case:
            print(case["case_id"], case.get("violation_type_code"), checker.rules(case), case["query"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
