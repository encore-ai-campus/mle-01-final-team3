"""골든셋(model_candidates) → 판정 모델 학습·평가 JSONL (한 줄 = {"prompt": [...], "completion": [...]}).

prompt는 Agent가 운영에서 모델에 보내는 supervisor.fixed_review.model_messages()로 만든다.
학습·평가와 운영의 입력이 같아지고, 파인튜닝 가이드 10.4의 eval_judge.py가 그대로 읽는다.

근거(evidence)를 채우는 방법
- oracle: 라벨러가 확정한 근거(evidenceSnapshot)의 청크를 원문 그대로 넣는다. 모델 자체의 판정 오류를 본다.
- retrieved: 실제 검색기(search_evidence)로 찾은 근거를 넣는다. 운영과 같은 경로다 (--index-version 필요).
두 방식 모두 quote는 청크 전문, citation·allowedCodes·conditions는 Agent가 운영에서 계산하는 값과 같은 규칙이다.

--split으로 골든셋의 split(train/validation/test) 표본만 변환한다. 출력 파일 이름은 파인튜닝 가이드 10.1절과 같다:
train → train.jsonl, validation+retrieved → validation.jsonl·eval-retrieved.jsonl, validation+oracle → eval-oracle.jsonl,
test+retrieved → test-retrieved.jsonl, split을 주지 않으면 eval-<mode>.jsonl.
학습(train)에는 정답 근거가 검색 결과에 없는 표본을 쓰지 않는다(없는 ID를 인용하도록 배우게 된다). 건너뛰고 매니페스트에 남긴다.
--tokenizer를 주면 프롬프트+정답이 --max-tokens(기본 4096)를 넘는 표본에서 멈춘다.

판정이 없는 표본(HOLD 등)과 승인 전(DRAFT) 표본은 기본으로 거절한다. 파일럿 점검에만 --allow-draft를 쓴다.
JSONL에는 모델 입력과 정답만 넣고, 표본 id·근거·건너뛴 표본은 같은 이름의 .manifest.json에 남긴다.
"""

import argparse
import csv
import hashlib
import json
import re
import sys
from collections import Counter
from datetime import date
from pathlib import Path

from src.retrieval.product_applicability import scope_conditions
from src.supervisor.fixed_review import FixedEvidence, FixedSearchResult, model_messages
from src.supervisor.violation_codes import VIOLATION_CODES, allowed_codes, load_annex1_codes

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_GOLD = ROOT / "data" / "data_evaluation" / "model_candidates_v1.jsonl"
DEFAULT_CHUNKS = ROOT / "data" / "data_chunking" / "text_chunks.jsonl"
DEFAULT_REGISTRY = ROOT / "data" / "document_registry.csv"
DEFAULT_OUT = ROOT / "tmp" / "finetune"
ID_TYPES = {"law": "LEGAL_PROVISION", "case": "REFERENCE_CASE"}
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
    """라벨러가 고른 법령·사례 근거 ID. fact:는 제품 사실이라 productFacts로 들어간다."""
    return [value for value in row.get("evidenceIds") or [] if value.split(":", 1)[0] in ID_TYPES]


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


def search_result(row: dict, results: list[FixedEvidence]) -> FixedSearchResult:
    return FixedSearchResult.model_validate({
        "schemaVersion": "1.0",
        "request": {"title": row["id"], "productCategory": row["productCategory"], "text": row["text"]},
        "asOfDate": row["asOfDate"],
        "productFacts": [fact["fact"] for fact in row.get("productFacts") or []],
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


def retrieved_search(row: dict, search_fn, annex1: dict[str, list[str]]) -> FixedSearchResult:
    """운영과 같은 검색 경로를 사용한다.

    productFacts는 라벨에서 주입하지 않는다. 라벨의 productFacts는
    검색 결과와 비교·검증할 참조 정보이고, 모델 입력에는 실제 검색 결과만
    들어가야 운영 환경과 학습·평가 환경이 일치한다.
    """
    from src.supervisor.retrieval_evidence import retrieval_request, search_from_retrieval
    from src.supervisor.review_jobs import ReviewJob

    job = ReviewJob.model_validate({
        "schemaVersion": "1.0", "runId": f"run_{row['id']}", "reviewId": f"revw_{row['id']}", "stage": "AI_SCREENING",
        "title": row["id"], "productCategory": row["productCategory"],
        "recognitionNo": row.get("recognitionNo"), "channel": "DETAIL_PAGE",
        "mainIngredients": [], "text": row["text"], "attachments": []})
    response = search_fn(retrieval_request(job, date.fromisoformat(row["asOfDate"])))
    payload = response.model_dump(mode="json") if hasattr(response, "model_dump") else response
    if payload["status"] == "FAILED":
        raise DataError(f"검색 실패: {payload.get('failure')}")
    found = search_from_retrieval(payload, job, annex1)
    return found


def build(gold_path: Path, chunk_path: Path, registry_path: Path, mode: str, allow_draft: bool,
          search_fn=None, split: str | None = None, counter=None, max_tokens: int = 4096) -> tuple[list[dict], dict]:
    """counter(example) → 프롬프트+정답 토큰 수. 주면 max_tokens를 넘는 표본에서 DataError."""
    rows = read_jsonl(gold_path)
    if split:
        rows = [row for row in rows if row.get("split") == split]
    annex1 = load_annex1_codes()
    registry = load_registry(registry_path)
    chunks = load_chunks(chunk_path, {value.split(":", 1)[1] for row in rows for value in gold_evidence_ids(row)})
    examples, ids, skipped, misses, tokens = [], [], [], [], []
    for row in rows:
        if row.get("decision") not in ("SUITABLE", "UNSUITABLE"):
            skipped.append({"id": row["id"], "reason": f"판정 없음 ({row.get('reviewStatus')}: {row.get('holdReason')})"})
            continue
        if row.get("reviewStatus") != "APPROVED" and not allow_draft:
            skipped.append({"id": row["id"], "reason": f"승인 전 ({row.get('reviewStatus')}). 파일럿이면 --allow-draft"})
            continue
        if mode == "oracle":
            missing = [value for value in gold_evidence_ids(row) if value.split(":", 1)[1] not in chunks]
            if missing:
                raise DataError(f"{row['id']}: 청크 파일에 없는 근거 {missing}")
            evidence = [evidence_from_chunk(value, chunks[value.split(":", 1)[1]], registry, annex1)
                        for value in gold_evidence_ids(row)]
            search = search_result(row, evidence)
        else:
            search = retrieved_search(row, search_fn, annex1)
        in_prompt = {item.result_id for item in search.results}
        absent = [value for value in gold_evidence_ids(row) if value not in in_prompt]
        if absent and split == "train":
            skipped.append({"id": row["id"], "reason": f"정답 근거가 검색 결과에 없음 {absent} (학습에는 쓰지 않는다)"})
            continue
        try:
            example = build_example(row, search, strict=mode == "oracle")
            if counter:
                size = counter(example)
                if size > max_tokens:
                    raise DataError(f"프롬프트+정답 {size}토큰이 한도 {max_tokens}를 넘는다")
                tokens.append(size)
        except DataError as exc:
            raise DataError(f"{row['id']}: {exc}") from exc
        examples.append(example)
        ids.append(row["id"])
        if absent:
            misses.append(row["id"])
    sizes = [len(json.dumps(example["prompt"], ensure_ascii=False)) for example in examples]
    manifest = {
        "mode": mode, "gold": str(gold_path.relative_to(ROOT)) if gold_path.is_relative_to(ROOT) else str(gold_path),
        "goldSha256": hashlib.sha256(gold_path.read_bytes()).hexdigest(),
        "chunkSha256": hashlib.sha256(chunk_path.read_bytes()).hexdigest(),
        "reviewStatuses": dict(Counter(row.get("reviewStatus") for row in rows)),
        "decisions": dict(Counter(json.loads(e["completion"][0]["content"])["decision"] for e in examples)),
        "ids": ids, "skipped": skipped, "goldEvidenceMissingFromPrompt": misses, "promptChars": {"max": max(sizes, default=0), "total": sum(sizes)},
        "split": split, "tokens": {"max": max(tokens, default=0), "limit": max_tokens} if counter else None,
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
    args = parser.parse_args(argv)
    search_fn = None
    if args.mode == "retrieved":
        if not args.index_version:
            parser.error("retrieved에는 --index-version이 필요하다")
        from src.retrieval.search_evidence import initialize_search, search_evidence
        initialize_search(args.index_version, chunk_path=args.chunks)
        search_fn = search_evidence
    try:
        counter = token_counter(args.tokenizer) if args.tokenizer else None
        examples, manifest = build(args.gold, args.chunks, args.registry, args.mode, args.allow_draft, search_fn,
                                   args.split, counter, args.max_tokens)
    except DataError as exc:
        print(f"변환 실패: {exc}", file=sys.stderr)
        return 1
    outputs = [args.out] if args.out else [DEFAULT_OUT / name for name in default_outputs(args.split, args.mode)]
    for out in outputs:
        write(examples, manifest, out)
    tokens = manifest["tokens"]
    size = f"토큰 최대 {tokens['max']}/{tokens['limit']}" if tokens else f"프롬프트 최대 {manifest['promptChars']['max']}자 (토큰 검사는 --tokenizer)"
    print(f"{len(examples)}건 → {', '.join(str(o) for o in outputs)}  (건너뜀 {len(manifest['skipped'])}건, {size})")
    for item in manifest["skipped"]:
        print(f"  건너뜀 {item['id']}: {item['reason']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
