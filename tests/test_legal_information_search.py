from contextlib import nullcontext
from types import SimpleNamespace

from src.retrieval.search_evidence import EvidenceSearchService, _is_legal_information_question


def test_information_questions_are_distinct_from_advertising_claims():
    assert _is_legal_information_question("조제유 인터넷 표시사항 게시 예외는 무엇인가요?")
    assert _is_legal_information_question("식품 표시기준을 알려주세요")
    assert not _is_legal_information_question("면역력 강화에 도움이 됩니다")


def test_information_search_preserves_retriever_order_and_date_policy():
    class Retriever:
        pass

    # Use real dataclass hits because the service returns copies with rank set.
    from dataclasses import dataclass

    @dataclass
    class Hit:
        chunk_id: str
        rank: int = 0

    retriever = Retriever()
    retriever.search = lambda query, **options: (setattr(retriever, "options", options) or
                                                 [Hit("current"), Hit("future")])
    bundle = SimpleNamespace(retriever=retriever, encoder_lock=nullcontext())
    parsed = SimpleNamespace(topK={"LEGAL_PROVISION": 2}, asOfDate="2026-12-17",
                             datePolicy="FUTURE_PRECHECK", filters={},
                             claim=SimpleNamespace(text="시행 예정 조항의 기준은 무엇인가요?"))
    service = EvidenceSearchService()
    service.noise_filter = set()
    hits = service._search_target(bundle, parsed, "LEGAL_PROVISION", parsed.claim.text)
    assert [(h.chunk_id, h.rank) for h in hits] == [("current", 1), ("future", 2)]
    assert retriever.options["as_of_date"] == "2026-12-17"
    assert retriever.options["date_policy"] == "FUTURE_PRECHECK"
