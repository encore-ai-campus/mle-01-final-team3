"""진단: 필수 근거를 법령 검색의 어느 단계에서 잃는지 기록한다 (운영 코드 변경 없음).

수집한 최초 검색 스냅샷의 요청을 같은 설정으로 다시 실행하면서, src.retrieval.search_evidence가 쓰는 단계 함수를
이 프로세스 안에서만 감싸 중간 결과를 남긴다. 최종 응답이 스냅샷과 SHA-256까지 같은지 확인해 감싸기가 결과를
바꾸지 않았음을 보장한다 (다르면 그 표본은 stageLossValid=false).

  uv run python -m scripts.diagnose_search_stage_loss \
      --run-dir data/data_evaluation/search_baseline/cp07_search126 \
      --answer data/data_evaluation/cp07_final/tasks/CP07_team_search_AI_VERIFIED/answer_key/search.jsonl

단계 (LEGAL_PROVISION, guarded_v8):
  pool        원 질의 fused 검색 상위 RERANK_DEPTH(100)  — 전체 법령 범위
  judgment    판정 행 집합 안에서 원 질의·가설 질의·예시 문구 RRF → 좁은 가설 머리 → R012 검사 후 목록
  r012        R012 조건 검사에서 빠진 후보
  ordered     pool → R012 → 적용 범위 우선 정렬(prioritize) 후 목록
  selected    판정 행 3칸 예약·topK 자르기·영양성분 예외 보존 후 최종 벡터 결과
  final       그래프 짝 조항까지 붙은 응답의 법령 결과

분류(필수 근거 하나마다, 처음 맞는 것):
  NOT_IN_INDEX          색인 청크에 없음
  FILTERED_SCOPE_DATE   색인에는 있으나 법령 범위·날짜 정책에서 제외
  FOUND                 최종 응답에 있음 (FOUND_BY_GRAPH: 그래프 짝 조항으로만 들어옴)
  R012_REJECTED         R012 조건 검사에서 제외
  CUT_AT_SELECTION      ordered 또는 judgment 목록에는 있으나 최종 5개(+예약)에서 잘림
  NOT_RETRIEVED         pool(상위 100)에도 judgment 목록에도 없음 (질의 불일치)
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path

from scripts.capture_initial_search import start_service
from src.retrieval.bm25_retriever import ROOT, candidate_indices, file_sha256
import src.retrieval.search_evidence as SE
from src.retrieval.search_snapshot import read_jsonl, sha256_json

_trace: dict = {}


def _ids(hits) -> list[str]:
    return [h.chunk_id for h in hits]


def instrument(service, bundle) -> None:
    """단계 함수를 감싼다. 원래 함수를 그대로 호출하고 입출력 ID만 _trace에 적는다."""
    retriever = bundle.retriever
    original_search = retriever.search

    def search(query, **options):
        hits = original_search(query, **options)
        if _trace.get("target") == "LEGAL_PROVISION" and options.get("allowed_chunk_ids") is None:
            _trace.setdefault("pool", _ids(hits))
        return hits

    retriever.search = search

    def wrap(name, record):
        fn = getattr(SE, name)

        def wrapped(*args, **kwargs):
            out = fn(*args, **kwargs)
            if _trace.get("target") == "LEGAL_PROVISION":
                record(args, kwargs, out)
            return out

        setattr(SE, name, wrapped)

    def on_r012(args, kwargs, out):
        if not out:
            _trace.setdefault("r012", []).append(args[0].chunk_id)

    wrap("r012_eligible", on_r012)
    wrap("prioritize", lambda a, k, out: _trace.__setitem__("ordered", _ids(out)))
    wrap("reserve_judgment_hits", lambda a, k, out: _trace.update(
        judgment=_ids(a[1]), reserveSelected=_ids(out[0]), reserved=list(out[1])))
    wrap("preserve_exception", lambda a, k, out: _trace.__setitem__("afterException", _ids(out)))

    original_target = service._search_target

    def search_target(bundle_, parsed, target, query):
        _trace["target"] = target
        out = original_target(bundle_, parsed, target, query)
        if target == "LEGAL_PROVISION":
            _trace["selected"] = _ids(out)
        _trace["target"] = None
        return out

    service._search_target = search_target


def classify(gold: str, trace: dict, final_ids: list[str], graph_ids: set[str], bundle, parsed) -> dict:
    cid = gold.split(":", 1)[1]
    r = bundle.retriever
    chunk = bundle.chunks.get(cid)
    pool, ordered = trace.get("pool", []), trace.get("ordered", [])
    judgment = trace.get("judgment", [])
    info = {"evidenceId": gold, "isJudgmentRow": cid in bundle.judgment_ids,
            "poolRank": pool.index(cid) + 1 if cid in pool else None,
            "orderedRank": ordered.index(cid) + 1 if cid in ordered else None,
            "judgmentRank": judgment.index(cid) + 1 if cid in judgment else None,
            "finalRank": final_ids.index(cid) + 1 if cid in final_ids else None}
    if chunk is None:
        stage = "NOT_IN_INDEX"
    elif not candidate_indices([chunk], r.statuses, SE._SCOPES["LEGAL_PROVISION"],
                               temporal_metadata=r.temporal_metadata, as_of_date=parsed.asOfDate,
                               date_policy=parsed.datePolicy, filters=parsed.filters):
        stage = "FILTERED_SCOPE_DATE"
    elif cid in final_ids:
        stage = "FOUND_BY_GRAPH" if cid in graph_ids and cid not in trace.get("selected", []) else "FOUND"
    elif cid in trace.get("r012", []):
        stage = "R012_REJECTED"
    elif cid in ordered or cid in judgment:
        stage = "CUT_AT_SELECTION"
    else:
        stage = "NOT_RETRIEVED"
    info["stage"] = stage
    return info


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--run-dir", type=Path, required=True, help="initial_search/ 를 가진 폴더")
    p.add_argument("--answer", type=Path, nargs="+", required=True,
                   help="정답 파일 (채점 전용). 검색셋 reference.required_evidence_ids 또는 판정셋 evidenceIds")
    p.add_argument("--env-file", type=Path, default=ROOT / ".env")
    a = p.parse_args(argv)

    snap_path = a.run_dir / "initial_search" / "initial_search.jsonl"
    snaps = read_jsonl(snap_path)
    manifest = json.loads((a.run_dir / "initial_search" / "manifest.json").read_text(encoding="utf-8"))
    answers = {}
    for path in a.answer:
        with path.open(encoding="utf-8") as fh:
            for r in map(json.loads, fh):
                if "reference" not in r:  # 판정 정답: 인용 근거 전체를 필수 근거로 본다
                    r = {**r, "reference": {"required_evidence_ids": r.get("evidenceIds") or []}}
                answers[r["id"]] = r
    index_version = manifest["search"]["resolvedIndexVersion"]
    service, _, _ = start_service(index_version, manifest["search"]["legalStrategy"], True, a.env_file)
    bundle = service._bundle(index_version)
    instrument(service, bundle)

    out_rows = []
    for snap in snaps:
        _trace.clear()
        response = service.search_evidence(snap["request"]).model_dump(mode="json")
        parsed = SE.SearchRequest.model_validate(snap["request"])
        law = [x for x in response["results"] if x["evidenceType"] == "LEGAL_PROVISION"]
        final_ids = [x["chunkId"] for x in law]
        graph_ids = {x["chunkId"] for x in law if x.get("supportingSources")}
        ref = answers[snap["sampleId"]]["reference"]
        out_rows.append({
            "id": snap["sampleId"], "split": snap.get("split"),
            "stageLossValid": sha256_json(response) == snap["responseSha256"],
            "required": [classify(g, _trace, final_ids, graph_ids, bundle, parsed)
                         for g in ref.get("required_evidence_ids", [])],
            "permitType": (ref.get("permit_basis") or {}).get("type"),
            "trace": {k: (v[:20] if isinstance(v, list) else v) for k, v in _trace.items() if k != "target"},
        })
    out = a.run_dir / "stage_loss.jsonl"
    with out.open("w", encoding="utf-8", newline="\n") as fh:
        for row in out_rows:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")
    (a.run_dir / "stage_loss_manifest.json").write_text(json.dumps({
        "artifact": "search_stage_loss_diagnosis",
        "notice": "진단용. 운영 코드는 바꾸지 않고 단계 함수만 이 프로세스에서 감쌌다. 정답은 분류에만 사용.",
        "createdAt": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "initialSearch": {"path": str(snap_path), "sha256": file_sha256(snap_path)},
        "answer": [{"path": str(path), "sha256": file_sha256(path)} for path in a.answer],
        "indexVersion": index_version, "rerankDepth": SE.RERANK_DEPTH, "judgmentSlots": SE.JUDGMENT_SLOTS,
        "rows": len(out_rows), "responsesIdentical": sum(r["stageLossValid"] for r in out_rows),
        "output": {out.name: file_sha256(out)},
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    print(out, len(out_rows), "identical", sum(r["stageLossValid"] for r in out_rows))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
