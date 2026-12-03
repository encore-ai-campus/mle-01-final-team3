"""판단 안내서의 광고 문구를 별표 1 판정 행과 연결한다.

배경: 시행령 별표 1 의 호 머리 행(예 "3. 건강기능식품이 아닌 것을 … 표시 또는 광고")은 추상적인 법 문장이라
"다이어트 음료", "면역력에 탁월" 같은 실제 광고 문구와 어휘가 겹치지 않아 검색에서 잘 안 잡힌다.
식약처 「식품 등 부당한 광고 판단 안내서」(f32c7bd98edadb61)는 법 제8조제1항 호마다
"0N <호 제목>" 절 아래에 적발 사례의 "• 부당한 광고 문구 - …" 를 싣고 있다. 이 문구를 기계적으로 뽑아
같은 호의 별표 1 머리 행과 연결해 검색 시 문구별로 비교한다. 청크 본문과 색인은 바꾸지 않는다.

규칙
- 절 번호: 줄이 "0N" 으로 시작(뒤가 공백이거나 줄 끝)하면 그 줄부터 다음 절까지가 법 제8조제1항 제N호 사례.
  목차의 "0Nㅣ…" 는 절이 아니다.
- 문구: "• 부당한 광고 문구"(OCR 띄어쓰기 허용) 다음 줄부터 "• 행정처분" 앞까지. "- " 로 시작하면 새 문구,
  아니면 앞 문구에 이어 붙인다. 화살표 해설과 광고 문구가 아닌 설명은 버린다.
- 대상 행: 시행령 별표 1(426e03491e10c123:B001) 행 중 annex_item == N 이고 목이 없는 호 머리 행.
  별표 1 에 없는 호(제9호 심의 위반)는 버리고 skipped 로 남긴다.
- 호 머리 행 자체가 판정 행인 호에만 붙인다: 같은 호의 목 행 중 위반 코드가 붙은 행
  (annex1_violation_codes.json)이 하나도 없는 호(현재 3·6호). 목마다 코드가 있는 호(1·2·4·5·7·8호)의
  머리 행은 그 호의 모든 목 코드를 갖고 있어서, 예시를 붙이면 머리 행이 구체적인 목 행을 밀어내고
  "코드는 있지만 근거가 흐린" 결과가 된다(2026-12-03 측정). 그런 호는 not_attached 로 남긴다.
- 평가 표본·정답은 보지 않는다. 안내서 원문만 쓴다.

사용:
  python -m src.retrieval.annex_examples             # 후보(candidateTargets) 재생성. targets 는 비운다(운영 꺼짐)
  python -m src.retrieval.annex_examples --activate  # 채택 기준 통과 후에만: 후보를 targets 로 옮겨 켠다
"""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

from src.data_chunking import chunk_store as CS

ROOT = Path(__file__).resolve().parents[2]

EXAMPLES_PATH = ROOT / "data" / "data_extraction" / "annex1_index_examples.json"
CODES_PATH = ROOT / "data" / "agent_contract" / "annex1_violation_codes.json"
GUIDE_DOC = "f32c7bd98edadb61"
ANNEX1 = "426e03491e10c123:B001"
LABEL = "광고 예시"
ACTIVATION_PENDING = "pending_acceptance_measurement"
ACTIVATION_ACTIVE = "active"

_SECTION = re.compile(r"^0([1-9])(?:\s|$)")
_START = re.compile(r"^•\s*부\s*당\s*한\s*광\s*고\s*문\s*구")
_END = re.compile(r"^•\s*행\s*정\s*처\s*분")


_DESCRIPTION = re.compile(r"(?:광고\s*함?|비교함|사진 등)\s*$")


def extract(chunks: list[dict]) -> tuple[dict[int, list[dict]], list[dict], list[str]]:
    """안내서 청크 → 호별 광고 문구, 제외 문구, 경고."""
    by_item: dict[int, list[dict]] = {}
    raw_items: dict[int, list[dict]] = {}
    section, collecting, warnings, dropped = None, False, [], []
    for chunk in chunks:
        if chunk["document_id"] != GUIDE_DOC:
            continue
        for raw in (chunk.get("text") or "").splitlines():
            line = raw.strip()
            if (m := _SECTION.match(line)):
                section, collecting = int(m.group(1)), False
                continue
            if _START.match(line):
                collecting = section is not None
                if section is None:
                    warnings.append(f"절 번호 없이 나온 문구 블록: {chunk['chunk_id']}")
                continue
            if _END.match(line):
                collecting = False
                continue
            if not collecting or not line:
                continue
            if line.startswith("→"):
                dropped.append({"phrase": line, "reason": "explanation", "source_chunk_id": chunk["chunk_id"]})
                continue
            raw = raw_items.setdefault(section, [])
            if line.startswith("-"):
                raw.append({"phrase": line.lstrip("- ").strip(), "source_chunk_id": chunk["chunk_id"]})
            elif raw:
                raw[-1]["phrase"] += " " + line          # 이어지는 줄은 먼저 합치고, 거르기는 합친 뒤에 한다
    for section, raw in raw_items.items():
        phrases = by_item.setdefault(section, [])
        for item in raw:
            phrase = item["phrase"]
            if "→" in phrase:
                phrase, explanation = phrase.split("→", 1)
                dropped.append({"phrase": "→" + explanation.strip(), "reason": "explanation",
                                "source_chunk_id": item["source_chunk_id"]})
                phrase = phrase.strip()
            if _DESCRIPTION.search(phrase):
                dropped.append({"phrase": phrase, "reason": "description", "source_chunk_id": item["source_chunk_id"]})
            elif phrase:
                phrases.append({"phrase": phrase, "source_chunk_id": item["source_chunk_id"]})
    return by_item, dropped, warnings


def build(chunk_path: Path = CS.TEXT_PATH, out: Path = EXAMPLES_PATH) -> dict:
    chunks = [json.loads(line) for line in chunk_path.open(encoding="utf-8")]
    heads = {int(c["annex_item"]): c["chunk_id"] for c in chunks
             if c["chunk_id"].startswith(ANNEX1 + ":R") and c.get("annex_item")
             and str(c["annex_item"]).isdigit() and not c.get("annex_subitem")}
    codes = {r["chunkId"]: r["codes"] for r in json.loads(CODES_PATH.read_text(encoding="utf-8"))["rows"]}
    coded_subitems = {int(c["annex_item"]) for c in chunks
                      if c["chunk_id"].startswith(ANNEX1 + ":R") and str(c.get("annex_item") or "").isdigit()
                      and c.get("annex_subitem") and codes.get(c["chunk_id"])}
    by_item, dropped, warnings = extract(chunks)
    targets, skipped, not_attached = {}, {}, {}
    for item, phrases in sorted(by_item.items()):
        seen, unique = set(), []
        for p in phrases:
            if p["phrase"] and p["phrase"] not in seen:
                seen.add(p["phrase"])
                unique.append(p)
        if item not in heads:
            skipped[str(item)] = len(unique)
            continue
        if item in coded_subitems:
            not_attached[str(item)] = len(unique)
            continue
        targets[heads[item]] = {"lawItem": item, "examples": unique}
    payload = {"schemaVersion": "1.0", "label": LABEL,
               "source": {"documentId": GUIDE_DOC, "chunkPath": CS.TEXT_PATH.relative_to(ROOT).as_posix(),
                          "chunkSha256": hashlib.sha256(chunk_path.read_bytes()).hexdigest()},
               "rule": "안내서 '0N' 절의 광고 문구를 시행령 별표 1 제N호 판정 행과 문구별 매칭",
               # build 는 후보만 만든다. 운영 반영(targets)은 채택 기준 통과 후 --activate 로만 한다.
               "activation": ACTIVATION_PENDING, "candidateTargets": targets, "targets": {},
               "skippedLawItems": skipped,
               "notAttachedLawItems": not_attached, "dropped": dropped, "warnings": warnings}
    out.write_text(json.dumps(payload, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return payload


def activate(path: Path = EXAMPLES_PATH) -> dict:
    """채택 기준을 통과한 뒤에만 호출: candidateTargets 를 targets 로 옮겨 운영 검색에 켠다."""
    data = json.loads(path.read_text(encoding="utf-8"))
    if not data.get("candidateTargets"):
        raise ValueError("candidateTargets 가 비어 있다")
    data["targets"], data["activation"] = data["candidateTargets"], ACTIVATION_ACTIVE
    path.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return data


def load_example_meta(path: Path = EXAMPLES_PATH) -> list[dict]:
    """활성 대상의 문구, 대상 청크, 출처 청크를 파일 순서로 반환한다."""
    data = json.loads(path.read_text(encoding="utf-8"))
    return [{"phrase": e["phrase"], "chunk_id": cid, "source_chunk_id": e["source_chunk_id"]}
            for cid, target in data["targets"].items() for e in target["examples"]]


def examples_sha256(path: Path = EXAMPLES_PATH) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="안내서 광고 문구 후보 생성(기본) 또는 운영 반영(--activate)")
    parser.add_argument("--activate", action="store_true",
                        help="채택 기준 통과 후에만: candidateTargets 를 targets 로 옮긴다")
    if parser.parse_args().activate:
        data = activate()
        print(json.dumps({cid: len(t["examples"]) for cid, t in data["targets"].items()}, ensure_ascii=False))
        raise SystemExit(0)
    result = build()
    print(json.dumps({cid: len(t["examples"]) for cid, t in result["candidateTargets"].items()}
                     | {"skipped": result["skippedLawItems"], "not_attached": result["notAttachedLawItems"],
                        "warnings": result["warnings"]}, ensure_ascii=False))
