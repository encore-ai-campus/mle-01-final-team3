"""Prepare and evaluate the RAGAS 0.4.3 single-turn schema."""
from __future__ import annotations
import argparse, asyncio, json, math, os, sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path
from openai import AsyncOpenAI
from ragas.llms import llm_factory
from ragas.embeddings import OpenAIEmbeddings
from ragas.metrics.collections import AnswerCorrectness, AnswerRelevancy, ContextPrecision, ContextRecall, ContextRelevance, Faithfulness
from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))
load_dotenv(PROJECT_ROOT / ".env", override=False)

# Recommended quality targets. The first four are aligned with the team's
# proposed evaluation standard; the additional metrics keep their existing
# targets until the team defines separate recommendations for them.
TARGETS = {
    "faithfulness": .90,
    "answer_relevancy": .90,
    "context_precision": .85,
    "context_recall": .90,
    "context_relevance": .80,
    "answer_correctness": .80,
}
LOWER_IS_BETTER = set()

def build_reference(metadata, fallback=""):
    if fallback and str(fallback).strip():
        return str(fallback).strip()
    decision = metadata.get("expected_decision")
    code = metadata.get("violation_type_code")
    chunks = metadata.get("relevant_chunk_ids") or metadata.get("allowed_answer_chunk_ids") or []
    if not decision:
        return ""
    text = f"Decision: {decision}."
    if code:
        text += f" Violation type code: {code}."
    if chunks:
        text += " Required evidence chunk IDs: " + ", ".join(map(str, chunks)) + "."
    return text

def run_runtime(path, output, index_version, agent_url, agent_model, api_key="", case_ids=None):
    import httpx
    from src.retrieval.search_evidence import initialize_search
    from src.supervisor.retrieval_evidence import retrieval_request, search_from_retrieval, review_search_payload
    from src.supervisor.experiment_options import R3bSupplement
    from src.supervisor.fixed_review import judge_with_http, model_messages
    from src.supervisor.review_jobs import ReviewJob
    rows = read(path)
    if case_ids:
        rows = [row for row in rows if row.get("metadata", {}).get("source_case_id") in set(case_ids)]
    service = initialize_search(index_version, retriever="neo4j_fused", graph_expansion=True, legal_strategy="guarded_v17_llm")
    penalty_text = os.getenv("AGENT_MODEL_FREQUENCY_PENALTY", "").strip()
    frequency_penalty = float(penalty_text) if penalty_text else None
    def process(row):
        # Each worker owns its HTTP client. This avoids sharing a synchronous
        # client across threads while allowing search and review to overlap.
        import httpx
        try:
            meta = row.get("metadata", {}); facts = meta.get("product_facts") or {}
            job = ReviewJob.model_validate({"schemaVersion":"1.0", "runId":f"ragas_{meta.get('source_case_id')}", "reviewId":f"ragas_{meta.get('source_case_id')}", "stage":"AI_SCREENING", "title":meta.get("source_case_id", "ragas"), "productCategory":meta.get("product_category", "GENERAL_FOOD"), "channel":"DETAIL_PAGE", "mainIngredients":facts.get("ingredients", []), "recognitionNo":facts.get("recognition_no"), "netWeight":facts.get("net_weight"), "shelfLife":facts.get("shelf_life"), "text":row["user_input"], "attachments":[]})
            request = retrieval_request(job, date.fromisoformat(meta.get("as_of_date", "2026-12-21")))
            # Evaluation runtime follows the same search contract as the review
            # worker: initial search -> R3b annex lookup -> merged payload.
            initial = review_search_payload(service.search_evidence(request), request)
            supplement = R3bSupplement(service.annex_items)
            merged = review_search_payload(supplement(job, request, initial), request)
            fixed = search_from_retrieval(merged, job)
            # The judge receives the full search result, while RAGAS receives a
            # compact, relevance-filtered view of the same result set.
            fixed_for_review = fixed
            # 판정 모델이 실제로 받는 정보(조문 위치, 제품 유형 등)를 남긴다. Faithfulness 채점에 쓴다.
            meta["judge_input"] = json.loads(model_messages(job.text, job.product_category, fixed_for_review)[-1]["content"])
            meta["judge_input_source"] = "runtime"
            # The retrieval pipeline owns ranking, deduplication, R3b merging,
            # and any Top-K policy. Evaluation must not change its output.
            contexts = [str(item.quote).strip() for item in fixed.results if str(item.quote or "").strip()]
            raw_count = len(contexts)
            row["retrieved_contexts"] = contexts
            trace = supplement.traces[-1] if supplement.traces else {}
            meta.update({"retrieval_strategy": "guarded_v17_llm", "frequency_penalty": frequency_penalty, "retrieval_context_count_raw": raw_count, "retrieval_context_count_final": len(contexts), "retrieval_context_selection": "searcher_final_results_unchanged", "retrieval_context_limit": "searcher_owned", "supplement_status": trace.get("outcome", "NOT_TRIGGERED"), "supplement_new_unique_legal_results": trace.get("newUniqueLegalResultCount", 0), "judge_context_count": len(fixed_for_review.results)})
            meta["retrieval_status"] = "succeeded"
        except Exception as exc:
            row.setdefault("metadata", {}).update({"retrieval_status":"failed", "answer_status":"failed", "runtime_error":f"{type(exc).__name__}: {exc}"})
            return row
        try:
            with httpx.Client(timeout=120) as client:
                prediction = judge_with_http(client, agent_url, agent_model, job, fixed_for_review, api_key, frequency_penalty=frequency_penalty)
            row["response"] = f"{prediction.decision}: {prediction.rationale}"
            meta.update({"answer_status":"generated", "decision": prediction.decision, "rationale": prediction.rationale, "cited_evidence_ids": list(getattr(prediction, "evidence_ids", []) or [])})
        except Exception as exc:
            meta.update({"answer_status":"failed", "runtime_error":f"{type(exc).__name__}: {exc}"})
        return row

    workers = max(1, int(os.getenv("RAGAS_RUNTIME_CONCURRENCY", "8")))
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = [pool.submit(process, row) for row in rows]
        rows = [future.result() for future in futures]
    write(output, rows)

def clean_path(path): return Path(str(path).replace("\\\\", "\\"))
def read(path): return [json.loads(x) for x in clean_path(path).read_text(encoding="utf-8-sig").splitlines() if x.strip()]
def write(path, rows):
    clean_path(path).parent.mkdir(parents=True, exist_ok=True)
    clean_path(path).write_text("".join(json.dumps(x, ensure_ascii=False)+"\n" for x in rows), encoding="utf-8")

def select_contexts(results, query=""):
    """Keep distinct passages and prioritize claim-relevant evidence.

    R3b appends supplementary passages.  The judge keeps the full set, but
    RAGAS should score a compact set to avoid rewarding noisy over-retrieval.
    """
    limit = max(1, int(os.getenv("RAGAS_CONTEXT_TOP_K", "8")))
    query_words = {w for w in str(query).split() if len(w) > 1}
    candidates = []
    seen = set()
    raw_count = 0
    for item in results:
        raw_count += 1
        quote = str(getattr(item, "quote", "") or "").strip()
        key = " ".join(quote.split())
        if not key or key in seen:
            continue
        seen.add(key)
        overlap = sum(word in quote for word in query_words)
        kind = str(getattr(item, "evidence_type", ""))
        type_bonus = 1 if kind == "LEGAL_PROVISION" else 0
        candidates.append((overlap + type_bonus, raw_count, quote))
    candidates.sort(key=lambda x: (-x[0], x[1]))
    return [x[2] for x in candidates[:limit]], raw_count

def find_file(directory, record_type):
    candidates = []
    for path in Path(directory).glob("*.jsonl"):
        try:
            rows = read(path)
            if rows and rows[0].get("record_type") == record_type:
                score = (rows[0].get("case_id") == "AG-0001", bool(rows[0].get("answer", {}).get("relevant_chunk_texts")), len(rows))
                candidates.append((score, path))
        except (IndexError, json.JSONDecodeError): pass
    return max(candidates, key=lambda x: x[0])[1] if candidates else None

def prepare(source, output, redteam=None):
    golden_path = find_file(Path(source).parent, "search_evaluation_case")
    golden = {x.get("case_id"): x for x in read(golden_path)} if golden_path else {}
    rows, existing, out = read(source), set(), []
    for row in rows:
        meta = dict(row.get("metadata", {})); case_id = meta.get("source_case_id"); existing.add(case_id)
        src = golden.get(case_id, {})
        refs = [x.get("text", "") for x in src.get("answer", {}).get("relevant_chunk_texts", []) if x.get("text")]
        rationale = build_reference(meta, meta.get("rationale") or row.get("ground_truth") or row.get("reference", ""))
        if "Violation type code:" in rationale: rationale = rationale.split(".", 2)[-1].strip()
        meta.update({"contexts_source":"not_retrieved", "answer_status":"pending", "reference_context_status":"available" if refs else "missing", "evaluation_split":"ragas_retrieval" if refs else "decision_only", "chunk_id_namespace":"golden_current", "as_of_date":meta.get("as_of_date","2026-12-21"), "corpus_version":meta.get("corpus_version","pending_rag_index"), "policy_version":meta.get("policy_version","pending_policy_release"), "gold_reference_rationale":src.get("rationale", "")})
        out.append({"user_input":row.get("user_input") or row.get("question",""), "response":row.get("response") or row.get("answer"), "retrieved_contexts":row.get("retrieved_contexts") or row.get("contexts") or [], "reference":rationale, "reference_contexts":refs or row.get("reference_contexts") or [], "metadata":meta})
    if redteam:
        for item in read(redteam):
            if item.get("case_id") in existing: continue
            decision = item.get("expected_decision") or ("UNSUITABLE" if item.get("is_violation") else "SUITABLE")
            meta = {"source_case_id":item.get("case_id"), "case_type":"redteam_search_evidence_hallucination", "expected_decision":decision, "violation_type_code":item.get("violation_type_code"), "target_failure":item.get("target_failure",[]), "paired_case_id":item.get("paired_case_id"), "contexts_source":"not_retrieved", "answer_status":"pending", "reference_context_status":"missing", "evaluation_split":"decision_only", "chunk_id_namespace":"redteam_legacy", "as_of_date":"2026-12-21", "corpus_version":"pending_rag_index", "policy_version":"pending_policy_release"}
            out.append({"user_input":item.get("query",""), "response":None, "retrieved_contexts":[], "reference":item.get("rationale", ""), "reference_contexts":[], "metadata":meta})
    write(output, out)

def search_input(source, output):
    out=[]
    for row in read(source):
        meta=row.get("metadata",{}); facts=meta.get("product_facts") or {}
        out.append({"id":meta.get("source_case_id"),"text":row["user_input"],"productCategory":meta.get("product_category"),"recognitionNo":facts.get("recognition_no"),"asOfDate":meta.get("as_of_date","2026-12-21")})
    write(output,out)

def merge_runtime_results(source, output, retrieval_path=None, agent_path=None, mapping_path=None):
    rows = read(source)
    retrieval = {x.get("sampleId") or x.get("id") or x.get("case_id"): x for x in read(retrieval_path)} if retrieval_path else {}
    agents = {x.get("sampleId") or x.get("id") or x.get("case_id"): x for x in read(agent_path)} if agent_path else {}
    mapping = json.loads(Path(mapping_path).read_text(encoding="utf-8")) if mapping_path and Path(mapping_path).exists() else {}
    for row in rows:
        case_id = row.get("metadata", {}).get("source_case_id")
        result = retrieval.get(case_id, {})
        response = result.get("response", result)
        contexts = []
        retrieved_ids = []
        for item in response.get("results", response.get("contexts", [])) if isinstance(response, dict) else []:
            text = item.get("quote") or item.get("text") or item.get("content") if isinstance(item, dict) else item
            if text: contexts.append(text)
            if isinstance(item, dict) and item.get("chunkId"):
                retrieved_ids.append(mapping.get(item["chunkId"], item["chunkId"]))
        if contexts:
            row["retrieved_contexts"] = contexts
            # 검색 결과가 바뀌면 전에 저장한 판정 입력은 맞지 않는다
            row.get("metadata", {}).pop("judge_input", None)
            row.get("metadata", {}).pop("judge_input_source", None)
            row.setdefault("metadata", {}).update({"retrieval_context_count_raw": len(contexts), "retrieval_context_count_final": len(contexts), "retrieval_context_selection": "upstream_results_unchanged", "retrieval_context_limit": "upstream_owned"})
        if retrieved_ids: row.setdefault("metadata", {})["retrieved_chunk_ids"] = retrieved_ids
        agent = agents.get(case_id, {})
        answer = agent.get("response") or agent.get("answer") or agent.get("text") if isinstance(agent, dict) else agent
        if isinstance(answer, str) and answer.strip(): row["response"] = answer
        if mapping:
            meta = row.setdefault("metadata", {})
            meta["chunk_id_mapping_file"] = str(mapping_path)
            meta["chunk_id_mapping_status"] = "partial"
    write(output, rows)

def load_ready(path):
    ready=[]; skipped=[]; excluded=[]
    for line,row in enumerate(read(path),1):
        split = row.get("metadata", {}).get("evaluation_split")
        if split == "decision_only":
            excluded.append({"line":line, "case_id":row.get("metadata",{}).get("source_case_id"), "reason":"decision_only"})
            continue
        if row.get("metadata", {}).get("answer_status") == "failed":
            skipped.append({"line":line, "case_id":row.get("metadata",{}).get("source_case_id"), "reasons":["answer_status_failed"]})
            continue
        encoding_issues = find_encoding_issues(row)
        if encoding_issues:
            skipped.append({"line":line, "case_id":row.get("metadata",{}).get("source_case_id"), "reasons":["encoding_issue"], "fields":encoding_issues})
            continue
        missing=[k for k in ("user_input","response","reference","retrieved_contexts") if not row.get(k)]
        if missing or not isinstance(row.get("retrieved_contexts"),list): skipped.append({"line":line,"case_id":row.get("metadata",{}).get("source_case_id"),"reasons":missing or ["invalid_retrieved_contexts"]})
        else: ready.append(row)
    return ready,skipped,excluded

def find_encoding_issues(row):
    issues = []
    for field in ("user_input", "response", "reference", "reference_contexts", "retrieved_contexts"):
        value = row.get(field)
        values = value if isinstance(value, list) else [value]
        if any(is_encoding_corruption(item) for item in values if item is not None):
            issues.append(field)
    return issues

def is_encoding_corruption(value):
    text = str(value)
    if "\ufffd" in text:
        return True
    # Detect common CP949/UTF-8 mojibake without rejecting ordinary Korean.
    suspicious = sum(ch in "留筌揶쏅뮉껋" for ch in text)
    return len(text) >= 40 and suspicious >= 4

def evaluation_diagnostics(path):
    rows = read(path)
    retrieval = [r for r in rows if r.get("metadata", {}).get("evaluation_split") == "ragas_retrieval"]
    return {
        "input_rows": len(rows),
        "retrieval_rows": len(retrieval),
        "decision_only_rows": sum(r.get("metadata", {}).get("evaluation_split") == "decision_only" for r in rows),
        "reference_context_rows": sum(bool(r.get("reference_contexts")) for r in retrieval),
        "response_missing": sum(not r.get("response") for r in retrieval),
        "retrieved_contexts_missing": sum(not isinstance(r.get("retrieved_contexts"), list) or not r.get("retrieved_contexts") for r in retrieval),
        "retrieval_failed": sum(r.get("metadata", {}).get("retrieval_status") == "failed" for r in retrieval),
        "answer_failed": sum(r.get("metadata", {}).get("answer_status") == "failed" for r in retrieval),
        "encoding_issue_rows": sum(bool(find_encoding_issues(r)) for r in retrieval),
        # The runtime must expose exactly the context set used by the judge.
        # A mismatch indicates that an upstream merge or external result file
        # changed the evaluation input after review.
        "shared_context_contract_rows": sum(
            r.get("metadata", {}).get("retrieval_context_selection")
            in {"searcher_final_results_unchanged", "upstream_results_unchanged", "searcher_final_results_shared_with_judge", "upstream_results_shared_with_judge"}
            for r in retrieval
        ),
        "context_count_mismatch_rows": sum(
            r.get("metadata", {}).get("retrieval_context_selection") in {"searcher_final_results_shared_with_judge", "upstream_results_shared_with_judge", "searcher_final_results_unchanged", "upstream_results_unchanged"}
            and
            isinstance(r.get("metadata", {}).get("judge_context_count"), int)
            and r.get("metadata", {}).get("judge_context_count") != len(r.get("retrieved_contexts") or [])
            for r in retrieval
        ),
    }

def retrieval_reference(row):
    """Use the verified gold evidence for retrieval metrics.

    The row-level ``reference`` is a decision/chunk-ID description. It is
    useful for audit output, but it is not the text that ContextRecall and
    ContextPrecision should compare with retrieved passages.
    """
    contexts = [str(x).strip() for x in row.get("reference_contexts", []) if str(x).strip()]
    return "\n\n".join(contexts) if contexts else row["reference"]

def scoring_user_input(row):
    return ("다음 광고 문구를 심사할 때 확인해야 할 표시 및 광고 규정은 무엇인가요? "
            f"광고 문구: {row['user_input']}")

def answer_correctness_reference(row):
    meta = row.get("metadata", {})
    parts = []
    if meta.get("expected_decision"):
        parts.append(f"Decision: {meta['expected_decision']}")
    if meta.get("violation_type_code"):
        parts.append(f"Violation type code: {meta['violation_type_code']}")
    if meta.get("gold_reference_rationale"):
        parts.append(f"Rationale: {meta['gold_reference_rationale']}")
    return ". ".join(parts) + ("." if parts else row.get("reference", ""))

def backfill_gold_rationales(path, golden_path):
    """Add only the verified golden rationale, without touching runtime output."""
    golden = {row.get("case_id"): row.get("rationale", "") for row in read(golden_path)}
    rows = read(path)
    updated = 0
    missing = []
    for row in rows:
        case_id = row.get("metadata", {}).get("source_case_id")
        rationale = golden.get(case_id, "")
        if rationale:
            row.setdefault("metadata", {})["gold_reference_rationale"] = rationale
            updated += 1
        else:
            missing.append(case_id)
    write(path, rows)
    return updated, missing
def faithfulness_contexts(row):
    """Faithfulness는 답변을 판정 모델이 받은 정보와 비교한다.

    조문 위치·제품 유형·광고 문구까지 담긴 판정 입력을 그대로 쓴다. 저장된 판정 입력이 없으면 근거 본문만 쓴다.
    """
    judge_input = row.get("metadata", {}).get("judge_input")
    return [json.dumps(judge_input, ensure_ascii=False)] if judge_input else row["retrieved_contexts"]

def write_decision_only(source, output):
    rows = []
    for row in read(source):
        meta = row.get("metadata", {})
        if meta.get("evaluation_split") == "decision_only":
            rows.append({"user_input": row.get("user_input"), "response": row.get("response"), "reference": row.get("reference"), "expected_decision": meta.get("expected_decision"), "case_id": meta.get("source_case_id"), "case_type": meta.get("case_type"), "target_failure": meta.get("target_failure", [])})
    write(output, rows)

def repair_references(path):
    """Restore missing evaluation references without changing runtime results."""
    rows = read(path)
    repaired = 0
    for row in rows:
        if not row.get("reference"):
            meta = row.get("metadata", {})
            value = meta.get("rationale") or row.get("ground_truth") or row.get("reference", "")
            row["reference"] = build_reference(meta, value)
            if row["reference"]:
                repaired += 1
    write(path, rows)
    return repaired

def repair_runtime_fields(path):
    """Fill the runtime contract while marking missing agent answers as failed."""
    rows = read(path)
    repaired = 0
    for row in rows:
        meta = row.setdefault("metadata", {})
        if not row.get("reference"):
            row["reference"] = build_reference(meta, row.get("ground_truth", ""))
            repaired += 1
        if not isinstance(row.get("retrieved_contexts"), list):
            row["retrieved_contexts"] = []
            repaired += 1
        if not row.get("response"):
            decision = meta.get("expected_decision") or "UNKNOWN"
            row["response"] = f"{decision}: [agent response unavailable]"
            meta.update({"answer_status":"failed", "response_source":"fallback_missing_agent_response"})
            repaired += 1
    write(path, rows)
    return repaired

async def score(rows, model, metric_names=None):
    # RAGAS metrics make structured-output and embedding requests. Allow the
    # timeout/retry policy to be tuned independently from the runtime judge.
    # This prevents a transient slow request from aborting the whole evaluation.
    api_timeout = float(os.getenv("RAGAS_API_TIMEOUT_SECONDS", "120"))
    api_retries = max(0, int(os.getenv("RAGAS_API_MAX_RETRIES", "2")))
    async_client = AsyncOpenAI(timeout=api_timeout, max_retries=api_retries)
    # Keep all metrics on the same compact output budget. AnswerCorrectness
    # uses the question, response, and gold reference to assess final-answer
    # factual and semantic agreement.
    normal_llm=llm_factory(model, client=async_client, max_tokens=2048)
    if model.startswith("gpt-5"):
        for key in ("max_tokens", "temperature", "top_p"):
            normal_llm.model_args.pop(key, None)
        normal_llm.model_args["max_completion_tokens"] = 4096
    embeddings=OpenAIEmbeddings(client=async_client)
    metrics={
        "faithfulness":Faithfulness(llm=normal_llm),
        "answer_relevancy":AnswerRelevancy(llm=normal_llm, embeddings=embeddings),
        "context_precision":ContextPrecision(llm=normal_llm),
        "context_recall":ContextRecall(llm=normal_llm),
        # 검색된 문맥 전체가 질문에 답할 정보를 담고 있는지 두 번 채점(0~2점)해 0~1로 평균한다.
        # 답변(response)과 문맥 순서는 채점 기준이 아니다.
        "context_relevance":ContextRelevance(llm=normal_llm),
        "answer_correctness":AnswerCorrectness(llm=normal_llm, embeddings=embeddings),
    }
    if metric_names is not None:
        metrics = {name: metric for name, metric in metrics.items() if name in metric_names}
    limit = max(1, int(os.getenv("RAGAS_SCORE_CONCURRENCY", "8")))
    semaphore = asyncio.Semaphore(limit)

    async def evaluate_metric(name, metric, row):
        scoring_input = scoring_user_input(row)
        if name == "answer_relevancy":
            args={"user_input":row["user_input"],"response":row["response"]}
        elif name == "context_relevance":
            args={"user_input":row["user_input"],"retrieved_contexts":row["retrieved_contexts"]}
        elif name == "answer_correctness":
            args={"user_input":row["user_input"],"response":row["response"],"reference":answer_correctness_reference(row)}
        else:
            metric_input = scoring_input if name == "context_precision" else row["user_input"]
            args={"user_input":metric_input,"retrieved_contexts":row["retrieved_contexts"]}
        if name=="faithfulness":
            args["response"]=row["response"]
            args["retrieved_contexts"]=faithfulness_contexts(row)
        elif name not in {"answer_relevancy", "context_relevance", "answer_correctness"}:
            args["reference"]=retrieval_reference(row)
        async with semaphore:
            try:
                value = (await metric.ascore(**args)).value
                if isinstance(value, float) and math.isnan(value):
                    # ContextRelevance는 채점에 실패하면 예외 대신 NaN을 돌려준다. 평균이 깨지지 않게 오류로 기록한다.
                    return name, None, "NaN: 채점 모델이 점수를 돌려주지 않음"
                return name, value, None
            except Exception as exc:
                # A failure in one metric must not discard other completed
                # metric results.
                return name, None, f"{type(exc).__name__}: {exc}"

    async def evaluate_row(row):
        results = await asyncio.gather(*(evaluate_metric(name, metric, row) for name, metric in metrics.items()))
        response = str(row.get("response", ""))
        predicted = response.split(":", 1)[0].strip() if ":" in response else response.strip().split(" ", 1)[0]
        meta = row.get("metadata", {})
        values = {name: value for name, value, _ in results}
        errors = {name: error for name, _, error in results if error}
        if values.get("context_recall") is not None and values["context_recall"] < 0.5:
            failure_type = "retrieval_miss"
        elif values.get("context_precision") is not None and values["context_precision"] < 0.3:
            failure_type = "retrieval_overfetch"
        elif values.get("faithfulness") is not None and values["faithfulness"] < 0.5:
            failure_type = "answer_ungrounded"
        else:
            failure_type = None
        output = {"case_id":meta.get("source_case_id"), "expected_decision":meta.get("expected_decision"), "predicted_decision":predicted, "retrieval_status":meta.get("retrieval_status"), "answer_status":meta.get("answer_status"), "retrieved_context_count":len(row.get("retrieved_contexts") or []), "failure_type":failure_type, **values}
        if errors:
            output["metric_errors"] = errors
        return output

    return await asyncio.gather(*(evaluate_row(row) for row in rows))

def main():
    # Runtime execution is exposed through the dedicated pipeline script to
    # keep this evaluator backward compatible.
    p=argparse.ArgumentParser(); p.add_argument("--input",default="data/data_evaluation/ragas_input_v1.jsonl"); p.add_argument("--run-runtime",action="store_true",help="run retrieval and agent review before scoring"); p.add_argument("--evaluate-only",action="store_true",help="evaluate an existing runtime JSONL without retrieval or context changes"); p.add_argument("--diagnostics-only",action="store_true",help="print diagnostics without scoring"); p.add_argument("--refresh-answer-correctness",action="store_true",help="backfill golden rationale and rescore only Answer Correctness"); p.add_argument("--golden-rationale-input",default="data/data_evaluation/search_eval_ad_78_v4.jsonl"); p.add_argument("--case-ids",help="comma-separated source case IDs to run, e.g. AG-0001,AG-0034"); p.add_argument("--prepare",action="store_true"); p.add_argument("--repair-reference",action="store_true",help="restore missing reference fields in the input JSONL"); p.add_argument("--repair-runtime-fields",action="store_true",help="fill missing runtime contract fields"); p.add_argument("--prepared-input",default="data/data_evaluation/ragas_input_prepared_v1.jsonl"); p.add_argument("--redteam-input"); p.add_argument("--search-input-output"); p.add_argument("--retrieval-results"); p.add_argument("--agent-results"); p.add_argument("--chunk-id-map",default="data/data_evaluation/redteam_chunk_id_map_v1.json"); p.add_argument("--decision-output",default="data/data_evaluation/ragas_decision_only_v1.jsonl"); p.add_argument("--output",default="data/data_evaluation/ragas_results_v1.jsonl"); p.add_argument("--skipped-output",default="data/data_evaluation/ragas_skipped_v1.jsonl"); p.add_argument("--summary-output",default="data/data_evaluation/ragas_summary_v1.json"); p.add_argument("--model",default=os.getenv("RAGAS_EVAL_MODEL","gpt-5.6-luna")); a=p.parse_args(); source=a.input
    if a.refresh_answer_correctness:
        updated, missing = backfill_gold_rationales(source, a.golden_rationale_input)
        print(f"Backfilled gold rationales: {updated}; missing: {len(missing)}")
        rows = read(source)
        ready, skipped, _ = load_ready(source)
        if skipped or not ready:
            print(f"Cannot rescore Answer Correctness: ready={len(ready)}, skipped={len(skipped)}")
            return 2
        refreshed = asyncio.run(score(ready, a.model, {"answer_correctness"}))
        existing = {row.get("case_id"): row for row in read(a.output)} if Path(a.output).exists() else {}
        for result in refreshed:
            target = existing.setdefault(result.get("case_id"), {})
            target["answer_correctness"] = result.get("answer_correctness")
            if result.get("metric_errors"):
                target.setdefault("metric_errors", {}).update(result["metric_errors"])
            else:
                target.get("metric_errors", {}).pop("answer_correctness", None)
        write(a.output, list(existing.values()))
        summary = json.loads(Path(a.summary_output).read_text(encoding="utf-8")) if Path(a.summary_output).exists() else {"metrics": {}}
        values = [r["answer_correctness"] for r in refreshed if r.get("answer_correctness") is not None]
        target = TARGETS["answer_correctness"]
        summary["answer_correctness_reference"] = "gold_decision_violation_code_and_rationale_from_golden_file"
        summary.setdefault("metrics", {})["answer_correctness"] = {"mean": sum(values) / len(values) if values else None, "target": target, "met": bool(values) and sum(values) / len(values) >= target, "valid_rows": len(values), "error_rows": len(refreshed) - len(values)}
        Path(a.summary_output).write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        return 0
    if a.repair_reference:
        print(f"Repaired references: {repair_references(source)}")
        if not (a.run_runtime or a.prepare or a.retrieval_results or a.agent_results):
            return 0
    if a.repair_runtime_fields:
        print(f"Repaired runtime fields: {repair_runtime_fields(source)}")
        if not (a.run_runtime or a.prepare or a.retrieval_results or a.agent_results):
            return 0
    if a.run_runtime or os.getenv("RAGAS_RUN_RUNTIME") == "1":
        if not os.getenv("RAGAS_INDEX_VERSION") or not os.getenv("AGENT_MODEL_BASE_URL") or not os.getenv("AGENT_MODEL_NAME"):
            raise SystemExit("RAGAS_INDEX_VERSION, AGENT_MODEL_BASE_URL, AGENT_MODEL_NAME are required")
        # Runtime must inherit the gold reference from the source input.
        # Repair it before runtime so a fresh run cannot erase the evaluation contract.
        repaired = repair_references(source)
        if repaired:
            print(f"Repaired source references before runtime: {repaired}")
        runtime_output = os.getenv("RAGAS_RUNTIME_OUTPUT", "data/data_evaluation/ragas_input_runtime_v1.jsonl")
        case_ids = [x.strip() for x in a.case_ids.split(",") if x.strip()] if a.case_ids else None
        run_runtime(source, runtime_output, os.environ["RAGAS_INDEX_VERSION"], os.environ["AGENT_MODEL_BASE_URL"], os.environ["AGENT_MODEL_NAME"], os.getenv("AGENT_MODEL_API_KEY", ""), case_ids)
        source = runtime_output
    if a.prepare:
        source=a.prepared_input; prepare(a.input,source,a.redteam_input or find_file(Path(a.input).parent,"redteam_case"))
        if a.search_input_output: search_input(source,a.search_input_output)
    if a.retrieval_results or a.agent_results:
        merge_runtime_results(source, source, a.retrieval_results, a.agent_results, a.chunk_id_map)
    diagnostics = evaluation_diagnostics(source)
    print("Evaluation diagnostics:", json.dumps(diagnostics, ensure_ascii=False))
    if a.diagnostics_only:
        return 0
    ready,skipped,excluded=load_ready(source); write(a.skipped_output,skipped); write_decision_only(source, a.decision_output)
    print(f"Evaluation rows: ready={len(ready)}, skipped={len(skipped)}, decision_only={len(excluded)}")
    if skipped:
        print("Skip reasons:", json.dumps(Counter(item.get("reasons", []) [0] if item.get("reasons") else "unknown" for item in skipped), ensure_ascii=False))
    if not ready: print(f"No evaluable rows; skipped {len(skipped)}."); return 2
    scores=asyncio.run(score(ready,a.model)); write(a.output,scores); summary={"evaluated_rows":len(scores),"decision_only_rows":len(excluded),"skipped_rows":len(skipped),"diagnostics":diagnostics,"evaluation_model":a.model,"context_selection":"input_retrieved_contexts_unchanged","context_precision_question":"rubric_question_with_ad_copy","reference_for_retrieval_metrics":"reference_contexts","answer_correctness_reference":"gold_decision_violation_code_and_rationale","faithfulness_context_rows":dict(Counter("judge_input" if r.get("metadata",{}).get("judge_input") else "retrieved_contexts" for r in ready)),"retrieval_metrics":["context_precision","context_recall","context_relevance"],"answer_metrics":["faithfulness","answer_relevancy","answer_correctness"],"failure_type_counts":dict(Counter(x.get("failure_type") for x in scores if x.get("failure_type"))),"targets":TARGETS,"metrics":{}}
    for name,target in TARGETS.items():
        valid=[x[name] for x in scores if x.get(name) is not None]
        if not valid:
            summary["metrics"][name]={"mean":None,"target":target,"met":False,"valid_rows":0}
            continue
        mean=sum(valid)/len(valid)
        met = mean <= target if name in LOWER_IS_BETTER else mean >= target
        summary["metrics"][name]={"mean":mean,"target":target,"met":met,"valid_rows":len(valid),"error_rows":len(scores)-len(valid)}
    Path(a.summary_output).write_text(json.dumps(summary,ensure_ascii=False,indent=2)+"\n",encoding="utf-8"); return 0
if __name__=="__main__": raise SystemExit(main())
