"""최초 검색 응답 저장·재생과 1회 보완 검색 요청 (CoT·ReAct 실험용, 검색 쪽 인터페이스).

표준 라이브러리만 쓴다. Supervisor는 검색기 의존성(모델·색인) 없이 이 모듈을 import할 수 있다.
검색기 동작은 바꾸지 않는다. 응답 원문은 search_evidence()가 돌려준 §11 JSON을 그대로 저장한다.

- 저장: snapshot_record(sample_id, request, response) → JSONL 한 줄. 후보 ID·본문·순서·상태·버전을 손실 없이 담는다
- 재생: ReplaySearch(records)는 evaluate_with_search(job, search, judge, as_of)의 search 자리에 넣는 함수다.
  요청이 저장한 요청과 바이트 단위로 같을 때만 저장한 응답을 돌려준다 (A/B/C/D 공통 최초 근거)
- 보완 검색: supplementary_request()가 최초 요청에서 부족한 대상만 골라 같은 광고 문구·제품·기준일·날짜 정책·
  필터·색인 버전으로 새 요청을 만든다. merge_supplementary()는 최초 결과의 순서를 그대로 두고 새 후보만 뒤에 붙인다.
  재검색 여부·횟수·실패 처리는 Supervisor가 정한다. 이 모듈은 횟수를 세지 않는다.
"""
from __future__ import annotations

import copy
import hashlib
import json
from collections.abc import Callable, Iterable, Mapping
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from fvsrc.retrieval.audit_safety import audit_failure, optional_audit

SNAPSHOT_SCHEMA = "search-snapshot-v1"
SMOKE_NOTICE = "스모크 테스트이며 공식 성능 점수가 아님"
RETRY_SUFFIX = ":retry1"
INDEXED_TARGETS = frozenset({"LEGAL_PROVISION", "REFERENCE_CASE"})  # 색인을 쓰는 대상 (PRODUCT_FACT는 인정번호 조회)
DEFAULT_DEPTH_FACTOR = 2  # 보완 검색 topK = 최초 topK × 2 (팀 합의 전 기본값)


def canonical_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def sha256_json(value: Any) -> str:
    return hashlib.sha256(canonical_json(value).encode("utf-8")).hexdigest()


def response_json(response: Any) -> dict:
    """Preserve primary data; discard only optional diagnostics that cannot serialize."""
    if hasattr(response, "model_dump"):
        try:
            return response.model_dump(mode="json")
        except Exception as exc:
            # Essential serialization errors still propagate if this retry fails.
            payload = response.model_dump(mode="json",exclude={"candidateAudit"})
            audit_failure("response_json",exc)
            return {**payload,"candidateAudit":None}
    raw = dict(response)
    payload = copy.deepcopy({key:value for key,value in raw.items() if key != "candidateAudit"})
    if "candidateAudit" in raw:
        payload["candidateAudit"] = _copy_audit(raw["candidateAudit"])
    return payload


@optional_audit
def _copy_audit(value):
    json.dumps(value,allow_nan=False)
    return copy.deepcopy(value)


@optional_audit
def _merge_audits(audits, returned):
    events, counts = [], {}
    for audit in audits:
        events.extend(copy.deepcopy(audit["rejectedCandidates"]))
        for reason,count in audit["reasonCounts"].items():
            counts[reason] = counts.get(reason,0) + count
    for event in events:
        event["returned"] = (event["target"],event["chunkId"]) in returned
    return {"rejectedCandidates":events[:500], "totalRejected":sum(a["totalRejected"] for a in audits),
        "truncated":any(a["truncated"] for a in audits) or len(events)>500,
        "reasonCounts":counts,"coverage":"RETRIEVED_AND_GRAPH_CANDIDATES"}


def snapshot_record(sample_id: str, request: Mapping, response: Any, *, record_type: str = "initial_search",
                    smoke_test: bool = False, extra: Mapping | None = None) -> dict:
    """요청·응답 원문과 해시를 한 줄로 묶는다. extra에는 실행 설정·지연 시간·그래프 상태 등을 넣는다."""
    payload = response_json(response)
    record = {
        "schema": SNAPSHOT_SCHEMA, "recordType": record_type, "sampleId": sample_id,
        "smokeTest": smoke_test, **({"notice": SMOKE_NOTICE} if smoke_test else {}),
        "capturedAt": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "requestSha256": sha256_json(request), "responseSha256": sha256_json(payload),
        "request": copy.deepcopy(dict(request)), "response": payload,
    }
    if extra:
        record.update(copy.deepcopy(dict(extra)))
    return record


def write_jsonl(path: Path, records: Iterable[Mapping], *, overwrite: bool = False) -> None:
    path = Path(path)
    if path.exists() and not overwrite:
        raise FileExistsError(f"{path}가 이미 있습니다. 기존 스냅샷은 덮어쓰지 않습니다.")
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as fh:
        for record in records:
            fh.write(json.dumps(record, ensure_ascii=False) + "\n")


def read_jsonl(path: Path, record_type: str | None = None) -> list[dict]:
    with Path(path).open(encoding="utf-8") as fh:
        records = [json.loads(line) for line in fh if line.strip()]
    for record in records:
        if record.get("schema") != SNAPSHOT_SCHEMA:
            raise ValueError(f"{path}: 스냅샷 형식이 아닙니다 ({record.get('schema')!r})")
        if sha256_json(record["request"]) != record["requestSha256"] or \
                sha256_json(record["response"]) != record["responseSha256"]:
            raise ValueError(f"{path}: {record.get('sampleId')} 해시가 원문과 다릅니다")
    return [r for r in records if record_type is None or r["recordType"] == record_type]


class SnapshotMiss(LookupError):
    """저장한 요청과 다른 요청이 들어왔다 (광고 문구·기준일·runId 등 입력이 바뀜)."""


class ReplaySearch:
    """저장한 최초 검색 응답을 그대로 돌려주는 search 함수.

    evaluate_with_search()는 검색기 예외를 SEARCH_FAILED로 바꾸므로, 실행 후 misses가 비어 있는지 꼭 확인한다.
    """

    def __init__(self, records: Iterable[Mapping]):
        self._responses: dict[str, dict] = {}
        for record in records:
            key = record["requestSha256"]
            if key in self._responses and sha256_json(self._responses[key]) != record["responseSha256"]:
                raise ValueError(f"같은 요청에 서로 다른 응답이 저장됨: {record.get('sampleId')}")
            self._responses[key] = record["response"]
        self.misses: list[str] = []
        self.calls = 0

    def __call__(self, request: Mapping) -> dict:
        self.calls += 1
        key = sha256_json(request)
        if key not in self._responses:
            self.misses.append(str(request.get("requestId")))
            raise SnapshotMiss(f"저장된 최초 검색 응답이 없습니다: requestId={request.get('requestId')}")
        return copy.deepcopy(self._responses[key])


def supplementary_request(initial_request: Mapping, initial_response: Any, targets: Iterable[str], *,
                          top_k: Mapping[str, int] | None = None, context: str | None = None) -> dict:
    """최초 요청에서 부족한 대상만 다시 찾는 §11 요청.

    유지: runId·stage·claim.text·product(인정번호 포함)·filters·asOfDate·datePolicy, 색인 대상이면 최초 응답의 indexVersion.
    바꾸는 것: requestId(+":retry1"), searchTargets(부족한 대상만), topK(기본 최초 × 2, 줄일 수 없음),
    context(주면 claim.context만 교체, 질의 = 광고 문구 + "\\n" + context. 쓸지는 팀 합의 항목).
    검색기는 결정적이므로 같은 요청을 그대로 다시 보내면 같은 결과가 나온다. 깊이·문맥 중 하나는 달라야 의미가 있다.
    """
    response = response_json(initial_response)
    targets = list(targets)
    requested = list(initial_request["searchTargets"])
    if not targets or len(set(targets)) != len(targets):
        raise ValueError("보완 검색 대상은 1개 이상이고 중복이 없어야 합니다")
    if unknown := [t for t in targets if t not in requested]:
        raise ValueError(f"최초 요청에 없던 대상은 보완 검색할 수 없습니다: {unknown}")
    if response.get("requestId") != initial_request["requestId"]:
        raise ValueError("최초 요청과 최초 응답의 requestId가 다릅니다")
    if str(initial_request["requestId"]).endswith(RETRY_SUFFIX):
        raise ValueError("보완 검색 요청으로 다시 보완 검색할 수 없습니다 (최대 1회)")
    request = copy.deepcopy(dict(initial_request))
    request["requestId"] = f"{initial_request['requestId']}{RETRY_SUFFIX}"
    request["searchTargets"] = [t for t in requested if t in targets]  # 최초 요청의 대상 순서 유지
    depth = {t: int(initial_request["topK"][t]) * DEFAULT_DEPTH_FACTOR for t in request["searchTargets"]}
    for target, k in (top_k or {}).items():
        if target not in depth:
            raise ValueError(f"보완 검색 대상이 아닌 topK: {target}")
        if int(k) < int(initial_request["topK"][target]):
            raise ValueError(f"{target} topK는 최초 값({initial_request['topK'][target]})보다 작을 수 없습니다")
        depth[target] = int(k)
    request["topK"] = depth
    if INDEXED_TARGETS & set(request["searchTargets"]):
        version = response.get("indexVersion")
        if not version:  # 최초 검색이 색인을 열지 못함(FAILED). 같은 색인을 보장할 수 없다
            raise ValueError("최초 응답에 색인 버전이 없어 같은 색인으로 보완 검색할 수 없습니다")
        request["indexVersion"] = version  # 그사이 새 색인이 생겨도 같은 색인을 쓴다
    if context is not None:
        request["claim"] = {**request["claim"], "context": context}
    return request


def _result_key(item: Mapping) -> tuple[str, str]:
    return item["evidenceType"], item["chunkId"]


def merge_supplementary(initial_response: Any, retry_response: Any) -> dict:
    """최초 응답 + 보완 응답의 새 후보 → §11 응답 하나 (search_from_retrieval()에 그대로 넣을 수 있다).

    최초 결과는 순서·내용을 바꾸지 않는다. 보완 결과 중 최초에 없던 (대상, chunkId)만 보완 응답 순서대로 뒤에 붙인다.
    보완 대상이 FAILED이면 그 대상은 최초 상태를 유지한다 (실패 처리는 Supervisor 몫, 보완 기록은 retry 파일에 남는다).
    """
    initial, retry = response_json(initial_response), response_json(retry_response)
    if retry.get("asOfDate") != initial.get("asOfDate") or retry.get("datePolicy") != initial.get("datePolicy"):
        raise ValueError("보완 응답의 기준일·날짜 정책이 최초 응답과 다릅니다")
    merged = copy.deepcopy(initial)
    seen = {_result_key(item) for item in merged["results"]}
    usable = {t for t, s in retry.get("targetStatuses", {}).items() if s["status"] != "FAILED"}
    for item in retry.get("results", []):
        if item["evidenceType"] in usable and _result_key(item) not in seen:
            seen.add(_result_key(item))
            merged["results"].append(copy.deepcopy(item))
    for target in usable & set(merged["targetStatuses"]):
        count = sum(item["evidenceType"] == target for item in merged["results"])
        merged["targetStatuses"][target] = {"status": "FOUND" if count else "NO_MATCH", "count": count, "failure": None}
    statuses = [s["status"] for s in merged["targetStatuses"].values()]
    failed = statuses.count("FAILED")
    merged["status"] = ("FAILED" if statuses and failed == len(statuses) else "PARTIAL" if failed
                        else "FOUND" if merged["results"] else "NO_MATCH")
    audits = [r["candidateAudit"] for r in (initial,retry) if r.get("candidateAudit") is not None]
    if audits:
        merged["candidateAudit"] = _merge_audits(audits,seen)
    return merged


def supplementary_search(search: Callable[[dict], Any], initial_request: Mapping, initial_response: Any,
                         targets: Iterable[str], **options) -> tuple[dict, dict, dict]:
    """보완 검색 1회: (보완 요청, 보완 응답 원문, 병합 응답). 예외는 그대로 올린다 (Supervisor가 처리)."""
    request = supplementary_request(initial_request, initial_response, targets, **options)
    retry = response_json(search(request))
    return request, retry, merge_supplementary(initial_response, retry)


def annex_item_search(lookup: Callable[[dict, list[str]], Any], initial_request: Mapping, initial_response: Any,
                      head_chunk_ids: Iterable[str]) -> tuple[dict, dict, dict]:
    """구조 조회 보완 1회: 최초 결과에 있던 별표 1 호 머리행의 목 행을 붙인다.

    lookup은 EvidenceSearchService.annex_items(request, head_chunk_ids). 요청은 supplementary_request와 같은
    규칙(:retry1, 같은 입력·기준일·색인, LEGAL_PROVISION만)으로 만들고, 머리행 ID는 최초 응답에 있던 것만 받는다.
    반환은 supplementary_search와 같다: (보완 요청, 보완 응답 원문, 병합 응답).
    """
    heads = list(dict.fromkeys(head_chunk_ids))
    present = {item["chunkId"] for item in response_json(initial_response)["results"]
               if item["evidenceType"] == "LEGAL_PROVISION"}
    if not heads:
        raise ValueError("구조 조회할 머리행이 없습니다")
    if missing := [h for h in heads if h not in present]:
        raise ValueError(f"최초 법령 결과에 없는 머리행은 조회할 수 없습니다: {missing}")
    request = supplementary_request(initial_request, initial_response, ["LEGAL_PROVISION"])
    retry = response_json(lookup(request, heads))
    return request, retry, merge_supplementary(initial_response, retry)
