"""골든셋(model_candidates) → 판정 모델 학습·평가 JSONL (한 줄 = {"prompt": [...], "completion": [...]}).

prompt는 Agent가 운영에서 모델에 보내는 supervisor.fixed_review.model_messages()로 만든다.
학습·평가와 운영의 입력이 같아지고, 파인튜닝 가이드 10.4의 eval_judge.py가 그대로 읽는다.

근거(evidence)를 채우는 방법
- oracle: 라벨러가 확정한 근거(evidenceSnapshot)의 청크를 원문 그대로 넣는다. 모델 자체의 판정 오류를 본다.
- retrieved: 실제 검색기(search_evidence)로 찾은 근거를 넣는다. 운영과 같은 경로다 (--index-version 필요).
두 방식 모두 quote는 청크 전문, citation·allowedCodes·conditions는 Agent가 운영에서 계산하는 값과 같은 규칙이다.

상품 사실은 운영과 같은 경로로만 얻는다 (라벨은 입력이 아니라 비교용):
- 모델 입력의 productFacts·FACT 근거는 recognitionNo(건강기능식품 개별인정형)로 조회한 결과에서만 온다.
  oracle은 운영과 같은 조회(ProductFactIndex), retrieved는 검색기가 PRODUCT_FACT를 함께 찾는다.
  라벨의 productFacts 문장은 입력에 넣지 않고, 라벨의 fact: 근거와 실제 조회 결과가 같은지만 매니페스트에 남긴다.
- 라벨이 fact: 근거를 쓰는데 recognitionNo가 없거나 제품군이 건강기능식품이 아니면 운영 경로로 만들 수 없어 건너뛴다.
  원본 레코드(data/data_chunking/records)가 없어 조회할 수 없는 표본도 건너뛴다.
- recognitionNo는 건강기능식품 개별인정형에만 넣는다. 그 밖의 표본에 있거나 형식이 틀리면 멈춘다.
- 같은 groupId나 같은 광고 문구가 서로 다른 split에 있으면 데이터 누수로 멈춘다 (split 필터와 상관없이 전체 표본을 본다).

--split으로 골든셋의 split(train/validation/test) 표본만 변환한다. 출력 파일 이름은 파인튜닝 가이드 10.1절과 같다:
train → train.jsonl, validation+retrieved → validation.jsonl·eval-retrieved.jsonl, validation+oracle → eval-oracle.jsonl,
test+retrieved → test-retrieved.jsonl, split을 주지 않으면 eval-<mode>.jsonl.
학습(train)에는 정답 근거가 검색 결과에 없는 표본을 쓰지 않는다(없는 ID를 인용하도록 배우게 된다). 건너뛰고 매니페스트에 남긴다.
운영(fixed_review.evaluate_search)이 판정 모델을 부르지 않는 입력(조문 위치가 있는 법령 근거가 없는 경우 등)은 두 방식 모두
건너뛰고 매니페스트(skipped·noModelCall)에 남긴다. 예: oracle에서 정답 근거가 없는 적합 표본은 근거 0개 프롬프트가 되는데,
운영에서는 NO_EVIDENCE로 끝나 모델이 이런 입력을 받지 않는다. 조건은 운영 함수를 그대로 호출해 판단한다.
--tokenizer를 주면 프롬프트+정답이 --max-tokens(기본 4096)를 넘는 표본은 빼고 매니페스트(skipped·tokenOverflow)에 남긴다.
학습·평가 스크립트(train_judge.py·eval_judge.py)가 4,096토큰을 넘는 입력을 받지 않기 때문이다.
매니페스트의 provenance에는 커밋, 검색 설정(색인 버전·검색 방식·질의 확장 전략·그래프 확장), 원본 레코드 해시를 남긴다.

retrieved는 운영 워커(review_worker)처럼 그래프 짝 조항 확장을 켜고 검색한다. 접속 정보는 워커와 같은 저장소 .env의
SEARCH_GRAPH_NEO4J_URI·_USER·_PASSWORD·_DATABASE다. 검색기는 그래프 조회가 실패해도 오류 없이 확장만 생략하는데,
그러면 그 표본의 입력이 운영과 달라지므로 접속 정보가 없거나 조회가 한 번이라도 실패하면 변환을 멈춘다.
변환에 실제로 쓴 짝 조항 수와 해시를 provenance.search.graph에 남긴다. 끄는 것(--no-graph)은 이전 데이터와 비교할 때만 쓴다.

판정이 없는 표본(HOLD 등)과 승인 전(DRAFT) 표본은 기본으로 거절한다. 파일럿 점검에만 --allow-draft를 쓴다.
JSONL에는 모델 입력과 정답만 넣고, 표본 id·근거·건너뛴 표본은 같은 이름의 .manifest.json에 남긴다.
"""

import argparse
import csv
import hashlib
import json
import logging
import re
import subprocess
import sys
from collections import Counter
from datetime import date
from pathlib import Path

from dotenv import load_dotenv

from src.retrieval import graph_expansion
from src.retrieval.product_applicability import scope_conditions
from src.retrieval.product_fact_lookup import ProductFactIndex, ProductFactSourceMissing, canonical_recognition_no
from src.supervisor import fixed_review
from src.supervisor.fixed_review import FixedEvidence, FixedSearchResult, evaluate_search, model_messages
from src.supervisor.violation_codes import VIOLATION_CODES, allowed_codes, load_annex1_codes

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_GOLD = ROOT / "data" / "data_evaluation" / "model_candidates_v1.jsonl"
DEFAULT_CHUNKS = ROOT / "data" / "data_chunking" / "text_chunks.jsonl"
DEFAULT_REGISTRY = ROOT / "data" / "document_registry.csv"
DEFAULT_OUT = ROOT / "tmp" / "finetune"
ID_TYPES = {"law": "LEGAL_PROVISION", "case": "REFERENCE_CASE"}
HFF = "HEALTH_FUNCTIONAL_FOOD"
# retrieved 변환의 검색 설정. 운영 워커(review_worker)와 같은 법령 검색 전략·그래프 확장으로 근거를 찾아야
# 학습·서빙 입력이 어긋나지 않는다. 매니페스트에 그대로 남긴다.
# guarded_v17_llm은 광고 문구를 OpenAI로 보낸다. 보내도 되는 데이터인지 확인한 뒤 실행한다
SEARCH_SETTINGS = {"retriever": "fused", "graph_expansion": True, "legal_strategy": "guarded_v17_llm"}
# 검색기(search_evidence._legal_citation)와 같은 규칙: 조·별표·별지·부칙이 있는 위치만 citation으로 쓴다
CITATION = re.compile(r"제\s*\d+(?:의\d+)?조|별표|별지|부칙")


class DataError(ValueError):
    """라벨이 운영 입력·Agent 규칙과 맞지 않는다."""


def read_jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8-sig").splitlines() if line.strip()]


def load_chunks(path: Path, chunk_ids: set[str]) -> dict[str, dict]:
    found = {}
    with path.open(encoding="utf-8") as fh:
        for line in fh:
            record = json.loads(line)
            if record["chunk_id"] in chunk_ids:
                found[record["chunk_id"]] = record
    return found


def load_registry(path: Path) -> dict[str, dict]:
    with path.open(encoding="utf-8-sig", newline="") as fh:
        return {row["document_id"]: row for row in csv.DictReader(fh)}


def citation_of(chunk: dict) -> str | None:
    span = chunk.get("source_span") or None
    return span if span and CITATION.search(span) else None


def gold_evidence_ids(row: dict) -> list[str]:
    """라벨러가 고른 법령·사례 근거 ID. fact:는 모델이 인용하지 않는 상품 사실이라 뺀다 (gold_fact_ids)."""
    return [value for value in row.get("evidenceIds") or [] if value.split(":", 1)[0] in ID_TYPES]


def gold_fact_ids(row: dict) -> list[str]:
    """라벨이 근거로 든 상품 사실 ID. 모델 입력이 아니라 실제 조회 결과와 비교하는 용도다."""
    return [value for value in row.get("evidenceIds") or [] if value.startswith("fact:")]


def evidence_from_chunk(result_id: str, chunk: dict, registry: dict[str, dict],
                        annex1: dict[str, list[str]]) -> FixedEvidence:
    kind = ID_TYPES[result_id.split(":", 1)[0]]
    title = registry.get(chunk["document_id"], {}).get("title") or chunk["document_id"]
    citation = citation_of(chunk) if kind == "LEGAL_PROVISION" else None
    codes = allowed_codes(title, citation, chunk["chunk_id"], annex1) if kind == "LEGAL_PROVISION" else []
    return FixedEvidence.model_validate({
        "resultId": result_id, "evidenceType": kind, "documentId": chunk["document_id"], "chunkId": chunk["chunk_id"],
        "documentTitle": title, "citation": citation, "quote": chunk["text"],
        "source": {"page": chunk.get("source_page"), "span": chunk.get("source_span") or None},
        "allowedCodes": codes, "conditions": scope_conditions(chunk.get("source_path")),
    })


def make_job(row: dict):
    """운영의 ReviewJob. recognitionNo는 라벨 그대로 넘긴다 (건강기능식품이 아니면 검색 요청에 안 실린다)."""
    from src.supervisor.review_jobs import ReviewJob

    return ReviewJob.model_validate({
        "schemaVersion": "1.0", "runId": f"run_{row['id']}", "reviewId": f"revw_{row['id']}", "stage": "AI_SCREENING",
        "title": row["id"], "productCategory": row["productCategory"], "channel": "DETAIL_PAGE",
        "mainIngredients": [], "recognitionNo": row.get("recognitionNo"), "text": row["text"], "attachments": []})


def fact_gate(row: dict) -> str | None:
    """상품 사실을 운영 경로로 만들 수 있는지. 없으면 건너뛸 이유를, 스키마 위반이면 DataError를 낸다."""
    number, category, fact_ids = row.get("recognitionNo"), row["productCategory"], gold_fact_ids(row)
    if number is not None:
        if canonical_recognition_no(number) is None:
            raise DataError(f"recognitionNo {number!r}가 인정번호 형식(예: 2023-40)이 아니다")
        if category != HFF:
            raise DataError(f"{category} 표본에 recognitionNo가 있다 (건강기능식품 개별인정형만 넣고 나머지는 null)")
    if fact_ids and category != HFF:
        return f"운영에서는 {category}에 상품 사실이 제공되지 않는데 라벨이 근거 {fact_ids}를 쓴다 (라벨 재검토)"
    if fact_ids and number is None:
        return f"라벨 근거 {fact_ids}가 있는데 recognitionNo가 없어 운영 경로로 만들 수 없다"
    return None


class FactLookup:
    """운영과 같은 인정번호 조회(ProductFactIndex). 원본 레코드가 없으면 첫 실패를 기억해 같은 오류를 다시 낸다."""

    def __init__(self, source_root: Path = ROOT):
        self.source_root, self._index, self._error = source_root, None, None

    def __call__(self, recognition_no: str):
        if self._error is not None:
            raise self._error
        if self._index is None:
            try:
                self._index = ProductFactIndex(self.source_root)
            except ProductFactSourceMissing as exc:
                self._error = exc
                raise
        return self._index.lookup(recognition_no)


def oracle_facts(row: dict, lookup, annex1: dict[str, list[str]]) -> list[FixedEvidence]:
    """인정번호 조회 결과를 운영과 같은 변환(search_from_retrieval)으로 FACT 근거로 만든다."""
    from src.supervisor.retrieval_evidence import search_from_retrieval

    found = lookup(row["recognitionNo"])
    status = "FOUND" if found else "NO_MATCH"
    response = {"schemaVersion": "1.0", "status": status, "asOfDate": row["asOfDate"],
                "targetStatuses": {"PRODUCT_FACT": {"status": status, "count": len(found)}},
                "results": [item.model_dump(mode="json") for item in found]}
    return list(search_from_retrieval(response, make_job(row), annex1).results)


def fact_check(row: dict, search: FixedSearchResult) -> dict | None:
    """라벨의 fact: 근거와 모델 입력에 들어간 실제 상품 사실 근거 비교. 둘 다 없으면 None."""
    expected = set(gold_fact_ids(row))
    found = {item.result_id for item in search.results if item.evidence_type == "PRODUCT_FACT"}
    if not expected and not found:
        return None
    return {"id": row["id"], "expected": sorted(expected), "found": sorted(found), "match": expected == found}


def check_leakage(rows: list[dict]) -> None:
    """같은 groupId나 같은 광고 문구가 서로 다른 split에 있으면 멈춘다 (검증·시험 점수가 부풀려진다)."""
    problems = []
    for name, key in (("groupId", lambda row: row.get("groupId")),
                      ("광고 문구", lambda row: re.sub(r"\s+", "", row.get("text") or ""))):
        seen: dict[str, dict[str, list[str]]] = {}
        for row in rows:
            value, split = key(row), row.get("split")
            if value and split:
                seen.setdefault(value, {}).setdefault(split, []).append(row["id"])
        for value, by_split in seen.items():
            if len(by_split) > 1:
                where = ", ".join(f"{split}={ids}" for split, ids in sorted(by_split.items()))
                problems.append(f"{name} {value[:30]!r}이(가) 여러 split에 있다: {where}")
    if problems:
        raise DataError("데이터 누수: " + "; ".join(problems))


def search_result(row: dict, results: list[FixedEvidence]) -> FixedSearchResult:
    """모델 입력. productFacts는 운영(search_from_retrieval)처럼 FACT 근거에서만 만든다. 라벨의 productFacts는 쓰지 않는다."""
    return FixedSearchResult.model_validate({
        "schemaVersion": "1.0",
        "request": {"title": row["id"], "productCategory": row["productCategory"], "text": row["text"]},
        "asOfDate": row["asOfDate"],
        "productFacts": [item.fact_text or item.quote for item in results if item.evidence_type == "PRODUCT_FACT"],
        "status": "FOUND" if results else "NO_MATCH",
        "targetStatuses": {kind: "FOUND" for kind in {item.evidence_type for item in results}},
        "results": [item.model_dump(by_alias=True, mode="json") for item in results],
    })


def check_label(row: dict, search: FixedSearchResult, strict: bool = True) -> dict:
    """정답을 completion으로 만든다.

    strict(oracle): 정답 근거가 프롬프트 후보 안에 있어야 하고, 정답 코드가 그 법령의 allowedCodes에 있어야 한다
    (운영에서 Agent가 받아들이는 조건). strict가 아니면(retrieved): 정답 근거가 검색 결과에 빠진 표본도 그대로 둔다.
    """
    decision, code = row["decision"], row.get("violationCode")
    candidates = {item.result_id: item for item in search.results}
    gold_ids = gold_evidence_ids(row)
    cited = [value for value in gold_ids if value in candidates] if strict else gold_ids
    law_ids = [value for value in cited if value.startswith("law:")]
    case_ids = [value for value in cited if value.startswith("case:")]
    if not (row.get("rationale") or "").strip():
        raise DataError("rationale이 비어 있다")
    if decision == "SUITABLE":
        if code is not None:
            raise DataError("적합인데 violationCode가 있다")
    elif decision == "UNSUITABLE":
        if code not in VIOLATION_CODES:
            raise DataError(f"위반 코드 {code!r}가 코드 목록에 없다")
        if strict and not any(code in candidates[value].allowed_codes for value in law_ids):
            raise DataError(f"정답 코드 {code}가 인용한 법령 근거의 allowedCodes에 없다 (근거 후보 {sorted(candidates)})")
    else:
        raise DataError(f"decision {decision!r}은 학습·평가 정답이 아니다")
    return {"sentenceId": "s1", "decision": decision, "violationCode": code, "rationale": row["rationale"],
            "evidenceIds": law_ids, "caseIds": case_ids}


def build_example(row: dict, search: FixedSearchResult, strict: bool = True) -> dict:
    label = check_label(row, search, strict)
    return {"prompt": model_messages(row["text"], row["productCategory"], search),
            "completion": [{"role": "assistant", "content": json.dumps(label, ensure_ascii=False)}]}


class _ModelCalled(Exception):
    """운영 판정 단계까지 왔다는 표시. 실제 모델은 부르지 않는다."""


def production_skip_reason(row: dict, search: FixedSearchResult) -> str | None:
    """운영(evaluate_search)이 이 검색 결과로 판정 모델을 부르는지 본다. 부르지 않으면 그 실패 코드(NO_EVIDENCE 등).

    조건을 옮겨 적지 않고 운영 함수를 그대로 호출해, 운영 규칙이 바뀌면 변환도 같이 따라가게 한다.
    """
    def probe(job, search):
        raise _ModelCalled

    disabled, fixed_review.logger.disabled = fixed_review.logger.disabled, True  # 건너뛸 표본마다 운영 실패 로그가 찍히지 않게
    try:
        result = evaluate_search(make_job(row), search, probe)
    except _ModelCalled:
        return None
    finally:
        fixed_review.logger.disabled = disabled
    return result["error"]["code"]


def retrieved_search(row: dict, search_fn, annex1: dict[str, list[str]]) -> FixedSearchResult:
    """운영과 같은 경로: 검색 요청(recognitionNo 포함) → 응답 변환. 상품 사실도 검색 결과에서만 온다."""
    from src.supervisor.retrieval_evidence import retrieval_request, search_from_retrieval

    job = make_job(row)
    response = search_fn(retrieval_request(job, date.fromisoformat(row["asOfDate"])))
    payload = response.model_dump(mode="json") if hasattr(response, "model_dump") else response
    if payload["status"] == "FAILED":
        raise DataError(f"검색 실패: {payload.get('failure')}")
    return search_from_retrieval(payload, job, annex1)


class GraphRecorder:
    """검색기의 그래프 확장기를 감싸 변환에 실제로 쓴 짝 조항을 모으고, 그래프 조회 실패 경고를 센다.

    검색기는 그래프 조회가 실패하면 확장만 생략하고 잠시 조회를 쉰다. 그동안의 표본은 운영 입력과 다르므로
    실패가 하나라도 있으면 변환을 멈춘다. 검색기 준비(연결 예열) 전에 만들어 예열 실패도 센다."""

    def __init__(self):
        self.graph, self.links, self.failures = None, set(), []
        self._handler = logging.Handler(logging.WARNING)
        self._handler.emit = lambda record: self.failures.append(
            f"{record.getMessage()}: {getattr(record, 'error', '')}")
        graph_expansion.logger.addHandler(self._handler)

    def wrap(self, graph):
        self.graph, self.name = graph, graph.name
        return self

    def paired_provisions(self, chunk_ids):
        links = self.graph.paired_provisions(chunk_ids)
        self.links.update(links)
        return links

    def summary(self) -> dict:
        pairs = sorted([link.origin_chunk_id, link.chunk_id, link.code] for link in self.links)
        return {"name": self.name, "database": getattr(self.graph, "database", None), "pairsUsed": len(pairs),
                "pairsSha256": hashlib.sha256(json.dumps(pairs, ensure_ascii=False).encode()).hexdigest()}

    def close(self) -> None:
        graph_expansion.logger.removeHandler(self._handler)


def start_search(index_version: str, chunk_path: Path, graph: bool = True) -> GraphRecorder | None:
    """retrieved 검색기를 운영 워커와 같은 설정으로 준비한다. graph면 .env의 접속 정보로 그래프 확장을 켜고 기록기를 돌려준다."""
    from src.retrieval.search_evidence import initialize_search

    recorder = None
    if graph:
        load_dotenv(ROOT / ".env")  # 운영 워커와 같은 설정 파일
        recorder = GraphRecorder()
    service = initialize_search(index_version, chunk_path=chunk_path, **{**SEARCH_SETTINGS, "graph_expansion": graph})
    if recorder is None:
        return None
    if service.graph is None or recorder.failures:
        recorder.close()
        raise DataError("그래프 확장 접속 정보(.env의 SEARCH_GRAPH_NEO4J_URI·_USER·_PASSWORD·_DATABASE)가 없다" if service.graph is None
                        else f"그래프에 연결하지 못했다 ({recorder.failures[0]})")
    service.graph = recorder.wrap(service.graph)
    return recorder


def build(gold_path: Path, chunk_path: Path, registry_path: Path, mode: str, allow_draft: bool,
          search_fn=None, split: str | None = None, counter=None, max_tokens: int = 4096,
          fact_lookup=None, provenance: dict | None = None) -> tuple[list[dict], dict]:
    """counter(example) → 프롬프트+정답 토큰 수. 주면 max_tokens를 넘는 표본은 빼고 skipped·tokenOverflow에 남긴다.

    fact_lookup(recognition_no) → 인정번호 조회 결과(oracle에서 상품 사실 근거를 만든다). 없으면 운영과 같은 FactLookup.
    provenance → 매니페스트에 그대로 남길 생성 조건(커밋, 색인·검색 설정, 원본 레코드 해시 등)."""
    rows = read_jsonl(gold_path)
    check_leakage(rows)
    if split:
        rows = [row for row in rows if row.get("split") == split]
    annex1 = load_annex1_codes()
    registry = load_registry(registry_path)
    fact_lookup = fact_lookup or FactLookup()
    chunks = load_chunks(chunk_path, {value.split(":", 1)[1] for row in rows for value in gold_evidence_ids(row)})
    examples, ids, skipped, misses, tokens, fact_checks, ignored_label_facts, overflow, no_call = [], [], [], [], [], [], [], [], []
    for row in rows:
        if row.get("decision") not in ("SUITABLE", "UNSUITABLE"):
            skipped.append({"id": row["id"], "reason": f"판정 없음 ({row.get('reviewStatus')}: {row.get('holdReason')})"})
            continue
        if row.get("reviewStatus") != "APPROVED" and not allow_draft:
            skipped.append({"id": row["id"], "reason": f"승인 전 ({row.get('reviewStatus')}). 파일럿이면 --allow-draft"})
            continue
        try:
            reason = fact_gate(row)
        except DataError as exc:
            raise DataError(f"{row['id']}: {exc}") from exc
        if reason:
            skipped.append({"id": row["id"], "reason": reason})
            continue
        if mode == "oracle":
            missing = [value for value in gold_evidence_ids(row) if value.split(":", 1)[1] not in chunks]
            if missing:
                raise DataError(f"{row['id']}: 청크 파일에 없는 근거 {missing}")
            evidence = [evidence_from_chunk(value, chunks[value.split(":", 1)[1]], registry, annex1)
                        for value in gold_evidence_ids(row)]
            if row.get("recognitionNo") is not None:
                try:
                    facts = oracle_facts(row, fact_lookup, annex1)
                except ProductFactSourceMissing as exc:
                    skipped.append({"id": row["id"], "reason": f"원본 레코드가 없어 인정번호를 조회할 수 없다: {exc}"})
                    continue
                lost = sorted(set(gold_fact_ids(row)) - {item.result_id for item in facts})
                if lost:
                    raise DataError(f"{row['id']}: 라벨 상품 사실 {lost}이 인정번호 {row['recognitionNo']} 조회 결과에 없다")
                evidence += facts
            search = search_result(row, evidence)
        else:
            search = retrieved_search(row, search_fn, annex1)
            if row.get("recognitionNo") is not None and search.target_statuses.get("PRODUCT_FACT") == "FAILED":
                skipped.append({"id": row["id"], "reason": "상품 사실(PRODUCT_FACT) 검색이 실패했다 (원본 레코드 없음 등)"})
                continue
        failure = production_skip_reason(row, search)
        if failure:
            skipped.append({"id": row["id"], "reason": f"운영에서는 판정 모델을 부르지 않는 입력이다 ({failure}: 조문 위치가 있는 법령 근거 없음 등)"})
            no_call.append(row["id"])
            continue
        in_prompt = {item.result_id for item in search.results}
        absent = [value for value in gold_evidence_ids(row) if value not in in_prompt]
        if absent and split == "train":
            skipped.append({"id": row["id"], "reason": f"정답 근거가 검색 결과에 없음 {absent} (학습에는 쓰지 않는다)"})
            continue
        check = fact_check(row, search)
        if check and not check["match"] and split == "train":
            skipped.append({"id": row["id"], "reason": f"상품 사실이 라벨과 다르다 (라벨 {check['expected']}, 입력 {check['found']})"})
            continue
        try:
            example = build_example(row, search, strict=mode == "oracle")
        except DataError as exc:
            raise DataError(f"{row['id']}: {exc}") from exc
        if counter:
            size = counter(example)
            if size > max_tokens:  # 학습·평가 스크립트가 받지 못하는 길이라 빼고 기록한다
                skipped.append({"id": row["id"], "reason": f"프롬프트+정답 {size}토큰이 한도 {max_tokens}를 넘는다"})
                overflow.append(row["id"])
                continue
            tokens.append(size)
        examples.append(example)
        ids.append(row["id"])
        if absent:
            misses.append(row["id"])
        if check:
            fact_checks.append(check)
        if row.get("productFacts"):
            ignored_label_facts.append(row["id"])
    sizes = [len(json.dumps(example["prompt"], ensure_ascii=False)) for example in examples]
    manifest = {
        "mode": mode, "gold": str(gold_path.relative_to(ROOT)) if gold_path.is_relative_to(ROOT) else str(gold_path),
        "goldSha256": hashlib.sha256(gold_path.read_bytes()).hexdigest(),
        "chunkSha256": hashlib.sha256(chunk_path.read_bytes()).hexdigest(),
        "reviewStatuses": dict(Counter(row.get("reviewStatus") for row in rows)),
        "decisions": dict(Counter(json.loads(e["completion"][0]["content"])["decision"] for e in examples)),
        "ids": ids, "skipped": skipped, "goldEvidenceMissingFromPrompt": misses,
        "factChecks": fact_checks, "factMismatch": [item["id"] for item in fact_checks if not item["match"]],
        "labelProductFactsIgnored": ignored_label_facts,
        "promptChars": {"max": max(sizes, default=0), "total": sum(sizes)},
        "split": split, "tokens": {"max": max(tokens, default=0), "limit": max_tokens} if counter else None,
        "tokenOverflow": overflow, "noModelCall": no_call, "provenance": provenance,
    }
    return examples, manifest


def default_outputs(split: str | None, mode: str) -> list[str]:
    if split == "train":
        return ["train.jsonl"]
    if split == "validation":
        return ["validation.jsonl", "eval-retrieved.jsonl"] if mode == "retrieved" else ["eval-oracle.jsonl"]
    if split == "test":
        return [f"test-{mode}.jsonl"]
    return [f"eval-{mode}.jsonl"]


def token_counter(name: str):
    from transformers import AutoTokenizer

    tokenizer = AutoTokenizer.from_pretrained(name)
    return lambda example: len(tokenizer.apply_chat_template(
        example["prompt"] + example["completion"], tokenize=True, return_dict=True)["input_ids"])


def source_commit() -> str | None:
    """변환에 쓴 저장소 커밋. 커밋 안 된 변경이 있으면 표시한다. git이 없으면 None."""
    options = {"cwd": ROOT, "capture_output": True, "text": True, "encoding": "utf-8", "errors": "replace"}
    try:
        head = subprocess.run(["git", "rev-parse", "HEAD"], check=True, **options).stdout.strip()
        dirty = subprocess.run(["git", "status", "--porcelain", "--untracked-files=no"], check=True, **options).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return None
    return head + (" (커밋 안 된 변경 있음)" if dirty else "")


def record_hashes(root: Path = ROOT) -> dict[str, str]:
    """인정번호 조회에 쓰는 원본 레코드 파일의 sha256 (data/data_chunking/records)."""
    folder = root / "data" / "data_chunking" / "records"
    return {path.name: hashlib.sha256(path.read_bytes()).hexdigest() for path in sorted(folder.glob("*.jsonl"))}


def write(examples: list[dict], manifest: dict, out: Path) -> None:
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("".join(json.dumps(example, ensure_ascii=False) + "\n" for example in examples), encoding="utf-8")
    manifest = {**manifest, "outputSha256": hashlib.sha256(out.read_bytes()).hexdigest(), "examples": len(examples)}
    out.with_suffix(".manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--gold", type=Path, default=DEFAULT_GOLD)
    parser.add_argument("--mode", choices=("oracle", "retrieved"), required=True)
    parser.add_argument("--split", choices=("train", "validation", "test"), help="골든셋의 split 값. 없으면 전부")
    parser.add_argument("--out", type=Path, help="출력 파일. 없으면 tmp/finetune/ 아래 가이드 이름(10.1절)으로 쓴다")
    parser.add_argument("--tokenizer", help="길이를 검사할 토크나이저 이름 (예: Qwen/Qwen2.5-7B-Instruct)")
    parser.add_argument("--max-tokens", type=int, default=4096, help="프롬프트+정답 토큰 한도 (기본 4096)")
    parser.add_argument("--chunks", type=Path, default=DEFAULT_CHUNKS)
    parser.add_argument("--registry", type=Path, default=DEFAULT_REGISTRY)
    parser.add_argument("--index-version", help="retrieved에서 쓸 색인 버전")
    parser.add_argument("--allow-draft", action="store_true", help="승인 전(DRAFT) 표본도 파일럿 점검용으로 변환한다")
    parser.add_argument("--no-graph", action="store_true",
                        help="retrieved에서 그래프 짝 조항 확장을 끈다. 운영 워커는 켜므로 이전 데이터와 비교할 때만 쓴다")
    args = parser.parse_args(argv)
    if args.mode == "retrieved" and not args.index_version:
        parser.error("retrieved에는 --index-version이 필요하다")
    search_fn, search_config, recorder = None, None, None
    try:
        if args.mode == "retrieved":
            from src.retrieval.legal_recall_v8 import STRATEGY_VERSION
            from src.retrieval.search_evidence import search_evidence
            recorder = start_search(args.index_version, args.chunks, graph=not args.no_graph)
            search_fn = search_evidence
            search_config = {"indexVersion": args.index_version, "retriever": SEARCH_SETTINGS["retriever"],
                             "graphExpansion": not args.no_graph, "queryExpansion": STRATEGY_VERSION}
        provenance = {"sourceCommit": source_commit(), "search": search_config, "tokenizer": args.tokenizer,
                      "productFactRecords": record_hashes()}
        counter = token_counter(args.tokenizer) if args.tokenizer else None
        examples, manifest = build(args.gold, args.chunks, args.registry, args.mode, args.allow_draft, search_fn,
                                   args.split, counter, args.max_tokens, provenance=provenance)
        if recorder:
            if recorder.failures:
                raise DataError(f"그래프 조회가 {len(recorder.failures)}번 실패해 일부 표본에서 짝 조항이 빠졌다 "
                                f"({recorder.failures[0]}). 연결을 확인하고 다시 변환한다")
            search_config["graph"] = recorder.summary()
    except DataError as exc:
        print(f"변환 실패: {exc}", file=sys.stderr)
        return 1
    finally:
        if recorder:
            recorder.close()
    outputs = [args.out] if args.out else [DEFAULT_OUT / name for name in default_outputs(args.split, args.mode)]
    for out in outputs:
        write(examples, manifest, out)
    tokens = manifest["tokens"]
    size = f"토큰 최대 {tokens['max']}/{tokens['limit']}" if tokens else f"프롬프트 최대 {manifest['promptChars']['max']}자 (토큰 검사는 --tokenizer)"
    print(f"{len(examples)}건 → {', '.join(str(o) for o in outputs)}  (건너뜀 {len(manifest['skipped'])}건, {size})")
    for item in manifest["skipped"]:
        print(f"  건너뜀 {item['id']}: {item['reason']}")
    if manifest["factMismatch"]:
        print(f"  상품 사실이 라벨과 다른 표본(입력에는 실제 조회 결과를 넣었다): {', '.join(manifest['factMismatch'])}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
