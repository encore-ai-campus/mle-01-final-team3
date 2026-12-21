"""Compare two citation-expansion rounds on saved advertising search results.

Capture the graph once per round, then pass --graph-in to replay the same edges.
No model, LLM, judge, or new initial search is called. Credentials come from the
environment; neither credentials nor graph server details are written to output.
"""
from __future__ import annotations

import argparse
import copy
import hashlib
import json
import os
import threading
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path

from src.retrieval.graph_expansion import GraphLink, REFERENCE_QUERY, graph_expander_from_env
from src.retrieval.search_evidence import EvidenceSearchService
from src.retrieval.search_snapshot import merge_supplementary, read_jsonl, response_json, supplementary_request
from src.supervisor.review_retry import hop_frontier, legal_chunk_ids


def checked_path(value: Path) -> Path:
    path = value.resolve()
    if any(part.lower() in {"test_only", "cp07_final_test_only"} for part in path.parts):
        raise ValueError("고정 Test 경로는 사용할 수 없습니다")
    return path


class SavedGraph:
    def __init__(self):
        self.origins = set()
        self.links = []

    def referenced_provisions(self, origins):
        if not set(origins) <= self.origins:
            raise ValueError("그래프 스냅샷에 출발 조항이 없습니다")
        wanted = set(origins)
        return [link for link in self.links if link.origin_chunk_id in wanted]

    def extend(self, origins, rows):
        self.origins.update(origins)
        self.links.extend(GraphLink(**row) for row in rows)
        self.links.sort(key=lambda link: (link.origin_chunk_id, link.chunk_id, link.code))


class MetadataOnlyEmbedder:
    """hop_items never embeds: fail if a future change tries to use this object."""
    def __init__(self, model):
        self.name, self.revision = model["name"], model["revision"]
        self.dim, self.max_seq_length = model["dim"], model["max_seq_length"]

    def encode_documents(self, documents):
        if documents:
            raise RuntimeError("확장 비교에서 임베딩 사용 불가")
        import numpy as np
        return np.empty((0, self.dim), dtype=np.float32)

    def __getattr__(self, name):
        raise RuntimeError(f"확장 비교에서 임베딩 사용 불가: {name}")


def fetch_links(expander, origins):
    if not origins:
        return []
    from neo4j import READ_ACCESS, Query

    driver = expander._factory()
    try:
        with driver.session(database=expander.database, default_access_mode=READ_ACCESS) as session:
            rows = [record.data() for record in session.run(Query(REFERENCE_QUERY, timeout=30), ids=sorted(origins))]
        return [asdict(GraphLink(row["origin"], row["chunk_id"], row["code"])) for row in rows]
    except Exception:
        raise RuntimeError("그래프 조회 실패: 비교를 중단합니다") from None
    finally:
        driver.close()


def apply_round(service, record, state, enabled):
    payload, expanded = state["payload"], state["expanded"]
    origins = hop_frontier(payload, expanded)
    if not origins:
        return {"origins": [], "added": []}
    request = supplementary_request(record["request"], payload, ["LEGAL_PROVISION"])
    present = [item["chunkId"] for item in payload["results"] if item.get("chunkId")]
    response = response_json(service.hop_items(request, origins, exclude=present, filter_hubs=enabled))
    if response["status"] == "FAILED":
        raise RuntimeError("3홉 확장 실패: 비교를 중단합니다")
    before = set(legal_chunk_ids(payload))
    state["payload"] = merge_supplementary(payload, response)
    state["expanded"].extend(origins)
    return {"origins": origins, "added": [cid for cid in legal_chunk_ids(state["payload"]) if cid not in before]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--index-root", type=Path, required=True)
    parser.add_argument("--chunk-path", type=Path, required=True)
    parser.add_argument("--source-root", type=Path, required=True)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--graph-out", type=Path, help="저장할 조회 결과 (기존 파일 덮어쓰지 않음)")
    mode.add_argument("--graph-in", type=Path, help="이전에 저장한 조회 결과로 오프라인 재생")
    parser.add_argument("--limit", type=int, help="시간 추정용 앞쪽 표본 수; 본 비교는 생략")
    args = parser.parse_args()
    for value in (args.input, args.output, args.index_root, args.chunk_path, args.source_root, args.graph_out, args.graph_in):
        if value is not None:
            checked_path(value)
    if args.output.exists() or (args.graph_out and args.graph_out.exists()):
        raise FileExistsError("출력 파일이 이미 있습니다")
    if args.limit is not None and not 1 <= args.limit <= 78:
        raise ValueError("limit은 1~78이어야 합니다")
    records = read_jsonl(args.input)
    if len(records) != 78 or len({r["sampleId"] for r in records}) != 78:
        raise ValueError("고유 표본 78건이 필요합니다")
    if any(r["response"]["status"] in ("FAILED", "PARTIAL") for r in records):
        raise ValueError("실패 또는 부분 실패한 최초 검색이 있습니다")
    versions = {r["response"]["indexVersion"] for r in records}
    if len(versions) != 1:
        raise ValueError("입력 색인 버전이 서로 다릅니다")
    version = next(iter(versions))
    dense_version = version.split("+", 1)[-1]
    manifest_path = args.index_root / dense_version / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    input_sha = hashlib.sha256(args.input.read_bytes()).hexdigest()
    manifest_sha = hashlib.sha256(manifest_path.read_bytes()).hexdigest()
    if manifest["index_version"] != dense_version:
        raise ValueError("색인 버전이 일치하지 않습니다")
    records = records[:args.limit] if args.limit else records
    os.environ["DENSE_VECTOR_BACKEND"] = "numpy"  # 이 프로세스에서만 로컬의 불변 스냅샷을 읽는다
    graph = SavedGraph()
    service = EvidenceSearchService(index_root=args.index_root, chunk_path=args.chunk_path,
                                    source_root=args.source_root, retriever="fused", graph=graph, use_examples=False)
    service._encoders[json.dumps(manifest["model"], sort_keys=True)] = (MetadataOnlyEmbedder(manifest["model"]), threading.RLock())
    service.initialize(dense_version)
    states = [{"off": {"payload": copy.deepcopy(r["response"]), "expanded": []},
               "on": {"payload": copy.deepcopy(r["response"]), "expanded": []}, "rounds": []} for r in records]
    snapshot = json.loads(args.graph_in.read_text(encoding="utf-8")) if args.graph_in else None
    if snapshot is not None and (snapshot.get("inputSha256") != input_sha
                                 or snapshot.get("indexManifestSha256") != manifest_sha):
        raise ValueError("그래프 스냅샷의 입력 또는 색인이 일치하지 않습니다")
    expander = graph_expander_from_env() if snapshot is None else None
    if snapshot is None and expander is None:
        raise RuntimeError("그래프 연결 설정이 없습니다")
    if snapshot is not None:
        graph.extend(snapshot["origins"], snapshot["links"])
    for round_number in (1, 2):
        origins = {cid for state in states for name in ("off", "on")
                   for cid in hop_frontier(state[name]["payload"], state[name]["expanded"])}
        missing = origins - graph.origins
        if missing:
            if snapshot is not None:
                raise ValueError("그래프 스냅샷에 필요한 출발 조항이 없습니다")
            graph.extend(missing, fetch_links(expander, missing))
        for record, state in zip(records, states):
            off = apply_round(service, record, state["off"], False)
            on = apply_round(service, record, state["on"], True)
            state["rounds"].append({"round": round_number, "off": off, "on": on,
                                    "removed": sorted(set(off["added"]) - set(on["added"])),
                                    "added": sorted(set(on["added"]) - set(off["added"]))})
    result = {"inputSha256": input_sha, "indexVersion": version, "indexManifestSha256": manifest_sha,
              "scriptSha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
              "createdAt": datetime.now(timezone.utc).isoformat(), "cases": len(records),
              "partial": args.limit is not None,
              "rows": [{"id": r["sampleId"], "rounds": s["rounds"]} for r, s in zip(records, states)]}
    if args.graph_out:
        args.graph_out.parent.mkdir(parents=True, exist_ok=True)
        args.graph_out.write_text(json.dumps({"inputSha256": input_sha, "indexManifestSha256": manifest_sha,
                                             "origins": sorted(graph.origins), "links": [asdict(x) for x in graph.links]},
                                             ensure_ascii=False, indent=2), encoding="utf-8")
    snapshot_path = args.graph_out or args.graph_in
    result["graphSnapshotSha256"] = hashlib.sha256(snapshot_path.read_bytes()).hexdigest()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    for number in (0, 1):
        rounds = [row["rounds"][number] for row in result["rows"]]
        print(f"{number + 1}회차: off={sum(len(r['off']['added']) for r in rounds)} "
              f"on={sum(len(r['on']['added']) for r in rounds)} "
              f"변경={sum(r['off']['added'] != r['on']['added'] for r in rounds)}")


if __name__ == "__main__":
    main()
