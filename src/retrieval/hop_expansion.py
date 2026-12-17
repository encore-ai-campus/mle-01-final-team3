"""2·3·5홉 비교 실험용 그래프 확장 (운영 검색에는 쓰지 않는다).

홉 정의 (2026-12-17 확정)
  2홉: 찾은 조항 ←DEFINED_BY— 위반 유형 —DEFINED_BY→ 짝 조항. 운영 검색(search_evidence)이 이미 덧붙이므로
       여기서는 더하지 않는다.
  3홉: 2홉 + 찾은 조항(짝 조항 포함) —REFERENCES→ 인용 조항. 출발 조항마다 ref_cap개까지.
  5홉: 3홉 + 인용 조항 —PART_OF→ 법령 문서 ←PART_OF— 같은 문서의 다른 조항. 펼치면 출발점마다 수백 개라
       질의와 가까운 순으로 sibling_cap개만 남긴다(순위는 호출하는 쪽이 rank 함수로 준다).
  Evidence·Chunk·Document로 가는 출처 관계는 홉으로 세지 않는다.

확장 결과는 검색 결과 뒤에 덧붙고 앞 순위를 바꾸지 않는다(graph_expansion과 같은 원칙).
"""
from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
import time

from src.retrieval.graph_expansion import REFERENCE_QUERY

HOPS = (2, 3, 5)
DEFAULT_REF_CAP = 5
DEFAULT_SIBLING_CAP = 5

SIBLING_QUERY = """
UNWIND $ids AS origin
MATCH (:LegalProvision {source_chunk_id: origin})-[:PART_OF]->(ld:LegalDocument)<-[:PART_OF]-(p:LegalProvision)
WHERE p.source_chunk_id IS NOT NULL AND p.source_chunk_id <> origin
RETURN DISTINCT origin, ld.source_id AS code, p.source_chunk_id AS chunk_id
ORDER BY origin, chunk_id
"""

# (Cypher, ids) → 레코드 목록. 레코드에는 origin, chunk_id, code가 있다.
RunQuery = Callable[[str, list[str]], list[dict]]
# (후보 chunk_id 집합) → 질의와 가까운 순서의 chunk_id 목록
Rank = Callable[[set[str]], list[str]]


@dataclass(frozen=True)
class AddedProvision:
    chunk_id: str
    hop: int
    origin_chunk_id: str
    relation: str  # REFERENCES 또는 PART_OF
    code: str = ""


@dataclass
class HopExpansion:
    """홉별로 덧붙인 조항과 걸린 시간(ms). added[hop]은 그 홉까지 누적이 아니라 그 홉에서 새로 더한 것."""
    added: dict[int, list[AddedProvision]] = field(default_factory=lambda: {h: [] for h in HOPS})
    elapsed_ms: dict[int, float] = field(default_factory=lambda: {h: 0.0 for h in HOPS})
    candidates: dict[int, int] = field(default_factory=lambda: {h: 0 for h in HOPS})

    def ids_through(self, hop: int) -> list[str]:
        """hop까지 덧붙인 chunk_id (3홉 → 3홉 것, 5홉 → 3홉 + 5홉 것)."""
        return [a.chunk_id for h in HOPS if h <= hop for a in self.added[h]]

    def ms_through(self, hop: int) -> float:
        return round(sum(v for h, v in self.elapsed_ms.items() if h <= hop), 1)


def _cap_per_origin(records: Iterable[dict], present: set[str], cap: int) -> list[dict]:
    per_origin: dict[str, int] = defaultdict(int)
    out = []
    for r in records:
        cid = r["chunk_id"]
        if cid in present or per_origin[r["origin"]] >= cap:
            continue
        per_origin[r["origin"]] += 1
        present.add(cid)
        out.append(r)
    return out


def expand_hops(base_ids: Sequence[str], run: RunQuery, rank: Rank | None = None, *,
                ref_cap: int = DEFAULT_REF_CAP, sibling_cap: int = DEFAULT_SIBLING_CAP,
                clock: Callable[[], float] = time.perf_counter) -> HopExpansion:
    """검색 결과(2홉까지 끝난 법령 조항 목록)에서 3홉·5홉 조항을 찾는다.

    rank가 없으면 5홉 후보를 chunk_id 순으로 자른다(시험용). 그래프 오류는 호출한 쪽으로 올린다:
    비교 실험에서는 확장이 조용히 빠지면 숫자를 믿을 수 없기 때문이다(운영 확장과 다른 점).
    """
    result = HopExpansion()
    base = list(dict.fromkeys(cid for cid in base_ids if cid))
    present = set(base)
    if not base:
        return result

    started = clock()
    refs = run(REFERENCE_QUERY, base)
    result.candidates[3] = len({r["chunk_id"] for r in refs})
    kept = _cap_per_origin(refs, present, ref_cap)
    result.added[3] = [AddedProvision(r["chunk_id"], 3, r["origin"], "REFERENCES", r.get("code") or "") for r in kept]
    result.elapsed_ms[3] = round((clock() - started) * 1000, 1)

    started = clock()
    targets = [a.chunk_id for a in result.added[3]]
    if targets:
        siblings = run(SIBLING_QUERY, targets)
        origin_of = {}
        for r in siblings:
            if r["chunk_id"] not in present:
                origin_of.setdefault(r["chunk_id"], r)
        result.candidates[5] = len(origin_of)
        order = rank(set(origin_of)) if rank is not None else sorted(origin_of)
        for cid in order:
            if len(result.added[5]) >= sibling_cap:
                break
            if cid in origin_of and cid not in present:
                r = origin_of[cid]
                present.add(cid)
                result.added[5].append(AddedProvision(cid, 5, r["origin"], "PART_OF", r.get("code") or ""))
    result.elapsed_ms[5] = round((clock() - started) * 1000, 1)
    return result
