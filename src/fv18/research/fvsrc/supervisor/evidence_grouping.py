"""판정 모델 입력의 근거를 위반 코드별로 묶는다 (실험 옵션 grouped, 운영 기본값에는 쓰이지 않는다).

평평한 근거 목록은 그대로 두고, 그 위에 요약을 덧붙인다. 요약은 근거 ID만 가리키므로 근거 내용이 두 번
들어가지 않고, 응답 스키마(narrow_schema)도 평평한 목록에서 만들어져 바뀌지 않는다.

- codeCandidates: 그 코드 하나만 허용하는 구체 근거가 있는 코드만 코드별로 묶는다
- broadOnly: 구체 근거가 없는 코드는 근거별로 한 번만 적는다 (법 제8조 제1항 제5호처럼 코드 11개를 함께 허용하는
  호가 코드마다 반복되면 후보가 행당 평균 11개, 입력이 1.47배로 늘었다: v13 64건 실측)

codeCandidates의 코드 하나마다:
- annexRows / lawItems / otherLaws: 그 코드를 허용하는 법령을 구조(별표 행, 법 조·항·호)로 나눈 ID
- specificIds: 그 코드 하나만 허용하는 근거(별표1 목 행 등). 여러 코드를 함께 허용하는 머리행·법 호와 구분한다
- twoStep: 별표 행과 법 조항의 호가 둘 다 있다 (별표1 행 ↔ 법 제8조 제1항 호)
정렬: 두 단계가 갖춰진 코드 → 검색 순서. 정답 라벨은 쓰지 않는다.

실험 옵션 linked는 chunk_meta(청크 ID → 별표 번호·호)를 받아 codeCandidates에 다음 고리를 더 잇는다:
- exceptionIds: 같은 별표·같은 호에 속하지만 허용 코드가 없는 행 (예: 별표1 제3호 가목 "영양성분 기능·함량 표시"는
  제3호의 예외). 근거로 검색됐는데 어느 코드의 예외인지 이어지지 않아 모델이 쓰지 못했다(v13 M0250)
- referencedIds: 그 코드의 별표 행이 가리키는 같은 문서의 조 (예: 제4호 다목 "제2조 각 호의 사항" → 제2조)
- provisoInRow: 그 코드의 별표 행 본문에 '다만' 단서가 있다 (예: 제5호 라목 "연구·개발에 직접 참여한 사실만" 제외)
그리고 어느 후보에도 이어지지 않은 코드 없는 별표 행은 unlinkedAnnexRows(속한 호 annexItem)로 따로 적는다.
v13 M0250은 제3호 가목 예외 행이 검색됐지만 제3호 행이 없어 후보에 이어지지 않았다.
"""
from __future__ import annotations

from collections.abc import Callable
from functools import lru_cache
import json
import re

_ANNEX = re.compile(r"^B\d+$")
_ARTICLE = re.compile(r"^A\d+$")
_ITEM = re.compile(r"^I\d+$")


def hop_kind(evidence_id: str) -> str:
    """근거 ID를 문서 해시가 아니라 구조 조각(B001, A008:P001:I005)으로 나눈다."""
    if evidence_id.startswith("case:"):
        return "CASE"
    parts = evidence_id.split(":")
    if any(_ANNEX.match(part) for part in parts):
        return "ANNEX_ROW"
    if any(_ARTICLE.match(part) for part in parts):
        return "ARTICLE_ITEM" if any(_ITEM.match(part) for part in parts) else "ARTICLE"
    return "OTHER"


ChunkMeta = Callable[[str], "dict | None"]
_CITED_ARTICLE = re.compile(r"(」\s*)?제(\d+)조(?!의)")


def chunk_id_of(evidence_id: str) -> str:
    """판정 입력의 근거 ID(law:<청크 ID>)에서 청크 ID를 꺼낸다."""
    prefix, _, rest = evidence_id.partition(":")
    return rest if prefix in {"law", "case", "fact"} and rest else evidence_id


def _document(evidence_id: str) -> str:
    return chunk_id_of(evidence_id).split(":")[0]


def _article_no(evidence_id: str) -> int | None:
    for part in evidence_id.split(":"):
        if _ARTICLE.match(part):
            return int(part[1:])
    return None


def cited_articles(text: str) -> list[int]:
    """같은 문서의 '제N조'만. 「다른 법률」 제N조와 '제N조의2'는 뺀다."""
    return list(dict.fromkeys(int(match.group(2)) for match in _CITED_ARTICLE.finditer(text or "")
                              if not match.group(1)))


def _links(code: str, evidence: list[dict], chunk_meta: ChunkMeta) -> dict:
    laws = [item for item in evidence if item.get("kind") == "LAW"]
    rows = [item for item in laws if code in (item.get("allowedCodes") or []) and hop_kind(item["id"]) == "ANNEX_ROW"]
    homes = set()
    for row in rows:
        meta = chunk_meta(chunk_id_of(row["id"])) or {}
        if meta.get("annex_no") is not None and meta.get("annex_item") is not None:
            homes.add((_document(row["id"]), meta["annex_no"], str(meta["annex_item"])))
    exceptions = []
    for item in laws:
        if item.get("allowedCodes") or hop_kind(item["id"]) != "ANNEX_ROW":
            continue
        meta = chunk_meta(chunk_id_of(item["id"])) or {}
        if (_document(item["id"]), meta.get("annex_no"), str(meta.get("annex_item"))) in homes:
            exceptions.append(item["id"])
    references = []
    for row in rows:
        for article in cited_articles(row.get("excerpt") or ""):
            references += [item["id"] for item in laws if item["id"] not in references and item["id"] != row["id"]
                           and _document(item["id"]) == _document(row["id"]) and _article_no(item["id"]) == article]
    return {"provisoInRow": any("다만" in (row.get("excerpt") or "") for row in rows),
            "exceptionIds": exceptions, "referencedIds": references}


@lru_cache(maxsize=1)
def _corpus_meta() -> dict[str, dict]:
    from fvsrc.data_chunking import chunk_store as CS  # 실험 옵션에서만 읽는다

    table = {}
    with open(CS.TEXT_PATH, encoding="utf-8") as handle:
        for line in handle:
            chunk = json.loads(line)
            if chunk.get("annex_no") is not None:
                table[chunk["chunk_id"]] = {"annex_no": chunk["annex_no"], "annex_item": chunk.get("annex_item")}
    return table


def corpus_chunk_meta(chunk_id: str) -> dict | None:
    """고정 말뭉치(text_chunks.jsonl)의 별표 번호·호. 별표가 아닌 청크는 None."""
    return _corpus_meta().get(chunk_id)


def group_by_code(evidence: list[dict], chunk_meta: ChunkMeta | None = None) -> dict:
    """model_messages가 만든 evidence 목록(id·kind·reference·allowedCodes)을 묶어 codeCandidates·broadOnly를 돌려준다.

    narrow_schema와 같은 기준(조문 위치가 있는 LAW)만 쓴다. 두 목록의 코드를 합치면 모델이 고를 수 있는 코드와 같다.
    chunk_meta를 주면 codeCandidates마다 예외·인용 고리(provisoInRow·exceptionIds·referencedIds)를 더한다.
    """
    laws = [item for item in evidence if item.get("kind") == "LAW" and item.get("reference")]
    groups: dict[str, dict] = {}
    for rank, item in enumerate(laws):
        codes = list(dict.fromkeys(item.get("allowedCodes") or []))
        kind = hop_kind(item["id"])
        slot = {"ANNEX_ROW": "annexRows", "ARTICLE_ITEM": "lawItems"}.get(kind, "otherLaws")
        for code in codes:
            group = groups.setdefault(code, {"code": code, "specificIds": [], "annexRows": [], "lawItems": [],
                                             "otherLaws": [], "_rank": rank})
            if item["id"] not in group[slot]:
                group[slot].append(item["id"])
            if len(codes) == 1 and item["id"] not in group["specificIds"]:
                group["specificIds"].append(item["id"])
    specific = [group for group in groups.values() if group["specificIds"]]
    ordered = sorted(specific, key=lambda group: (not (group["annexRows"] and group["lawItems"]), group["_rank"]))
    candidates = [{"code": group["code"], "specificIds": group["specificIds"],
                   "twoStep": bool(group["annexRows"] and group["lawItems"]), "annexRows": group["annexRows"],
                   "lawItems": group["lawItems"], "otherLaws": group["otherLaws"]} for group in ordered]
    linked_rows = None
    if chunk_meta is not None:
        for candidate in candidates:
            candidate.update(_links(candidate["code"], evidence, chunk_meta))
        linked_rows = _unlinked_rows(evidence, candidates, chunk_meta)
    covered = {group["code"] for group in specific}
    broad, seen = [], set()
    for item in laws:
        rest = [code for code in dict.fromkeys(item.get("allowedCodes") or []) if code not in covered]
        if rest and item["id"] not in seen:
            seen.add(item["id"])
            broad.append({"id": item["id"], "codes": rest})
    grouped = {"codeCandidates": candidates, "broadOnly": broad}
    if linked_rows is not None:
        grouped["unlinkedAnnexRows"] = linked_rows
    return grouped


def _unlinked_rows(evidence: list[dict], candidates: list[dict], chunk_meta: ChunkMeta) -> list[dict]:
    """코드 없는 별표 행 중 어느 후보의 exceptionIds에도 없는 것. 코드가 붙은 별표 행이 있는 문서로 한정한다."""
    laws = [item for item in evidence if item.get("kind") == "LAW" and hop_kind(item["id"]) == "ANNEX_ROW"]
    documents = {_document(item["id"]) for item in laws if item.get("allowedCodes")}
    taken = {evidence_id for candidate in candidates for evidence_id in candidate.get("exceptionIds", [])}
    rows = []
    for item in laws:
        if item.get("allowedCodes") or item["id"] in taken or _document(item["id"]) not in documents:
            continue
        meta = chunk_meta(chunk_id_of(item["id"])) or {}
        if meta.get("annex_item") is not None:
            rows.append({"id": item["id"], "annexItem": str(meta["annex_item"])})
    return rows


GROUPED_HEADER = "\n\n[코드별 근거 묶음 안내]\n"
GROUPED_INSTRUCTION = (
    "codeCandidates는 그 코드 하나만 가리키는 구체 근거(specificIds)가 있는 코드를 묶은 목록이고, "
    "broadOnly는 여러 코드를 함께 허용하는 넓은 근거만 있는 코드입니다. 근거 내용은 evidence에만 있습니다. "
    "twoStep은 별표 행과 법 조항의 호가 함께 있다는 뜻입니다. "
    "codeCandidates 앞쪽부터 구체 근거 내용이 광고 주장에 실제로 해당하는지 확인하세요. "
    "broadOnly의 코드는 광고 주장이 그 근거 내용에 분명히 해당할 때만 고르고, 해당하는 코드가 없으면 적합으로 판정하세요."
)

LINKED_INSTRUCTION = GROUPED_INSTRUCTION + (
    " exceptionIds는 그 코드의 예외 조항, referencedIds는 그 코드 조항이 가리키는 조항, "
    "provisoInRow가 true면 그 코드 조항 본문에 '다만' 단서가 있다는 뜻입니다. "
    "코드를 고르기 전에 광고가 예외나 단서에 해당하는지 먼저 확인하고, 해당하면 그 코드를 고르지 마세요. "
    "referencedIds가 있으면 그 조항이 정한 사항에 대해 광고가 사실과 다르게 말하는지 확인하세요. "
    "unlinkedAnnexRows는 코드가 없는 별표 행(주로 각 호의 예외 목록)이고 annexItem은 그 행이 속한 호입니다. "
    "광고가 그 행에 해당하면 그 호의 코드를 고르지 마세요."
)
