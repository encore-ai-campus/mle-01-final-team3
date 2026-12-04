"""지식 추출 품질 검증: 정답 대비 정밀도·재현율 + 환각·중복·방향·출처 추적 지표.

입력
  --sample   표본 청크(JSONL)                     기본 data/data_evaluation/extraction_eval/sample_chunks.jsonl
  --results  파이프라인 추출 결과(JSONL)            기본 …/extraction_results.jsonl
  --gold     정답(공통 라벨링 기준 §4 형식)          기본 data/data_extraction/extraction_gold_v1.jsonl (검수 승인본)
             검수 전 후보는 data/data_evaluation/extraction_candidates_v1.jsonl. reviewStatus=HOLD 는 기준 v1 §2-4 에 따라
             점수 분모에서 뺀다.
출력
  …/quality_report.json  (경로별·전체 수치, 오류 목록)

지표 정의
- 개체 일치: (entityType, 정규화 mention). 예측 mention 이 정답의 text 또는 normalizedText 와 같으면 일치.
  사례 청크 자체인 Case(spanSource=SOURCE_REF)는 유형만 맞으면 일치.
- 관계 일치: (주어 타입, 주어 mention, 술어, 목적어 타입, 목적어 mention) 모두 일치.
- 정규화: 공백·따옴표·가운뎃점(ㆍ/·)·「」 제거.
- 정밀도 = 정답과 일치한 예측 / 예측, 재현율 = 맞힌 정답 / 정답(누락 = 1 - 재현율).
- 환각(근거 불일치): 근거 quote(정규화)가 원문 청크(정규화)에 없는 개체·관계 비율. 구조화 레코드는 필드값 인용이라
  원문 JSON 문자열에서 찾는다.
- 중복: 한 청크 결과 안에서 같은 (타입, mention) 개체 / 같은 관계가 두 번 이상 나온 비율.
- 방향 위반: 온톨로지 v1.1 §5 RELATION_ENDPOINTS 와 다른 (주어 타입, 술어, 목적어 타입).
- 출처 추적: 근거마다 document_id·chunk_id 가 표본 청크로 되찾아지고 quote 가 그 원문에 있는가,
  법령·고시 문서면 law_name·effective_from 이 채워졌는가.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.data_extraction import common as C  # noqa: E402
from src.data_extraction import source_meta as SM  # noqa: E402

EVAL_DIR = ROOT / "data" / "data_evaluation" / "extraction_eval"
_NORM_RE = re.compile(r"[\s'\"‘’“”「」`]+")


def norm(text: str | None) -> str:
    return _NORM_RE.sub("", (text or "")).replace("ㆍ", "·").replace("･", "·")


def load_jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def _alts(mention: str) -> set[str]:
    return {norm(m) for m in mention.split("|")}


def match_entities(pred: list[tuple[str, str]], gold: list[list[str]]):
    """그리디 1:1 매칭. 반환 (일치 예측 인덱스, 일치 정답 인덱스)."""
    used_gold, hit_pred = set(), set()
    for i, (ptype, pm) in enumerate(pred):
        for j, (gtype, gm) in enumerate(gold):
            if j in used_gold or ptype != gtype:
                continue
            if gm == "*" or norm(pm) in _alts(gm):
                used_gold.add(j)
                hit_pred.add(i)
                break
    return hit_pred, used_gold


def match_relations(pred: list[tuple], gold: list[list[str]]):
    used_gold, hit_pred = set(), set()
    for i, (st, sm, p, ot, om) in enumerate(pred):
        for j, (gst, gsm, gp, got, gom) in enumerate(gold):
            if j in used_gold or (st, p, ot) != (gst, gp, got):
                continue
            if (gsm == "*" or norm(sm) in _alts(gsm)) and (gom == "*" or norm(om) in _alts(gom)):
                used_gold.add(j)
                hit_pred.add(i)
                break
    return hit_pred, used_gold


def prf(tp: int, n_pred: int, n_gold: int) -> dict:
    p = tp / n_pred if n_pred else None
    r = tp / n_gold if n_gold else None
    f = 2 * p * r / (p + r) if p and r else (0.0 if p is not None and r is not None else None)
    return {"tp": tp, "pred": n_pred, "gold": n_gold,
            "precision": round(p, 3) if p is not None else None,
            "recall": round(r, 3) if r is not None else None,
            "f1": round(f, 3) if f is not None else None}


def evaluate(sample_path: Path, results_path: Path, gold_path: Path) -> dict:
    chunks = {c["chunk_id"]: c for c in load_jsonl(sample_path)}
    results = {r["source"]["chunk_id"]: r for r in load_jsonl(results_path)}
    gold, held = {}, []
    for rec in load_jsonl(gold_path):
        if rec["reviewStatus"] == "HOLD":
            held.append(rec["id"])
            continue
        ents = rec["entities"]
        alt = {e["mentionId"]: ("*" if e["entityType"] == "Case" and e["spanSource"] == "SOURCE_REF"
                                else f"{e['text']}|{e['normalizedText']}") for e in ents}
        etype = {e["mentionId"]: e["entityType"] for e in ents}
        gold[rec["sourceRef"]["chunkId"]] = {
            "id": rec["id"], "route": rec["route"], "status": rec["reviewStatus"],
            "entities": [[e["entityType"], alt[e["mentionId"]]] for e in ents],
            "relationships": [[etype[r["subjectMentionId"]], alt[r["subjectMentionId"]], r["predicate"],
                               etype[r["objectMentionId"]], alt[r["objectMentionId"]]] for r in rec["relationships"]],
        }
    statuses = Counter(g["status"] for g in gold.values())

    agg = defaultdict(Counter)       # route → 카운터
    errors = []
    for cid, g in gold.items():
        route = g["route"]
        rec = results.get(cid, {"entities": [], "relationships": [], "source": {}})
        text_norm = norm(chunks[cid].get("text"))
        ents = rec["entities"]
        by_id = {e["entity_id"]: e for e in ents}
        pred_e = [(e["entity_type"], e["mention"] or "") for e in ents]
        pred_r = [(by_id[r["subject_id"]]["entity_type"], by_id[r["subject_id"]]["mention"] or "", r["predicate"],
                   by_id[r["object_id"]]["entity_type"], by_id[r["object_id"]]["mention"] or "")
                  for r in rec["relationships"] if r["subject_id"] in by_id and r["object_id"] in by_id]
        hit_e, got_e = match_entities(pred_e, g["entities"])
        hit_r, got_r = match_relations(pred_r, g["relationships"])
        c = agg[route]
        c["ent_tp"] += len(hit_e); c["ent_pred"] += len(pred_e); c["ent_gold"] += len(g["entities"])
        c["rel_tp"] += len(hit_r); c["rel_pred"] += len(pred_r); c["rel_gold"] += len(g["relationships"])
        c["chunks"] += 1
        for i, pe in enumerate(pred_e):
            if i not in hit_e:
                errors.append({"chunk_id": cid, "route": route, "kind": "entity_false_positive", "item": list(pe)})
        for j, ge in enumerate(g["entities"]):
            if j not in got_e:
                errors.append({"chunk_id": cid, "route": route, "kind": "entity_missed", "item": ge})
        for i, pr in enumerate(pred_r):
            if i not in hit_r:
                errors.append({"chunk_id": cid, "route": route, "kind": "relation_false_positive", "item": list(pr)})
        for j, gr in enumerate(g["relationships"]):
            if j not in got_r:
                errors.append({"chunk_id": cid, "route": route, "kind": "relation_missed", "item": gr})

        # 환각(근거 불일치)·중복·방향
        for item, kind in [(e, "entity") for e in ents] + [(r, "relation") for r in rec["relationships"]]:
            quotes = [ev.get("quote") for ev in item.get("evidence", []) if ev.get("quote")]
            c[f"{kind}_with_quote"] += 1 if quotes else 0
            if quotes and not any(norm(q)[:40] in text_norm for q in quotes):
                c[f"{kind}_quote_not_in_source"] += 1
                errors.append({"chunk_id": cid, "route": route, "kind": f"{kind}_quote_not_in_source",
                               "item": (item.get("mention") or item.get("predicate")), "quote": quotes[0][:120]})
        dup_e = Counter((t, norm(m)) for t, m in pred_e)
        c["entity_duplicates"] += sum(n - 1 for n in dup_e.values() if n > 1)
        dup_r = Counter((st, norm(sm), p, ot, norm(om)) for st, sm, p, ot, om in pred_r)
        c["relation_duplicates"] += sum(n - 1 for n in dup_r.values() if n > 1)
        for st, _, p, ot, _ in pred_r:
            if not C.endpoint_ok(p, st, ot):
                c["direction_violations"] += 1

        # 출처 추적
        meta = SM.for_document(chunks[cid]["document_id"])
        for item in ents + rec["relationships"]:
            for ev in item.get("evidence", []):
                src = ev.get("source") or {}
                c["evidence_total"] += 1
                ok_chunk = src.get("chunk_id") in chunks and src.get("document_id") == chunks.get(src.get("chunk_id"), {}).get("document_id")
                ok_quote = bool(ev.get("quote")) and norm(ev["quote"])[:40] in norm(chunks.get(src.get("chunk_id"), {}).get("text"))
                c["evidence_chunk_resolved"] += ok_chunk
                c["evidence_quote_in_chunk"] += ok_quote
                if meta.get("law_name"):
                    c["evidence_legal"] += 1
                    c["evidence_legal_with_law_name"] += bool(src.get("law_name"))
                    c["evidence_legal_with_effective_from"] += bool(src.get("effective_from"))

    def summarize(c: Counter) -> dict:
        ent_items = c["entity_with_quote"] or 1
        rel_items = c["relation_with_quote"] or 1
        return {
            "chunks": c["chunks"],
            "entity": prf(c["ent_tp"], c["ent_pred"], c["ent_gold"]),
            "relation": prf(c["rel_tp"], c["rel_pred"], c["rel_gold"]),
            "hallucination": {"entity_quote_not_in_source": c["entity_quote_not_in_source"],
                              "entity_rate": round(c["entity_quote_not_in_source"] / ent_items, 3),
                              "relation_quote_not_in_source": c["relation_quote_not_in_source"],
                              "relation_rate": round(c["relation_quote_not_in_source"] / rel_items, 3)},
            "duplicates": {"entity": c["entity_duplicates"], "relation": c["relation_duplicates"]},
            "direction_violations": c["direction_violations"],
            "traceability": {
                "evidence_total": c["evidence_total"],
                "chunk_resolved_rate": round(c["evidence_chunk_resolved"] / c["evidence_total"], 3) if c["evidence_total"] else None,
                "quote_in_chunk_rate": round(c["evidence_quote_in_chunk"] / c["evidence_total"], 3) if c["evidence_total"] else None,
                "legal_evidence": c["evidence_legal"],
                "legal_with_law_name_rate": round(c["evidence_legal_with_law_name"] / c["evidence_legal"], 3) if c["evidence_legal"] else None,
                "legal_with_effective_from_rate": round(c["evidence_legal_with_effective_from"] / c["evidence_legal"], 3) if c["evidence_legal"] else None,
            },
        }

    total = Counter()
    for c in agg.values():
        total.update(c)
    return {
        "gold_file": _display_path(gold_path),
        "gold_scored_by_status": dict(statuses),
        "gold_hold_excluded": held,
        "by_route": {route: summarize(c) for route, c in sorted(agg.items())},
        "overall": summarize(total),
        "errors": errors,
    }


def _display_path(path: Path) -> str:
    """저장소 안 경로는 저장소 기준 상대경로로, 밖이면 절대경로로 보여 준다(상대 --gold 입력도 허용)."""
    resolved = path.resolve()
    try:
        return str(resolved.relative_to(ROOT))
    except ValueError:
        return str(resolved)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--sample", type=Path, default=EVAL_DIR / "sample_chunks.jsonl")
    ap.add_argument("--results", type=Path, default=EVAL_DIR / "extraction_results.jsonl")
    ap.add_argument("--gold", type=Path, default=ROOT / "data" / "data_extraction" / "extraction_gold_v1.jsonl")
    ap.add_argument("--out", type=Path, default=EVAL_DIR / "quality_report.json")
    args = ap.parse_args()
    report = evaluate(args.sample, args.results, args.gold)
    args.out.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    view = {k: v for k, v in report.items() if k != "errors"}
    view["error_counts"] = Counter(e["kind"] for e in report["errors"])
    print(json.dumps(view, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
