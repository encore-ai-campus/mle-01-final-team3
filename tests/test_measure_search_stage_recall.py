"""scripts/measure_search_stage_recall.py의 계산 테스트. 저장된 결과 파일 없이 돈다."""
from scripts.measure_search_stage_recall import measure


def test_measure_separates_final_and_dropped_gold():
    search = {
        "results": [{"chunk_id": "law:A"}, {"chunk_id": "law:B"}],
        "candidate_audit": {"rejectedCandidates": [
            {"chunkId": "law:C", "stage": "FINAL_SELECTION", "reasonCode": "SELECTION_NOT_RETAINED", "rank": 14},
        ]},
    }
    found, dropped, absent = measure(search, ["law:B", "law:C", "law:D"])
    assert found["finalRank"] == 2 and found["candidate"] and found["dropped"] is None
    assert dropped["finalRank"] is None and dropped["candidate"] and dropped["candidateRank"] == 14
    assert dropped["dropped"] == ["FINAL_SELECTION/SELECTION_NOT_RETAINED"]
    assert not absent["candidate"] and absent["dropped"] == []


def test_measure_works_without_candidate_audit():
    assert measure({"results": [], "candidate_audit": None}, ["law:A"])[0]["candidate"] is False