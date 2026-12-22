"""Prepare and evaluate the RAGAS 0.4.3 single-turn schema."""
from __future__ import annotations
import argparse, asyncio, json, os
from datetime import date
from pathlib import Path
from openai import AsyncOpenAI
from ragas.llms import llm_factory
from ragas.metrics.collections import ContextPrecision, ContextRecall, Faithfulness

TARGETS = {"faithfulness": .85, "context_recall": .80, "context_precision": .80}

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

def run_runtime(path, output, index_version, agent_url, agent_model, api_key=""):
    import httpx
    from src.retrieval.search_evidence import initialize_search
    from src.supervisor.retrieval_evidence import retrieval_request, search_from_retrieval
    from src.supervisor.fixed_review import judge_with_http
    from src.supervisor.review_jobs import ReviewJob
    rows = read(path)
    service = initialize_search(index_version, retriever="neo4j_fused", graph_expansion=True, legal_strategy="guarded_v17")
    with httpx.Client(timeout=120) as client:
        for row in rows:
            try:
                meta = row.get("metadata", {}); facts = meta.get("product_facts") or {}
                job = ReviewJob.model_validate({"schemaVersion":"1.0", "runId":f"ragas_{meta.get('source_case_id')}", "reviewId":f"ragas_{meta.get('source_case_id')}", "stage":"AI_SCREENING", "title":meta.get("source_case_id", "ragas"), "productCategory":meta.get("product_category", "GENERAL_FOOD"), "channel":"DETAIL_PAGE", "mainIngredients":facts.get("ingredients", []), "recognitionNo":facts.get("recognition_no"), "text":row["user_input"], "attachments":[]})
                raw = service.search_evidence(retrieval_request(job, date.fromisoformat(meta.get("as_of_date", "2026-12-21")))).model_dump(mode="json")
                fixed = search_from_retrieval(raw, job)
                row["retrieved_contexts"] = [x.quote for x in fixed.results if x.quote]
                prediction = judge_with_http(client, agent_url, agent_model, job, fixed, api_key)
                row["response"] = f"{prediction.decision}: {prediction.rationale}"
                meta.update({"retrieval_status":"succeeded", "answer_status":"generated"})
            except Exception as exc:
                row.setdefault("metadata", {}).update({"retrieval_status":"failed", "runtime_error":f"{type(exc).__name__}: {exc}"})
    write(output, rows)

def clean_path(path): return Path(str(path).replace("\\\\", "\\"))
def read(path): return [json.loads(x) for x in clean_path(path).read_text(encoding="utf-8-sig").splitlines() if x.strip()]
def write(path, rows):
    clean_path(path).parent.mkdir(parents=True, exist_ok=True)
    clean_path(path).write_text("".join(json.dumps(x, ensure_ascii=False)+"\n" for x in rows), encoding="utf-8")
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
        meta.update({"contexts_source":"not_retrieved", "answer_status":"pending", "reference_context_status":"available" if refs else "missing", "evaluation_split":"ragas_retrieval" if refs else "decision_only", "chunk_id_namespace":"golden_current", "as_of_date":meta.get("as_of_date","2026-12-21"), "corpus_version":meta.get("corpus_version","pending_rag_index"), "policy_version":meta.get("policy_version","pending_policy_release")})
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
        if contexts: row["retrieved_contexts"] = contexts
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
    ready=[]; skipped=[]
    for line,row in enumerate(read(path),1):
        missing=[k for k in ("user_input","response","reference","retrieved_contexts") if not row.get(k)]
        if missing or not isinstance(row.get("retrieved_contexts"),list): skipped.append({"line":line,"case_id":row.get("metadata",{}).get("source_case_id"),"reasons":missing or ["invalid_retrieved_contexts"]})
        else: ready.append(row)
    return ready,skipped

def write_decision_only(source, output):
    rows = []
    for row in read(source):
        meta = row.get("metadata", {})
        if meta.get("evaluation_split") == "decision_only":
            rows.append({"user_input": row.get("user_input"), "response": row.get("response"), "reference": row.get("reference"), "expected_decision": meta.get("expected_decision"), "case_id": meta.get("source_case_id"), "case_type": meta.get("case_type"), "target_failure": meta.get("target_failure", [])})
    write(output, rows)

async def score(rows, model):
    llm=llm_factory(model, client=AsyncOpenAI()); metrics={"faithfulness":Faithfulness(llm=llm),"context_recall":ContextRecall(llm=llm),"context_precision":ContextPrecision(llm=llm)}; out=[]
    for row in rows:
        result={"case_id":row.get("metadata",{}).get("source_case_id")}
        for name,metric in metrics.items():
            args={"user_input":row["user_input"],"retrieved_contexts":row["retrieved_contexts"]}
            if name=="faithfulness":
                args["response"]=row["response"]
            else:
                args["reference"]=row["reference"]
            result[name]=(await metric.ascore(**args)).value
        out.append(result)
    return out

def main():
    # Runtime execution is exposed through the dedicated pipeline script to
    # keep this evaluator backward compatible.
    p=argparse.ArgumentParser(); p.add_argument("--input",default="data/data_evaluation/ragas_input_v1.jsonl"); p.add_argument("--run-runtime",action="store_true",help="run retrieval and agent review before scoring"); p.add_argument("--prepare",action="store_true"); p.add_argument("--prepared-input",default="data/data_evaluation/ragas_input_prepared_v1.jsonl"); p.add_argument("--redteam-input"); p.add_argument("--search-input-output"); p.add_argument("--retrieval-results"); p.add_argument("--agent-results"); p.add_argument("--chunk-id-map",default="data/data_evaluation/redteam_chunk_id_map_v1.json"); p.add_argument("--decision-output",default="data/data_evaluation/ragas_decision_only_v1.jsonl"); p.add_argument("--output",default="data/data_evaluation/ragas_results_v1.jsonl"); p.add_argument("--skipped-output",default="data/data_evaluation/ragas_skipped_v1.jsonl"); p.add_argument("--summary-output",default="data/data_evaluation/ragas_summary_v1.json"); p.add_argument("--model",default=os.getenv("RAGAS_EVAL_MODEL","gpt-4o-mini")); a=p.parse_args(); source=a.input
    if a.run_runtime or os.getenv("RAGAS_RUN_RUNTIME") == "1":
        if not os.getenv("RAGAS_INDEX_VERSION") or not os.getenv("AGENT_MODEL_BASE_URL") or not os.getenv("AGENT_MODEL_NAME"):
            raise SystemExit("RAGAS_INDEX_VERSION, AGENT_MODEL_BASE_URL, AGENT_MODEL_NAME are required")
        runtime_output = os.getenv("RAGAS_RUNTIME_OUTPUT", "data/data_evaluation/ragas_input_runtime_v1.jsonl")
        run_runtime(source, runtime_output, os.environ["RAGAS_INDEX_VERSION"], os.environ["AGENT_MODEL_BASE_URL"], os.environ["AGENT_MODEL_NAME"], os.getenv("AGENT_MODEL_API_KEY", ""))
        source = runtime_output
    if a.prepare:
        source=a.prepared_input; prepare(a.input,source,a.redteam_input or find_file(Path(a.input).parent,"redteam_case"))
        if a.search_input_output: search_input(source,a.search_input_output)
    if a.retrieval_results or a.agent_results:
        merge_runtime_results(source, source, a.retrieval_results, a.agent_results, a.chunk_id_map)
    ready,skipped=load_ready(source); write(a.skipped_output,skipped); write_decision_only(source, a.decision_output)
    if not ready: print(f"No evaluable rows; skipped {len(skipped)}."); return 2
    scores=asyncio.run(score(ready,a.model)); write(a.output,scores); summary={"evaluated_rows":len(scores),"skipped_rows":len(skipped),"targets":TARGETS,"metrics":{}}
    for name,target in TARGETS.items():
        mean=sum(x[name] for x in scores)/len(scores); summary["metrics"][name]={"mean":mean,"target":target,"met":mean>=target}
    Path(a.summary_output).write_text(json.dumps(summary,ensure_ascii=False,indent=2)+"\n",encoding="utf-8"); return 0
if __name__=="__main__": raise SystemExit(main())
