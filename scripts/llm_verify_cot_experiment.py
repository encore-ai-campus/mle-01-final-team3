"""llm_verify 프롬프트 비교 실험(E0 현행 vs E1 단계별 확인) 준비·실행·채점.

계약: docs/experiments/cot_react_experiment_contract.md §4.
운영 코드(src/data_extraction/llm_verify.py)는 바꾸지 않는다. 이 스크립트는 운영 모듈의
SYSTEM_PROMPT·build_user_prompt·VerifyResponse·apply_verdicts·record_source_text 를 그대로 가져다 쓴다.

E0: llm_verify.SYSTEM_PROMPT 그대로.
E1: E0 와 같은 판정 기준 본문 + 후보마다 ①원문 위치 → ②광고 문구 여부 → ③OCR 교정 가능성을 순서대로
    확인하고 그 결과를 reason 에 먼저 쓴 뒤 verdict 를 정하라는 절차. 출력 계약(VerifyResponse/ClaimVerdict)은 같다.
    (JSON 키 순서만 바꾼 것이 아니다. 키 순서는 원시 출력에서 실제로 지켜졌는지 따로 기록한다.)

하위 명령
  prepare  표본 청크 → 규칙 후보(pattern_extractor) 고정 입력 JSONL + 사람 검수용 후보별 정답표 초안
  run      고정 입력으로 E0/E1 호출, 후처리 전 후보별 원시 판정 저장 + 최종 추출 결과(apply_verdicts) 저장
  score    사람이 확정한 정답표로 E0/E1 를 같은 방식으로 채점. 정답이 없으면 '스모크'로만 표시

실행 예
  python scripts/llm_verify_cot_experiment.py prepare --set gold_ocr6
  python scripts/llm_verify_cot_experiment.py run --input <input.jsonl> --out-dir <dir> --conditions E0,E1 --max-calls 12
  python scripts/llm_verify_cot_experiment.py run ... --mock          # 키 없이 배선 확인(결정론 대체)
  python scripts/llm_verify_cot_experiment.py score --run-dir <dir> --gold <reviewed_gold.jsonl>
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.data_extraction import llm_verify as LV  # noqa: E402
from src.data_extraction import pattern_extractor as PE  # noqa: E402

EXP_DIR = ROOT / "data" / "data_evaluation" / "cot_react" / "llm_verify"
GOLD_PATH = ROOT / "data" / "data_extraction" / "extraction_gold_v1.jsonl"
SAMPLE_PATH = ROOT / "data" / "data_evaluation" / "extraction_eval" / "sample_chunks.jsonl"
HOLDOUT_PATH = ROOT / "data" / "data_evaluation" / "extraction_eval" / "holdout_chunks.jsonl"
VERDICTS = ("keep", "reject", "normalize")

# ---------------------------------------------------------------- 프롬프트
_E0_FORMAT_MARK = "출력은 JSON 객체 하나이며"


def _e0_body() -> str:
    """E0 의 판정 기준 본문(출력 형식 문장 앞까지). E1 은 이 본문을 글자 그대로 공유한다."""
    head, sep, _ = LV.SYSTEM_PROMPT.partition(_E0_FORMAT_MARK)
    if not sep:
        raise RuntimeError("llm_verify.SYSTEM_PROMPT 에서 출력 형식 문장을 찾지 못했다. E1 구성을 다시 확인할 것.")
    return head


E1_PROCEDURE = (
    "판정 절차: 후보마다 아래 세 가지를 순서대로 확인한 다음에 verdict 를 정한다. "
    "① 원문 위치 — 후보가 [OCR 텍스트]에 실제로 있는가(공백·줄바꿈 차이는 무시). 없으면 reject. "
    "② 광고 문구 여부 — 원문 문맥에서 이 후보가 사례가 광고에 사용했다고 제시한 표현인가, "
    "아니면 위 reject 기준(OCR 깨진 문자열·문장부호·사례 설명의 틀 단어·일반명사·대상자·분류명·가격·배송·장식 문구)에 해당하는가. "
    "위법·부당 여부는 이 단계의 근거가 아니다. 광고 문구가 아니면 reject. "
    "③ OCR 교정 가능성 — 철자가 깨졌거나 잘렸을 때, 원문 문맥에서 표준형이 명확하고 그 표준형을 OCR 텍스트에서 복원할 수 있는가. "
    "가능하면 normalize, 교정이 필요 없으면 keep. 표준형이 명확하지 않으면 추측해 교정하지 않는다. "
    "reason 에는 세 확인 결과를 이 순서대로 짧게(80자 이내) 쓴다. 예: '①있음 ②광고문구(▶ 등으로 광고 목록) ③교정 불필요'. "
)
E1_FORMAT = (
    "출력은 JSON 객체 하나이며 형식은 {\"verdicts\":[{\"candidate\":str,\"reason\":str,"
    "\"verdict\":\"keep|reject|normalize\",\"normalized_value\":str|null}]} 이다. "
    "각 후보 객체에서 reason 을 verdict 보다 먼저 작성한다. 후보마다 정확히 하나의 verdict 를 준다."
)
PROMPTS = {
    "E0": {"version": "llm_verify.SYSTEM_PROMPT@current", "text": LV.SYSTEM_PROMPT},
    "E1": {"version": "E1-stepwise-v1", "text": _e0_body() + E1_PROCEDURE + E1_FORMAT},
}


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load_jsonl(path: Path) -> list[dict]:
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()]


def write_jsonl(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")


def _ws(text: str | None) -> str:
    return re.sub(r"\s+", "", text or "")


def git_commit() -> str | None:
    try:
        return subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True,
                              check=True).stdout.strip()
    except Exception:  # noqa: BLE001
        return None


# ---------------------------------------------------------------- prepare
def _gold_ocr_rows() -> list[dict]:
    return [r for r in load_jsonl(GOLD_PATH) if r.get("route") == "ocr_caption" and r.get("reviewStatus") == "APPROVED"]


def select_chunks(set_name: str) -> list[tuple[str, dict, dict | None]]:
    """(sample_id, chunk, gold_row|None). gold_ocr6=추출 원장 OCR 승인 표본, holdout_ocr=홀드아웃 사례 청크."""
    if set_name == "gold_ocr6":
        gold = {r["sourceRef"]["chunkId"]: r for r in _gold_ocr_rows()}
        chunks = {c["chunk_id"]: c for c in load_jsonl(SAMPLE_PATH) if c["chunk_id"] in gold}
        out = []
        for cid, g in gold.items():
            c = chunks.get(cid)
            if c is None:
                raise SystemExit(f"표본 청크 파일에 {cid} 가 없다")
            if c["text"] != g["inputText"]:
                raise SystemExit(f"{cid}: 청크 원문이 정답 원장의 inputText 와 다르다")
            out.append((g["id"], c, g))
        return out
    if set_name == "holdout_ocr":
        from src.data_extraction import router as R
        return [(f"H-{c['chunk_id']}", c, None) for c in load_jsonl(HOLDOUT_PATH) if R.route(c) == "ocr_caption"]
    raise SystemExit(f"알 수 없는 표본 집합: {set_name}")


def _gold_hint(candidate: str, gold_row: dict | None) -> tuple[str | None, str | None]:
    """승인 원장의 최종 광고 표현 목록과 기계적으로 대조한 참고값. 사람 정답이 아니다."""
    if gold_row is None:
        return None, None
    for e in gold_row["entities"]:
        if e["entityType"] != "AdvertisementClaim":
            continue
        if candidate == e.get("normalizedText") or candidate == e["text"]:
            return "keep", None
        if _ws(candidate) == _ws(e.get("normalizedText")) or _ws(candidate) == _ws(e["text"]):
            return "normalize", e.get("normalizedText") or e["text"]
    return "reject", None


def cmd_prepare(args) -> None:
    out_dir = args.out_dir or EXP_DIR / "inputs"
    rows, review = [], []
    for sample_id, chunk, gold_row in select_chunks(args.set):
        rec = PE.extract_from_chunk(chunk)
        if rec is None:
            continue
        candidates = [e["mention"] for e in rec["entities"] if e["entity_type"] == "AdvertisementClaim"]
        if not candidates:
            continue
        src = LV.record_source_text(rec)
        rows.append({
            "sample_id": sample_id, "chunk_id": chunk["chunk_id"], "document_id": chunk["document_id"],
            "source_text": src, "source_text_sha256": sha256_text(src),
            "prompt_text_truncated": len(src) > 1500,  # build_user_prompt 는 앞 1500자만 보낸다(E0/E1 공통)
            "candidates": candidates, "pattern_record": rec,
        })
        for i, cand in enumerate(candidates, 1):
            hint, hint_norm = _gold_hint(cand, gold_row)
            review.append({
                "sample_id": sample_id, "chunk_id": chunk["chunk_id"], "candidate_index": i, "candidate": cand,
                "in_source_text": _ws(cand) in _ws(src),
                "hint_from_extraction_gold": hint, "hint_normalized_value": hint_norm,
                "hint_source": "extraction_gold_v1 최종 AdvertisementClaim 목록과 문자열 대조(기계적 참고값, 사람 정답 아님)"
                if gold_row else None,
                "human_verdict": None, "human_normalized_value": None, "human_note": None,
                "reviewer": None, "reviewed_at": None, "review_status": "PENDING",
            })
    inp = out_dir / f"llm_verify_input_{args.set}.jsonl"
    draft = out_dir / f"llm_verify_gold_draft_{args.set}.jsonl"
    write_jsonl(inp, rows)
    if draft.exists() and not args.overwrite_draft:
        print(f"[유지] 정답표 초안이 이미 있어 덮어쓰지 않음: {draft}")
    else:
        write_jsonl(draft, review)
    print(json.dumps({"set": args.set, "samples": len(rows), "candidates": sum(len(r["candidates"]) for r in rows),
                      "input": str(inp.relative_to(ROOT)), "input_sha256": sha256_file(inp),
                      "gold_draft": str(draft.relative_to(ROOT)),
                      "calls_per_condition": len(rows)}, ensure_ascii=False, indent=2))


# ---------------------------------------------------------------- run
CallFn = Callable[[str, str], dict]  # (system, user) -> {"text","input_tokens","output_tokens","model_name",...}


def openai_call_fn(model: str) -> tuple[CallFn, dict]:
    """운영과 같은 실행기(llm_chain.openai_llm: temperature=0, JSON 모드, max_retries=5)를 쓰되
    파서 앞의 원시 출력을 보관하기 위해 prompt|model 까지만 호출하고, 파싱은 같은 PydanticOutputParser 로 한다."""
    from langchain_core.messages import SystemMessage
    from langchain_core.prompts import ChatPromptTemplate
    from src.data_extraction.llm_chain import openai_llm
    client = openai_llm(model)

    def call(system_prompt: str, user_prompt: str) -> dict:
        prompt = ChatPromptTemplate.from_messages([SystemMessage(content=system_prompt), ("human", "{user_prompt}")])
        msg = (prompt | client.model).invoke({"user_prompt": user_prompt},
                                             config={"callbacks": [client.usage_callback]})
        usage = msg.usage_metadata or {}
        meta = msg.response_metadata or {}
        return {"text": msg.content, "input_tokens": usage.get("input_tokens"),
                "output_tokens": usage.get("output_tokens"), "model_name": meta.get("model_name"),
                "system_fingerprint": meta.get("system_fingerprint"), "finish_reason": meta.get("finish_reason")}

    settings = {"provider": "openai", "temperature": 0, "response_format": "json_object", "max_retries": 5,
                "max_output_tokens": None, "note": "HTTP 재시도는 SDK 내부에서 일어나며 calls 에는 논리 호출만 센다"}
    return call, settings


def mock_call_fn(system_prompt: str, user_prompt: str) -> dict:
    """키 없이 쓰는 결정론 대체(llm_verify.verify_mock). 토큰은 0."""
    cands = [ln[2:] for ln in user_prompt.split("[후보 표현]\n", 1)[1].split("\n\n", 1)[0].splitlines()]
    resp = LV.verify_mock("", cands)
    return {"text": resp.model_dump_json(), "input_tokens": 0, "output_tokens": 0, "model_name": "mock"}


def parse_response(text: str):
    from langchain_core.output_parsers import PydanticOutputParser
    return PydanticOutputParser(pydantic_object=LV.VerifyResponse).parse(text)


def _key_order_reason_first(raw_text: str) -> bool | None:
    """원시 JSON 에서 각 후보 객체의 reason 키가 verdict 키보다 앞에 나왔는가(모두 그렇다면 True)."""
    try:
        obj = json.loads(raw_text)
        items = obj.get("verdicts", [])
        if not items:
            return None
        flags = []
        for it in items:
            keys = list(it.keys())
            if "reason" in keys and "verdict" in keys:
                flags.append(keys.index("reason") < keys.index("verdict"))
        return all(flags) if flags else None
    except Exception:  # noqa: BLE001
        return None


def raw_candidate_rows(candidates: list[str], verdicts: list, source_text: str) -> tuple[list[dict], dict]:
    """후처리 전 후보별 판정. 운영과 같은 규칙(보낸 후보만 수용, 같은 후보는 마지막 판정)을 그대로 적용해
    어떤 판정이 최종에 반영될지도 함께 남긴다(pipeline_outcome 은 파생값)."""
    cand_set = set(candidates)
    vmap = {v.candidate: v for v in verdicts if v.candidate in cand_set}
    counts = Counter(v.candidate for v in verdicts)
    rows = []
    for i, c in enumerate(candidates, 1):
        v = vmap.get(c)
        if v is None:
            rows.append({"candidate_index": i, "candidate": c, "returned": False, "verdict": None,
                         "normalized_value": None, "reason": None, "duplicate_verdicts": 0,
                         "pipeline_outcome": "kept_unverified(missing)"})
            continue
        if v.verdict == "reject":
            outcome = "removed"
        elif v.verdict == "normalize" and v.normalized_value:
            outcome = "normalized" if v.normalized_value in source_text else "kept(normalize_guard_blocked)"
        else:
            outcome = "kept"
        rows.append({"candidate_index": i, "candidate": c, "returned": True, "verdict": v.verdict,
                     "normalized_value": v.normalized_value, "reason": v.reason,
                     "duplicate_verdicts": counts[c] - 1, "pipeline_outcome": outcome})
    extras = [{"candidate": v.candidate, "verdict": v.verdict, "normalized_value": v.normalized_value}
              for v in verdicts if v.candidate not in cand_set]
    return rows, {"unknown_candidate_verdicts": extras, "vmap": vmap}


def run_condition(cond: str, inputs: list[dict], call: CallFn, input_sha: str, model: str,
                  validator=None) -> tuple[list[dict], list[dict], dict]:
    prompt = PROMPTS[cond]
    psha = sha256_text(prompt["text"])
    raw_rows, final_rows = [], []
    tot = Counter()
    for item in inputs:
        cands, src = item["candidates"], item["source_text"]
        user_prompt = LV.build_user_prompt(src, cands)
        started = datetime.now(timezone.utc).isoformat()
        t0 = time.perf_counter()
        resp_meta, raw_text, error, parsed = {}, None, None, None
        try:
            resp_meta = call(prompt["text"], user_prompt)
            raw_text = resp_meta.get("text")
            parsed = parse_response(raw_text)
        except Exception as exc:  # noqa: BLE001
            error = f"{type(exc).__name__}: {str(exc)[:300]}"
            raw_text = raw_text if raw_text is not None else getattr(exc, "llm_output", None)
        latency = round(time.perf_counter() - t0, 3)
        tot["calls"] += 1
        tot["input_tokens"] += resp_meta.get("input_tokens") or 0
        tot["output_tokens"] += resp_meta.get("output_tokens") or 0
        tot["latency_s"] += latency
        tot["candidates"] += len(cands)
        if error:
            tot["errors"] += 1
        cand_rows, extra = raw_candidate_rows(cands, parsed.verdicts if parsed else [], src) if parsed else (
            [{"candidate_index": i, "candidate": c, "returned": False, "verdict": None, "normalized_value": None,
              "reason": None, "duplicate_verdicts": 0, "pipeline_outcome": "kept_unverified(call_error)"}
             for i, c in enumerate(cands, 1)], {"unknown_candidate_verdicts": [], "vmap": None})
        raw_rows.append({
            "condition": cond, "sample_id": item["sample_id"], "chunk_id": item["chunk_id"],
            "model": model, "response_model": resp_meta.get("model_name"),
            "system_fingerprint": resp_meta.get("system_fingerprint"), "finish_reason": resp_meta.get("finish_reason"),
            "prompt_version": prompt["version"], "prompt_sha256": psha,
            "input_file_sha256": input_sha, "source_text_sha256": item["source_text_sha256"],
            "user_prompt_sha256": sha256_text(user_prompt),
            "started_at": started, "latency_s": latency, "calls": 1,
            "input_tokens": resp_meta.get("input_tokens"), "output_tokens": resp_meta.get("output_tokens"),
            "error": error, "reason_key_before_verdict": _key_order_reason_first(raw_text) if raw_text else None,
            "n_candidates": len(cands), "n_returned": sum(r["returned"] for r in cand_rows),
            "candidates": cand_rows, "unknown_candidate_verdicts": extra["unknown_candidate_verdicts"],
            "raw_output": raw_text,
        })
        # 최종 추출 결과: 운영 후처리(apply_verdicts)를 그대로 적용. 실패 시 운영과 같이 규칙 결과 유지.
        rec = json.loads(json.dumps(item["pattern_record"], ensure_ascii=False))
        if extra["vmap"] is not None:
            rec = LV.apply_verdicts(rec, extra["vmap"])
        else:
            rec.setdefault("notes", []).append(f"OCR 검증 실패, 규칙 결과 유지: {error.split(':')[0] if error else ''}")
        if validator is not None:
            errs = [e.message for e in validator.iter_errors(rec)]
            if errs:
                tot["schema_errors"] += 1
        final_rows.append(rec)
    summary = {"condition": cond, "prompt_version": prompt["version"], "prompt_sha256": psha, **dict(tot),
               "latency_s": round(tot["latency_s"], 3)}
    return raw_rows, final_rows, summary


def cmd_run(args) -> None:
    inputs = load_jsonl(args.input)
    conds = [c.strip() for c in args.conditions.split(",") if c.strip()]
    for c in conds:
        if c not in PROMPTS:
            raise SystemExit(f"알 수 없는 조건: {c}")
    planned = len(inputs) * len(conds)
    plan = {"samples": len(inputs), "candidates": sum(len(r["candidates"]) for r in inputs),
            "conditions": conds, "planned_calls": planned, "max_calls": args.max_calls}
    print(json.dumps({"plan": plan}, ensure_ascii=False))
    if args.dry_run:
        return
    if not args.mock and planned > args.max_calls:
        raise SystemExit(f"예상 호출 {planned}회가 --max-calls {args.max_calls} 를 넘는다. 범위를 줄이거나 한도를 올릴 것.")

    if args.mock:
        call, settings, model = mock_call_fn, {"provider": "mock"}, "mock"
    else:
        try:
            from dotenv import load_dotenv
            load_dotenv(ROOT / ".env")
        except Exception:  # noqa: BLE001
            pass
        if not os.environ.get("OPENAI_API_KEY"):
            raise SystemExit("OPENAI_API_KEY 가 없다. 배선만 확인하려면 --mock.")
        model = args.model or os.environ.get("OPENAI_MODEL") or "gpt-4o-mini"  # pipeline.py 와 같은 기본값
        call, settings = openai_call_fn(model)

    import jsonschema
    schema = json.loads((ROOT / "data/data_extraction/extraction_result.schema.json").read_text(encoding="utf-8"))
    validator = jsonschema.Draft202012Validator(schema)

    out = args.out_dir
    out.mkdir(parents=True, exist_ok=True)
    input_sha = sha256_file(args.input)
    summaries, files = [], {}
    for c in conds:
        raw, final, summ = run_condition(c, inputs, call, input_sha, model, validator)
        write_jsonl(out / f"llm_verify_{c}.jsonl", raw)
        write_jsonl(out / f"final_{c}.jsonl", final)
        summaries.append(summ)
        files[c] = {"raw": f"llm_verify_{c}.jsonl", "raw_sha256": sha256_file(out / f"llm_verify_{c}.jsonl"),
                    "final": f"final_{c}.jsonl", "final_sha256": sha256_file(out / f"final_{c}.jsonl")}
    manifest = {
        "experiment": "llm_verify E0/E1 prompt comparison",
        "status": "SMOKE_TEST" if args.smoke else "RUN",
        "contract": "docs/experiments/cot_react_experiment_contract.md §4",
        "created_at": datetime.now(timezone.utc).isoformat(), "code_commit": git_commit(),
        "code_dirty_note": "실험 스크립트가 커밋 전이면 commit 은 기준 커밋이다",
        "script_sha256": sha256_file(Path(__file__)),
        "input": {"path": str(args.input.resolve().relative_to(ROOT)) if args.input.resolve().is_relative_to(ROOT)
                  else str(args.input), "sha256": input_sha, **{k: plan[k] for k in ("samples", "candidates")},
                  "sample_ids": [r["sample_id"] for r in inputs], "chunk_ids": [r["chunk_id"] for r in inputs]},
        "model": model, "generation": settings,
        "prompts": {c: {"version": PROMPTS[c]["version"], "sha256": sha256_text(PROMPTS[c]["text"])} for c in conds},
        "user_prompt_builder": "llm_verify.build_user_prompt (원문 앞 1500자, E0/E1 공통)",
        "postprocess": "llm_verify.apply_verdicts (원문 일치 가드·pending 유지, 운영과 동일)",
        "summaries": summaries, "files": files,
    }
    (out / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"out_dir": str(out), "summaries": summaries}, ensure_ascii=False, indent=2))


# ---------------------------------------------------------------- score
def _pred_label(row: dict) -> str:
    return row["verdict"] if row["returned"] else "missing"


def score_condition(raw_rows: list[dict], gold: dict[tuple[str, int], dict], price_in: float | None,
                    price_out: float | None) -> dict:
    labels = VERDICTS + ("missing",)
    confusion = {g: Counter() for g in VERDICTS}
    per_class = {g: {"correct": 0, "total": 0} for g in VERDICTS}
    correct = total = 0
    false_reject, wrong_keep, out_of_source_norm, wrong_norm_value = [], [], [], []
    for call in raw_rows:
        src_ok = None
        for r in call["candidates"]:
            pred = _pred_label(r)
            if r["verdict"] == "normalize" and r["normalized_value"] is not None:
                # 원문 밖 교정은 정답 유무와 상관없이 센다(운영 가드는 원문 부분문자열로 판정)
                src_ok = call.get("_source_text") is None or r["normalized_value"] in call["_source_text"]
                if not src_ok:
                    out_of_source_norm.append({"sample_id": call["sample_id"], "candidate": r["candidate"],
                                               "normalized_value": r["normalized_value"]})
            g = gold.get((call["sample_id"], r["candidate_index"]))
            if g is None:
                continue
            gv = g["human_verdict"]
            total += 1
            per_class[gv]["total"] += 1
            confusion[gv][pred] += 1
            ok = pred == gv
            if ok and gv == "normalize":
                ok = _ws(r["normalized_value"]) == _ws(g.get("human_normalized_value"))
                if not ok:
                    wrong_norm_value.append({"sample_id": call["sample_id"], "candidate": r["candidate"],
                                             "pred": r["normalized_value"], "gold": g.get("human_normalized_value")})
            if ok:
                correct += 1
                per_class[gv]["correct"] += 1
            item = {"sample_id": call["sample_id"], "candidate": r["candidate"], "gold": gv, "pred": pred,
                    "reason": r["reason"]}
            if gv in ("keep", "normalize") and pred == "reject":
                false_reject.append(item)
            if gv == "reject" and pred in ("keep", "normalize", "missing"):
                wrong_keep.append(item)  # missing 은 운영에서 미검증으로 남으므로 잘못 유지로 본다
    calls = len(raw_rows)
    n_cand = sum(c["n_candidates"] for c in raw_rows)
    tin = sum(c["input_tokens"] or 0 for c in raw_rows)
    tout = sum(c["output_tokens"] or 0 for c in raw_rows)
    lat = sum(c["latency_s"] for c in raw_rows)
    cost = None
    if price_in is not None and price_out is not None:
        cost = round(tin / 1e6 * price_in + tout / 1e6 * price_out, 6)
    frac = lambda a, b: {"numerator": a, "denominator": b, "value": round(a / b, 4) if b else None}  # noqa: E731
    return {
        "accuracy": frac(correct, total),
        "per_gold_class": {g: frac(v["correct"], v["total"]) for g, v in per_class.items()},
        "confusion_gold_to_pred": {g: {p: confusion[g][p] for p in labels} for g in VERDICTS},
        "false_reject_of_ad_copy": {"count": len(false_reject), "items": false_reject},
        "wrong_keep_or_normalize_of_non_ad": {"count": len(wrong_keep), "items": wrong_keep},
        "normalize_out_of_source": {"count": len(out_of_source_norm), "items": out_of_source_norm},
        "normalize_wrong_value": {"count": len(wrong_norm_value), "items": wrong_norm_value},
        "missing_verdicts": sum(not r["returned"] for c in raw_rows for r in c["candidates"]),
        "call_errors": sum(bool(c["error"]) for c in raw_rows),
        "cost": {"calls": calls, "candidates": n_cand, "input_tokens": tin, "output_tokens": tout,
                 "tokens_per_candidate": round((tin + tout) / n_cand, 1) if n_cand else None,
                 "latency_s_total": round(lat, 3), "latency_s_per_call": round(lat / calls, 3) if calls else None,
                 "usd": cost, "usd_per_candidate": round(cost / n_cand, 8) if cost is not None and n_cand else None,
                 "price_per_1m_tokens": {"input": price_in, "output": price_out}},
        "reason_key_before_verdict_calls": sum(c.get("reason_key_before_verdict") is True for c in raw_rows),
    }


def diff_conditions(a: list[dict], b: list[dict], name_a: str, name_b: str) -> list[dict]:
    bmap = {(c["sample_id"], r["candidate_index"]): r for c in b for r in c["candidates"]}
    diffs = []
    for c in a:
        for r in c["candidates"]:
            o = bmap.get((c["sample_id"], r["candidate_index"]))
            if o is None:
                continue
            if (_pred_label(r), r["normalized_value"]) != (_pred_label(o), o["normalized_value"]):
                diffs.append({"sample_id": c["sample_id"], "chunk_id": c["chunk_id"], "candidate": r["candidate"],
                              name_a: {"verdict": _pred_label(r), "normalized_value": r["normalized_value"],
                                       "reason": r["reason"]},
                              name_b: {"verdict": _pred_label(o), "normalized_value": o["normalized_value"],
                                       "reason": o["reason"]}})
    return diffs


def load_reviewed_gold(path: Path | None) -> tuple[dict, dict]:
    if path is None:
        return {}, {"path": None, "approved": 0, "pending": None}
    rows = load_jsonl(path)
    approved = {}
    for r in rows:
        if r.get("review_status") == "APPROVED" and r.get("human_verdict") in VERDICTS:
            if r["human_verdict"] == "normalize" and not r.get("human_normalized_value"):
                raise SystemExit(f"{r['sample_id']}/{r['candidate']}: normalize 정답에 human_normalized_value 가 없다")
            approved[(r["sample_id"], r["candidate_index"])] = r
    return approved, {"path": str(path), "sha256": sha256_file(path), "rows": len(rows), "approved": len(approved),
                      "pending": len(rows) - len(approved)}


def cmd_score(args) -> None:
    run_dir = args.run_dir
    manifest = json.loads((run_dir / "manifest.json").read_text(encoding="utf-8"))
    inputs = {r["sample_id"]: r for r in load_jsonl(ROOT / manifest["input"]["path"])} \
        if (ROOT / manifest["input"]["path"]).exists() else {}
    gold, gold_info = load_reviewed_gold(args.gold)
    conds = list(manifest["files"].keys())
    raw = {}
    for c in conds:
        rows = load_jsonl(run_dir / manifest["files"][c]["raw"])
        for r in rows:
            if r["sample_id"] in inputs:
                r["_source_text"] = inputs[r["sample_id"]]["source_text"]
        raw[c] = rows
    all_reviewed = gold_info["approved"] > 0 and not gold_info["pending"]
    status = "OFFICIAL_ON_REVIEWED_GOLD" if all_reviewed else (
        "PARTIAL_REVIEW_NOT_OFFICIAL" if gold_info["approved"] else "SMOKE_TEST_NO_HUMAN_GOLD")
    report = {"status": status, "run_dir": str(run_dir), "run_status": manifest.get("status"),
              "model": manifest.get("model"), "input_sha256": manifest["input"]["sha256"], "gold": gold_info,
              "note": "사람 검수 정답이 전부 승인되기 전 수치는 공식 정확도·개선으로 보고하지 않는다.",
              "conditions": {c: score_condition(raw[c], gold, args.price_in, args.price_out) for c in conds}}
    if not gold:
        for c in conds:  # 정답 없는 스모크에서는 정확도 칸을 비운다
            for k in ("accuracy", "per_gold_class", "confusion_gold_to_pred", "false_reject_of_ad_copy",
                      "wrong_keep_or_normalize_of_non_ad", "normalize_wrong_value"):
                report["conditions"][c].pop(k, None)
        report["verdict_distribution"] = {c: dict(Counter(_pred_label(r) for x in raw[c] for r in x["candidates"]))
                                          for c in conds}
    if "E0" in raw and "E1" in raw:
        report["e0_e1_differences"] = diff_conditions(raw["E0"], raw["E1"], "E0", "E1")
    out = args.out or run_dir / ("metrics.json" if all_reviewed else "metrics_smoke.json")
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    brief = {"status": status, "out": str(out), "differences": len(report.get("e0_e1_differences", [])),
             **{c: {k: report["conditions"][c].get(k) for k in ("accuracy", "missing_verdicts", "call_errors")}
                for c in conds}}
    print(json.dumps(brief, ensure_ascii=False, indent=2))


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("prepare")
    p.add_argument("--set", choices=["gold_ocr6", "holdout_ocr"], required=True)
    p.add_argument("--out-dir", type=Path)
    p.add_argument("--overwrite-draft", action="store_true", help="이미 있는 정답표 초안을 덮어쓴다(검수 내용 손실 주의)")
    p.set_defaults(fn=cmd_prepare)
    r = sub.add_parser("run")
    r.add_argument("--input", type=Path, required=True)
    r.add_argument("--out-dir", type=Path, required=True)
    r.add_argument("--conditions", default="E0,E1")
    r.add_argument("--model", default="")
    r.add_argument("--max-calls", type=int, default=12, help="예상 호출 수가 이보다 많으면 실행하지 않는다")
    r.add_argument("--mock", action="store_true")
    r.add_argument("--dry-run", action="store_true", help="표본 수와 예상 호출 수만 출력")
    r.add_argument("--smoke", action="store_true", help="manifest 에 SMOKE_TEST 로 표시")
    r.set_defaults(fn=cmd_run)
    s = sub.add_parser("score")
    s.add_argument("--run-dir", type=Path, required=True)
    s.add_argument("--gold", type=Path, help="사람이 검수한 후보별 정답표(review_status=APPROVED 행만 사용)")
    s.add_argument("--price-in", type=float, help="입력 100만 토큰당 USD(지정할 때만 비용 계산)")
    s.add_argument("--price-out", type=float, help="출력 100만 토큰당 USD")
    s.add_argument("--out", type=Path)
    s.set_defaults(fn=cmd_score)
    args = ap.parse_args()
    args.fn(args)


if __name__ == "__main__":
    main()
