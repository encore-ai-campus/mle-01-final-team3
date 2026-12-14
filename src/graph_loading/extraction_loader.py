"""추출 결과 JSONL 전체를 Neo4j 에 적재한다(전수 적재 로더). 기본 대상은 로컬 Neo4j.

입력: 추출 파이프라인(src.data_extraction.pipeline)이 낸 extraction_result JSONL 파일들.
적재 규칙(스키마 설계서 v1.2)
- 개체 → 라벨·키
  | entity_type | 라벨 | 키 |
  | LegalProvision | LegalProvision | provision_id (= document_id:chunk_id) |
  | LegalDocument | LegalDocument | source_id (= document_id) |
  | ViolationType | ViolationType | code + rule_version |
  | Company / Product | 같음 | company_id / product_id (= 전역 entity_id, 인허가번호·보고번호는 license_no·report_no) |
  | Ingredient (공식 번호 있음) | Ingredient | ingredient_id |
  | Ingredient (출처 단위 키 + 같은 레코드에서 Product-CONTAINS 의 목적어 = 제품 원재료 한 줄) | ProductIngredient | ingredient_occurrence_id |
  | Ingredient (출처 단위 키, 제품 행 아님: 식품원료 목록 등) | Ingredient | ingredient_id |
  | FunctionalClaim / AdvertisementClaim | 같음 | claim_id |
  | AllowedPhrase | AllowedPhrase | phrase_id |
  | Advertisement | Advertisement | advertisement_id |
  | EnforcementAction / Case | 같음 | enforcement_id / case_id |
  ReviewRun·ReviewDecision·LegalReview·FollowUpTask 는 백엔드 원장 소유라 적재하지 않는다(건수만 보고).
- 관계 → 같은 이름의 관계. 방향·타입은 src.data_extraction.common.RELATION_ENDPOINTS(온톨로지 v1.1 §5)와
  맞아야 하며 다르면 적재하지 않고 wrong_direction:<술어> 로 센다. 상태 매핑: source_confirmed·human_confirmed → CONFIRMED,
  system_candidate → CANDIDATE, unresolved → UNVERIFIED(도메인 관계는 만들지 않고 Evidence 에만 남긴다).
- 근거(--evidence): 관계마다 Evidence 노드와 (주어)-[:ASSERTS]->(Evidence)-[:OBJECT]->(목적어),
  (Evidence)-[:CITES]->(Chunk). `text` 는 원문 문장 근거(direct_text 등)만, `none` 은 만들지 않음
  (구조화 필드 매핑 수백만 건에는 text 권장 — 관계의 source_chunk_id 로 출처는 남는다).
- 출처: 레코드의 원문 청크를 Chunk 로, 문서를 Document 로(제목·판은 document_registry.csv), Document-[:HAS_CHUNK]->Chunk.
- 모두 MERGE 라 다시 실행해도 같다. 입력을 두 번 읽는다(1차 노드, 2차 관계) — 관계가 참조할 노드가 먼저 있도록.

사용:
  python -m src.graph_loading.extraction_loader --input out1.jsonl out2.jsonl --dry-run
  python -m src.graph_loading.extraction_loader --input out*.jsonl                  # 로컬 Neo4j(NEO4J_LOCAL_*)
  python -m src.graph_loading.extraction_loader --input … --target aura --confirm-aura   # 팀 Aura(범위 확정 후에만)
  python -m src.graph_loading.extraction_loader --input … --map-ingredients [--mapping-only] --database kgeval
      # 제품 원재료 → 표준 원료 REFERS_TO(결함 D6, src/graph_loading/ingredient_mapping.py)
"""
from __future__ import annotations

import argparse
import csv
import glob
import json
import os
import sys
import time
from collections import Counter, defaultdict
from contextlib import nullcontext
from functools import lru_cache
from pathlib import Path
from typing import Iterable, Iterator

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from src.data_extraction.common import endpoint_ok  # noqa: E402

LOAD_SOURCE = "extraction_loader"
QUOTE_MAX = 1000
BACKEND_OWNED = frozenset({"ReviewRun", "ReviewDecision", "LegalReview", "FollowUpTask"})
STATUS_MAP = {"source_confirmed": "CONFIRMED", "human_confirmed": "CONFIRMED",
              "system_candidate": "CANDIDATE", "unresolved": "UNVERIFIED"}
TEXT_EVIDENCE_TYPES = frozenset({"direct_text", "retrieval_result", "model_inference", "curated_mapping"})

# 라벨 → 키 속성(순서 = MERGE 키)
LABEL_KEYS: dict[str, tuple[str, ...]] = {
    "LegalProvision": ("provision_id",), "LegalDocument": ("source_id",),
    "ViolationType": ("code", "rule_version"), "Company": ("company_id",), "Product": ("product_id",),
    "Ingredient": ("ingredient_id",), "ProductIngredient": ("ingredient_occurrence_id",),
    "FunctionalClaim": ("claim_id",), "AdvertisementClaim": ("claim_id",), "AllowedPhrase": ("phrase_id",),
    "Advertisement": ("advertisement_id",), "EnforcementAction": ("enforcement_id",), "Case": ("case_id",),
    "Evidence": ("evidence_id",), "Chunk": ("chunk_id",), "Document": ("document_id",),
}


# ---------------------------------------------------------------- 매핑(순수 함수)
@lru_cache(maxsize=1)
def _rule_version() -> str:
    from src.data_extraction import legal_parser as L
    return L.violation_rule_version()


@lru_cache(maxsize=1)
def _registry() -> dict[str, dict]:
    path = ROOT / "data" / "document_registry.csv"
    with path.open(encoding="utf-8-sig", newline="") as fh:
        return {r["document_id"]: r for r in csv.DictReader(fh)}


def _source_meta(src: dict) -> dict:
    """출처 추적 속성: 법령명·고시번호·시행일(+근거). 추출 source 에 없으면 출처 메타 표에서 채운다."""
    from src.data_extraction import source_meta as SM
    meta = SM.for_document(src.get("document_id") or "") if "law_name" not in src else src
    return {k: meta.get(k) for k in ("law_name", "notice_no", "effective_from", "effective_from_basis")}


def node_label(entity: dict, product_row: bool = False) -> str | None:
    """product_row: 이 개체가 같은 레코드에서 Product -CONTAINS-> 의 목적어인가(제품 원재료 한 줄)."""
    etype = entity["entity_type"]
    if etype in BACKEND_OWNED:
        return None
    # 제품 원재료 행(같은 레코드에서 Product -CONTAINS-> 의 목적어)은 인정번호 유무와 관계없이 교차 노드다
    # (팀 결정 2026-12-02, 결함 D8). 표준 원료와의 연결은 REFERS_TO 가 맡는다. 식품원료 마스터처럼
    # 제품 행이 아닌 원료 자체는 Ingredient 다.
    if etype == "Ingredient" and product_row:
        return "ProductIngredient"
    return etype if etype in LABEL_KEYS else None


def node_key(entity: dict, label: str) -> dict | None:
    attrs = entity.get("attributes") or {}
    eid, official = entity["entity_id"], entity.get("official_id")
    if label == "LegalProvision":
        value = attrs.get("provision_id") or official
        return {"provision_id": value} if value else None
    if label == "LegalDocument":
        value = official or attrs.get("document_id")
        return {"source_id": value} if value else None
    if label == "ViolationType":
        return {"code": official, "rule_version": attrs.get("rule_version") or _rule_version()} if official else None
    if label == "Advertisement":
        return {"advertisement_id": official or eid}
    return {LABEL_KEYS[label][0]: eid}


def _scalar(value):
    return value if value is None or isinstance(value, (str, int, float, bool)) else json.dumps(value, ensure_ascii=False)


def node_props(entity: dict, label: str, source: dict) -> dict:
    props = {k: _scalar(v) for k, v in (entity.get("attributes") or {}).items()}
    props.update(entity_id=entity["entity_id"], name=entity.get("mention"),
                 normalized_value=entity.get("normalized_value"), official_id=entity.get("official_id"),
                 extraction_status=entity.get("extraction_status"), review_status=entity.get("review_status"),
                 source_chunk_id=source.get("chunk_id"), source_document_id=source.get("document_id"),
                 load_source=LOAD_SOURCE)
    if label == "Company":
        props["license_no"] = entity.get("official_id")
    elif label == "Product":
        props["report_no"] = entity.get("official_id")
    elif label in ("AdvertisementClaim", "FunctionalClaim"):
        props["text"] = entity.get("mention")
    elif label == "LegalProvision":
        # 조항의 출처는 인용한 청크가 아니라 조항 자신의 청크다(provision_id = 조항 청크 ID).
        # GraphRAG 짝 조항 확장이 이 값으로 검색 결과 청크를 찾는다.
        pid = props.get("provision_id") or entity.get("official_id")
        if pid:
            props["source_chunk_id"] = pid
            props["source_document_id"] = props.get("document_id") or pid.split(":")[0]
    return props


def is_own_source(label: str, key: dict, source: dict) -> bool:
    """이 레코드가 노드 자신의 원문인가. 아니면(다른 청크가 인용한 조항) 이미 있는 노드의 속성을 덮어쓰지 않는다.

    ViolationType 의 주인은 위반 유형 시드(scripts/load_violation_type_seed_to_neo4j.py)다. 추출 레코드는
    코드를 인용할 뿐이므로 노드를 처음 만들 때만 속성을 쓴다. 그렇지 않으면 시드의 이름이 코드 문자열로,
    출처가 인용한 처분·사례 청크로 바뀐다.
    """
    if label == "LegalProvision":
        return key.get("provision_id") == source.get("chunk_id")
    if label == "LegalDocument":
        return key.get("source_id") == source.get("document_id")
    if label == "ViolationType":
        return False
    return True


def _first_quote(evidence: list[dict]) -> str | None:
    for ev in evidence or []:
        if ev.get("quote"):
            return str(ev["quote"])[:QUOTE_MAX]
    return None


def record_rows(record: dict, evidence_mode: str = "all", include: set | None = None,
                exclude: set | None = None, reject=None,
                exclude_entity_ids: set | None = None) -> tuple[list[dict], list[dict], Counter]:
    """레코드 하나 → (노드 행, 관계 행, 통계). 행은 {"label"/"type", "key", "props"} 형태."""
    stats = Counter()
    src = record.get("source") or {}
    def reject_item(reason: str, item: dict, kind: str) -> None:
        if reject is not None:
            reject({"record_id": record.get("extraction_id"), "chunk_id": src.get("chunk_id"),
                    "document_id": src.get("document_id"), "reason": reason,
                    "item_type": kind, "item_id": item.get("entity_id" if kind == "entity" else "relationship_id"),
                    "raw_value": item})
    nodes, rels = [], []
    ents: dict[str, tuple[str, dict]] = {}
    ent_types: dict[str, str] = {}
    product_rows = {r["object_id"] for r in record.get("relationships", []) if r["predicate"] == "CONTAINS"}
    for e in record.get("entities", []):
        if exclude_entity_ids and e["entity_id"] in exclude_entity_ids:
            stats["excluded_entity"] += 1
            continue
        label = node_label(e, e["entity_id"] in product_rows)
        if label is None:
            stats["skipped_entity:" + e["entity_type"]] += 1
            reject_item("skipped_entity", e, "entity")
            continue
        if (include and label not in include) or (exclude and label in exclude):
            stats["filtered_entity:" + label] += 1
            continue
        key = node_key(e, label)
        if label == "ProductIngredient" and (e.get("attributes") or {}).get("identity_scope") != "source_local":
            # 전역 키(예: ingredient:인정:2023-40)를 그대로 쓰면 다른 제품의 원재료 행이 한 노드로 합쳐진다
            key = {"ingredient_occurrence_id": f"{e['entity_id']}@{src.get('chunk_id')}"}
        if not key or any(v in (None, "") for v in key.values()):
            stats["missing_key:" + label] += 1
            reject_item("missing_key", e, "entity")
            continue
        ents[e["entity_id"]] = (label, key)
        ent_types[e["entity_id"]] = e["entity_type"]
        nodes.append({"label": label, "key": key, "props": node_props(e, label, src),
                      "own": is_own_source(label, key, src)})
    chunk_id, doc_id = src.get("chunk_id"), src.get("document_id")
    if chunk_id and doc_id:
        reg = _registry().get(doc_id, {})
        nodes.append({"label": "Document", "key": {"document_id": doc_id},
                      "props": {"title": reg.get("title"), "version": reg.get("version") or None,
                                "source_path": reg.get("source_path") or src.get("source_path"),
                                "load_source": LOAD_SOURCE}})
        nodes.append({"label": "Chunk", "key": {"chunk_id": chunk_id},
                      "props": {"document_id": doc_id, "chunk_type": src.get("chunk_type"),
                                "source_span": src.get("source_span"), "source_page": src.get("source_page"),
                                **_source_meta(src), "load_source": LOAD_SOURCE}})
        rels.append({"type": "HAS_CHUNK", "from": ("Document", {"document_id": doc_id}),
                     "to": ("Chunk", {"chunk_id": chunk_id}), "props": {"load_source": LOAD_SOURCE}})
    for r in record.get("relationships", []):
        if exclude_entity_ids and (r["subject_id"] in exclude_entity_ids
                                   or r["object_id"] in exclude_entity_ids):
            stats["excluded_candidate_relationship"] += 1
            continue
        s, o = ents.get(r["subject_id"]), ents.get(r["object_id"])
        if not s or not o:
            stats["dangling_relationship"] += 1
            reject_item("dangling_relationship", r, "relationship")
            continue
        if not endpoint_ok(r["predicate"], ent_types[r["subject_id"]], ent_types[r["object_id"]]):
            stats["wrong_direction:" + r["predicate"]] += 1  # 온톨로지 v1.1 §5 방향·타입과 다름 → 적재 안 함
            reject_item("wrong_direction", r, "relationship")
            continue
        status = STATUS_MAP.get(r["relationship_status"], "UNVERIFIED")
        ev_id = f"ev:{r['relationship_id']}"
        evid_list = r.get("evidence") or []
        ev_source = (evid_list[0].get("source") if evid_list else None) or src
        rel_props = {"relationship_id": r["relationship_id"], "status": status,
                     "relationship_status": r["relationship_status"], "evidence_type": r.get("evidence_type"),
                     "extraction_method": r.get("extraction_method"), "review_status": r.get("review_status"),
                     "confidence": _scalar(r.get("confidence")), "source_chunk_id": ev_source.get("chunk_id"),
                     "load_source": LOAD_SOURCE}
        want_evidence = evidence_mode == "all" or (evidence_mode == "text"
                                                    and r.get("evidence_type") in TEXT_EVIDENCE_TYPES)
        if want_evidence or status == "UNVERIFIED":
            rel_props["evidence_id"] = ev_id
            nodes.append({"label": "Evidence", "key": {"evidence_id": ev_id},
                          "props": {"predicate": r["predicate"], "quote": _first_quote(evid_list),
                                    "source_chunk_id": ev_source.get("chunk_id"),
                                    "evidence_type": r.get("evidence_type"), "verification_status": status,
                                    "extraction_method": r.get("extraction_method"),
                                    "source_span": ev_source.get("source_span"), **_source_meta(ev_source),
                                    "load_source": LOAD_SOURCE}})
            rels.append({"type": "ASSERTS", "from": s, "to": ("Evidence", {"evidence_id": ev_id}),
                         "props": {"evidence_id": ev_id, "predicate": r["predicate"], "load_source": LOAD_SOURCE}})
            rels.append({"type": "OBJECT", "from": ("Evidence", {"evidence_id": ev_id}), "to": o,
                         "props": {"load_source": LOAD_SOURCE}})
            if ev_source.get("chunk_id"):
                rels.append({"type": "CITES", "from": ("Evidence", {"evidence_id": ev_id}),
                             "to": ("Chunk", {"chunk_id": ev_source["chunk_id"]}),
                             "props": {"source_chunk_id": ev_source["chunk_id"], "load_source": LOAD_SOURCE}})
        if status == "UNVERIFIED":
            stats["unverified_kept_as_evidence"] += 1
            continue
        rels.append({"type": r["predicate"], "from": s, "to": o, "props": rel_props})
    return nodes, rels, stats


# ---------------------------------------------------------------- Cypher
def _key_match(var: str, label: str, key_param: str) -> str:
    keys = LABEL_KEYS[label]
    return f"({var}:{label} {{" + ", ".join(f"{k}: {key_param}.{k}" for k in keys) + "})"


def node_query(label: str) -> str:
    # 인용으로만 들어온 행(own=false)은 노드를 처음 만들 때만 속성을 쓰고, 이미 있으면 건드리지 않는다.
    # 그래야 적재 순서와 관계없이 조항 자신의 원문 속성이 남는다.
    return (f"UNWIND $rows AS row\nMERGE {_key_match('n', label, 'row.key')}\n"
            "ON CREATE SET n += row.props\n"
            "FOREACH (_ IN CASE WHEN coalesce(row.own, true) THEN [1] ELSE [] END | SET n += row.props)\n"
            "RETURN count(*) AS c")


def rel_query(rtype: str, from_label: str, to_label: str) -> str:
    # 끝점은 1차에서 만들었으므로 MATCH. 없으면(필터로 빠진 라벨 등) 조용히 건너뛴다
    return (f"UNWIND $rows AS row\nMATCH {_key_match('a', from_label, 'row.from')}\n"
            f"MATCH {_key_match('b', to_label, 'row.to')}\n"
            f"MERGE (a)-[r:{rtype}]->(b)\nSET r += row.props\nRETURN count(*) AS c")


def schema_statements() -> list[str]:
    out = []
    for label, keys in LABEL_KEYS.items():
        if len(keys) == 1:
            out.append(f"CREATE CONSTRAINT {label.lower()}_{keys[0]}_unique IF NOT EXISTS "
                       f"FOR (n:{label}) REQUIRE n.{keys[0]} IS UNIQUE")
        else:   # 복합 유일성 제약은 Community에서도 사용 가능하다
            out.append(f"CREATE CONSTRAINT {label.lower()}_{'_'.join(keys)}_unique IF NOT EXISTS "
                       f"FOR (n:{label}) REQUIRE ({', '.join('n.' + k for k in keys)}) IS UNIQUE")
    return out


# ---------------------------------------------------------------- 실행
def _record_error(record) -> str | None:
    if not isinstance(record, dict):
        return "record must be an object"
    if not isinstance(record.get("source"), dict):
        return "source must be an object"
    if any(not isinstance(record["source"].get(field), str) or
           not record["source"][field].strip() for field in ("document_id", "chunk_id")):
        return "source must include document_id and chunk_id"
    for name, fields in (("entities", ("entity_id", "entity_type")),
                         ("relationships", ("relationship_id", "subject_id", "predicate",
                                             "object_id", "relationship_status"))):
        items = record.get(name)
        if not isinstance(items, list):
            return f"{name} must be an array"
        for index, item in enumerate(items):
            if not isinstance(item, dict) or any(not isinstance(item.get(field), str) or
                                                 not item[field].strip() for field in fields):
                return f"{name}[{index}] has a missing or invalid identifier"
            if name == "entities" and not isinstance(item.get("attributes", {}), dict):
                return f"{name}[{index}].attributes must be an object"
            if name == "relationships":
                evidence = item.get("evidence", [])
                if not isinstance(evidence, list) or any(not isinstance(ev, dict) for ev in evidence):
                    return f"{name}[{index}].evidence must be an array of objects"
                if any(ev.get("source") is not None and not isinstance(ev["source"], dict)
                       for ev in evidence):
                    return f"{name}[{index}].evidence source must be an object"
    return None


def iter_records(paths: Iterable[Path], *, reject=None, invalid: Counter | None = None,
                 skip_invalid: bool = False) -> Iterator[dict]:
    for path in paths:
        with Path(path).open(encoding="utf-8") as fh:
            for line_number, line in enumerate(fh, 1):
                if not line.strip():
                    continue
                try:
                    record = json.loads(line)
                except json.JSONDecodeError as exc:
                    reason, error, record = "invalid_json", str(exc), None
                else:
                    error = _record_error(record)
                    reason = "invalid_record" if error else None
                if reason:
                    if invalid is not None:
                        invalid[reason] += 1
                    if reject is not None:
                        reject({"reason": reason, "path": str(path), "line": line_number,
                                "error": error, "raw_value": line.rstrip("\r\n")})
                    elif not skip_invalid:
                        raise ValueError(f"{path}:{line_number}: {reason}: {error}")
                    continue
                yield record


class Loader:
    """행을 묶음(batch)으로 모아 쓴다. session=None 이면 건수만 센다(dry-run)."""

    def __init__(self, session=None, batch_size: int = 1000, reject=None):
        self.session, self.batch_size = session, batch_size
        self.reject = reject
        self.buffers: dict[tuple, list] = defaultdict(list)
        self.written = Counter()
        self.write_failed = Counter()
        self.db_unmatched = Counter()
        self.seen_nodes: dict[str, set] = defaultdict(set)

    # 레코드마다 반복되는 문서 노드는 처음 한 번만 쓴다(속성이 레지스트리에서 오므로 매번 같다)
    WRITE_ONCE = frozenset({"Document"})

    def add_node(self, row: dict, origin: dict | None = None) -> None:
        key = tuple(sorted(row["key"].items()))
        seen = self.seen_nodes[row["label"]]
        if row["label"] in self.WRITE_ONCE and key in seen:
            return
        seen.add(key)
        self._push(("node", row["label"]), {"key": row["key"], "props": row["props"], "own": row.get("own", True)}, origin)

    def add_rel(self, row: dict, origin: dict | None = None) -> None:
        group = ("rel", row["type"], row["from"][0], row["to"][0])
        self._push(group, {"from": row["from"][1], "to": row["to"][1], "props": row["props"]}, origin)

    def _push(self, group, item, origin=None) -> None:
        buf = self.buffers[group]
        buf.append((item, origin))
        if len(buf) >= self.batch_size:
            self._flush(group)

    def _flush(self, group) -> None:
        buffered = self.buffers.pop(group, [])
        if not buffered:
            return
        rows = [item for item, _ in buffered]
        def reject_row(item, origin, reason, error=None):
            payload = {**(origin or {}), "reason": reason, "item_type": group[0],
                       "item_id": (item["props"].get("entity_id") or next(iter(item["key"].values())))
                       if group[0] == "node" else
                       (item["props"].get("relationship_id") or f"{group[1]}:{item['from']}->{item['to']}"),
                       "raw_value": (origin or {}).get("raw_value", item)}
            if error is not None:
                payload["error"] = f"{type(error).__name__}: {error}"
            self.reject(payload)
        if self.session is not None:
            query = node_query(group[1]) if group[0] == "node" else rel_query(*group[1:])
            try:
                result = self.session.run(query, rows=rows)
                matched = result.single()["c"] if group[0] == "rel" and self.reject is not None else len(rows)
                result.consume()
            except Exception as exc:
                if self.reject is None:
                    raise
                self.write_failed[group] += len(rows)
                for item, origin in buffered:
                    reject_row(item, origin, "write_exception", exc)
                return
            if matched < len(rows):
                # MATCH가 조용히 건너뛴 행을 찾는다. 이미 성공한 관계도 MERGE라 재실행해도 동일하다.
                for item, origin in buffered:
                    try:
                        one = self.session.run(query, rows=[item])
                        exists = one.single()["c"]
                        one.consume()
                    except Exception as exc:
                        self.write_failed[group] += 1
                        reject_row(item, origin, "write_exception", exc)
                        continue
                    if not exists:
                        self.db_unmatched[group] += 1
                        reject_row(item, origin, "missing_db_endpoint")
        self.written[group] += len(rows)

    def flush_all(self, kind: str) -> None:
        for group in [g for g in self.buffers if g[0] == kind]:
            self._flush(group)


def load(paths: list[Path], session=None, *, batch_size=1000, evidence_mode="all",
         include: set | None = None, exclude: set | None = None, ingredient_index=None,
         mapping_report: Path | None = None, mapping_only: bool = False, reject=None,
         exclude_entity_ids: set | None = None) -> dict:
    """mapping_only: 이미 적재한 그래프에 원료 매핑(3차)만 더한다(1·2차 건너뜀)."""
    loader = Loader(session, batch_size, reject=reject)
    stats = Counter()
    invalid = Counter()
    t0 = time.time()
    records = 0
    for rec in ([] if mapping_only else iter_records(paths, reject=reject, invalid=invalid)):   # 1차: 노드
        nodes, _, st = record_rows(rec, evidence_mode, include, exclude, reject=reject,
                                  exclude_entity_ids=exclude_entity_ids)
        stats.update(st)
        records += 1
        raw_entities = {e["entity_id"]: e for e in rec.get("entities", [])}
        for n in nodes:
            src = rec.get("source") or {}
            loader.add_node(n, origin={"record_id": rec.get("extraction_id"),
                                       "chunk_id": src.get("chunk_id"), "document_id": src.get("document_id"),
                                       "raw_value": raw_entities.get(n["props"].get("entity_id"), n)})
    loader.flush_all("node")
    for rec in ([] if mapping_only else iter_records(paths, skip_invalid=True)):   # 2차: 관계
        _, rels, _ = record_rows(rec, evidence_mode, include, exclude, exclude_entity_ids=exclude_entity_ids)
        raw_rels = {r["relationship_id"]: r for r in rec.get("relationships", [])}
        for r in rels:
            src = rec.get("source") or {}
            loader.add_rel(r, origin={"record_id": rec.get("extraction_id"),
                                      "chunk_id": src.get("chunk_id"), "document_id": src.get("document_id"),
                                      "raw_value": raw_rels.get(r["props"].get("relationship_id"), r)})
    loader.flush_all("rel")
    mapping = None
    if ingredient_index is not None and not ({"ProductIngredient", "Ingredient"} & (exclude or set())):
        mapping = map_ingredients(paths, loader, ingredient_index, evidence_mode=evidence_mode,
                                  report_path=mapping_report)
    nodes_by_label ={label: len(keys) for label, keys in sorted(loader.seen_nodes.items())}
    rels_by_type = Counter()
    for group, n in loader.written.items():
        if group[0] == "rel":
            rels_by_type[f"{group[2]}-{group[1]}->{group[3]}"] += n
    out = {"records": records, "unique_nodes": nodes_by_label, "relationship_rows": dict(rels_by_type),
           "skipped": {k: v for k, v in stats.items()},
           "invalid_records": sum(invalid.values()), "invalid_by_reason": dict(invalid),
           "write_failed_rows": sum(loader.write_failed.values()),
           "db_unmatched_rows": sum(loader.db_unmatched.values()),
           "seconds": round(time.time() - t0, 1)}
    if mapping is not None:
        out["ingredient_mapping"] = mapping
    return out


def map_ingredients(paths: list[Path], loader: "Loader", index, *, evidence_mode: str = "all",
                    report_path: Path | None = None) -> dict:
    """3차: 제품 원재료 → 표준 원료(REFERS_TO, 결함 D6). 마스터 한 건에만 맞을 때만 관계를 만든다.

    표본에 없던 원료 마스터도 원본 레코드로 노드·Document·Chunk 를 함께 만든다(추출과 같은 키).
    """
    from src.graph_loading import ingredient_mapping as IM
    seen_pi, seen_master = set(), set()
    match_status, matched_by_rule = Counter(), Counter()
    pending_rels: list[dict] = []
    if report_path:
        Path(report_path).parent.mkdir(parents=True, exist_ok=True)
    report_file = Path(report_path).open("w", encoding="utf-8") if report_path else nullcontext(None)

    def flush_pending() -> None:
        loader.flush_all("node")
        for relationship in pending_rels:
            loader.add_rel(relationship)
        loader.flush_all("rel")
        pending_rels.clear()

    with report_file as report:
        for rec in iter_records(paths, skip_invalid=True):
            nodes, _, _ = record_rows(rec, evidence_mode)
            for pi in IM.product_ingredients(nodes):
                pi_id = pi["key"]["ingredient_occurrence_id"]
                if pi_id in seen_pi:
                    continue
                seen_pi.add(pi_id)
                match = index.match(pi["props"].get("name") or "", pi["props"].get("official_id"))
                match_status[match.status] += 1
                if match.status == "matched":
                    matched_by_rule[match.rule] += 1
                if report is not None:
                    report.write(json.dumps(IM.report_row(pi, match), ensure_ascii=False) + "\n")
                if match.status != "matched":
                    continue
                master = match.masters[0]
                if master.ingredient_id not in seen_master:
                    seen_master.add(master.ingredient_id)
                    m_nodes, m_rels, _ = record_rows(IM.SM.extract(master.chunk), evidence_mode)
                    for n in m_nodes:
                        loader.add_node(n)
                    pending_rels.extend(m_rels)
                r_nodes, r_rels = IM.refers_to_rows(pi, master, match.rule)
                for n in r_nodes:
                    loader.add_node(n)
                pending_rels.extend(r_rels)
                if len(pending_rels) >= loader.batch_size:
                    flush_pending()
        flush_pending()
    total = sum(match_status.values())
    return {"product_ingredients": total, "by_status": dict(match_status),
            "matched_by_rule": dict(matched_by_rule),
            "matched_rate": round(match_status["matched"] / total, 4) if total else None,
            "masters_linked": len(seen_master),
            "report": str(report_path) if report_path else None}


def connect(target: str):
    from dotenv import load_dotenv
    from neo4j import GraphDatabase, TrustAll
    load_dotenv(ROOT / ".env", override=False)
    if target == "local":
        uri, user = os.getenv("NEO4J_LOCAL_URI"), os.getenv("NEO4J_LOCAL_USER", "neo4j")
        password, db = os.getenv("NEO4J_LOCAL_PASSWORD"), os.getenv("NEO4J_LOCAL_DATABASE", "neo4j")
        options = {}
    else:
        uri, user = os.getenv("NEO4J_URI"), os.getenv("NEO4J_USERNAME", "neo4j")
        password, db = os.getenv("NEO4J_PASSWORD"), os.getenv("NEO4J_DATABASE", "neo4j")
        options = {}
        if os.getenv("NEO4J_TRUST_ALL", "").lower() in {"1", "true", "yes"}:
            uri = "neo4j://" + uri.split("://", 1)[1] if uri and uri.startswith("neo4j+") else uri
            options = {"encrypted": True, "trusted_certificates": TrustAll()}
    if not uri or not password:
        raise SystemExit(f"{target} 접속 정보가 .env 에 없습니다")
    return GraphDatabase.driver(uri, auth=(user, password), **options), db


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--input", nargs="+", required=True, help="extraction_result JSONL (글롭 가능)")
    ap.add_argument("--target", choices=["local", "aura"], default="local")
    ap.add_argument("--confirm-aura", action="store_true", help="--target aura 일 때 필수(팀 공용 DB)")
    ap.add_argument("--dry-run", action="store_true", help="접속하지 않고 적재할 건수만 계산")
    ap.add_argument("--batch-size", type=int, default=1000)
    ap.add_argument("--evidence", choices=["all", "text", "none"], default="all")
    ap.add_argument("--include-labels", default=None, help="쉼표 구분. 이 라벨만 적재(Document·Chunk·Evidence 는 항상)")
    ap.add_argument("--exclude-labels", default=None, help="쉼표 구분. 이 라벨은 적재 안 함")
    ap.add_argument("--no-schema", action="store_true", help="제약·인덱스 생성 건너뜀")
    ap.add_argument("--map-ingredients", action="store_true",
                    help="제품 원재료 → 표준 원료 REFERS_TO 생성(결함 D6, 원료 마스터 전체 색인)")
    ap.add_argument("--mapping-report", default=None,
                    help="원료 매핑 검토 보고서 JSONL(일치·애매·불일치 전부). 기본: 입력 첫 파일 옆 ingredient_mapping_report.jsonl")
    ap.add_argument("--mapping-only", action="store_true",
                    help="--map-ingredients 와 함께: 이미 적재한 그래프에 원료 매핑만 더함(1·2차 적재 건너뜀)")
    ap.add_argument("--database", default=None, help="대상 DB 이름(.env 값 대신)")
    ap.add_argument("--rejects", type=Path, default=None,
                    help="건너뛴 항목과 DB 쓰기 실패 행을 JSONL로 기록")
    ap.add_argument("--fail-on-rejects", action="store_true",
                    help="건너뛴 항목 또는 입력 오류가 있으면 결과 출력 후 종료 코드 2")
    ap.add_argument("--reject-policy", type=Path, default=None,
                    help="검토된 제외 항목 정책 JSON; 새 제외 항목이 생기면 종료 코드 2")
    ap.add_argument("--entity-exclusions", type=Path, nargs="+", default=None,
                    help="판정표 CSV(여러 개 가능)의 EXCLUDE 개체만 제외; 원천 불일치 또는 관계 참조가 있으면 적재 전 중단")
    args = ap.parse_args()
    if args.reject_policy and args.fail_on_rejects:
        ap.error("--reject-policy 와 --fail-on-rejects 는 함께 쓸 수 없습니다")
    policy = None
    if args.reject_policy:
        from src.graph_loading.reject_policy import RejectPolicy
        policy = RejectPolicy(json.loads(args.reject_policy.read_text(encoding="utf-8")))
    if args.target == "aura" and not args.confirm_aura and not args.dry_run:
        raise SystemExit("팀 Aura 적재는 --confirm-aura 가 필요합니다(범위·용량 확인 후).")
    if args.mapping_only and not args.map_ingredients:
        ap.error("--mapping-only 는 --map-ingredients 와 함께 씁니다")
    if args.mapping_only and args.entity_exclusions:
        ap.error("--entity-exclusions 는 --mapping-only 와 함께 쓸 수 없습니다")
    paths = sorted({Path(p) for pat in args.input for p in (glob.glob(pat) or [pat])})
    exclude_entity_ids = None
    if args.entity_exclusions:
        from src.graph_loading.entity_exclusions import read_exclusion_files, validate_exclusions
        exclusions = read_exclusion_files(args.entity_exclusions)
        validate_exclusions(iter_records(paths), exclusions, node_label)
        exclude_entity_ids = set(exclusions)
    if policy:
        from hashlib import sha256
        expected = policy.manifest.get("inputs")
        if expected is not None:
            actual = {str(path).replace("\\", "/"): sha256(path.read_bytes()).hexdigest()
                      for path in paths}
            if actual != expected:
                ap.error("제외 정책의 입력 파일 목록 또는 SHA-256이 현재 입력과 다릅니다")
    include = set(args.include_labels.split(",")) if args.include_labels else None
    exclude = set(args.exclude_labels.split(",")) if args.exclude_labels else None
    opts = dict(batch_size=args.batch_size, evidence_mode=args.evidence, include=include, exclude=exclude,
                exclude_entity_ids=exclude_entity_ids)
    reject_file = None
    rejected = Counter()
    if args.rejects or args.fail_on_rejects or policy:
        if args.rejects:
            args.rejects.parent.mkdir(parents=True, exist_ok=True)
            reject_file = args.rejects.open("w", encoding="utf-8")
        def write_reject(item):
            rejected[item["reason"]] += 1
            if policy:
                policy.observe(item)
            if reject_file is not None:
                reject_file.write(json.dumps(item, ensure_ascii=False, default=str) + "\n")
        opts["reject"] = write_reject
    if args.map_ingredients:
        from src.graph_loading.ingredient_mapping import MasterIndex
        opts["ingredient_index"] = MasterIndex.build()
        opts["mapping_only"] = args.mapping_only
        opts["mapping_report"] = Path(args.mapping_report) if args.mapping_report else \
            paths[0].parent / "ingredient_mapping_report.jsonl"
    try:
        if args.dry_run:
            result = load(paths, None, **opts)
            print(json.dumps({"target": "dry-run", "inputs": [str(p) for p in paths], **result,
                              **({"reject_policy": policy.summary()} if policy else {})},
                             ensure_ascii=False, indent=2))
            if (args.fail_on_rejects and rejected) or (policy and policy.unexpected):
                raise SystemExit(2)
            return
        driver, db = connect(args.target)
        db = args.database or db
        try:
            with driver.session(database=db) as session:
                if not args.no_schema:
                    for stmt in schema_statements():
                        session.run(stmt).consume()
                result = load(paths, session, **opts)
                counts = {r["l"]: r["n"] for r in session.run(
                    "MATCH (n) WHERE n.load_source = $s UNWIND labels(n) AS l RETURN l, count(*) AS n", s=LOAD_SOURCE)}
        finally:
            driver.close()
        print(json.dumps({"target": args.target, **result, "graph_nodes_from_loader": counts,
                          **({"reject_policy": policy.summary()} if policy else {})},
                         ensure_ascii=False, indent=2))
        if (result["write_failed_rows"] or result["db_unmatched_rows"]
                or (args.fail_on_rejects and rejected) or (policy and policy.unexpected)):
            raise SystemExit(2)
    finally:
        if reject_file is not None:
            reject_file.close()


if __name__ == "__main__":
    main()
