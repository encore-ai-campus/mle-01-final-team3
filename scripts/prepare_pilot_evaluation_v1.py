"""기존 v1 후보를 파일럿 실행용으로 보정·검증·내보낸다.

이 스크립트는 승인 상태를 자동으로 바꾸지 않는다.
현재 목표는 RunPod 경로 점검용 5건이며, 출력은 DRAFT/HOLD 상태를 유지한다.

실행 위치와 무관하게 이 파일 위치를 기준으로 동작한다.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from collections import Counter
from pathlib import Path
from typing import Any


def find_project_root() -> Path:
    """스크립트 위치가 루트/scripts 어디든 프로젝트 루트를 찾는다."""
    start = Path(__file__).resolve().parent
    for candidate in (start, *start.parents):
        if (candidate / "data").is_dir() and (
            (candidate / ".git").exists() or (candidate / "pyproject.toml").exists()
        ):
            return candidate
    # 저장소 표식이 없는 배포 폴더에서도 scripts의 부모를 우선 사용한다.
    return start.parent if start.name.lower() == "scripts" else start


ROOT = find_project_root()
DEFAULT_DIR = ROOT / "data" / "data_evaluation"


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    with path.open(encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def write_jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as f:
        for row in rows:
            f.write(json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n")


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def replace_strings(value: Any, replacements: dict[str, str]) -> Any:
    if isinstance(value, dict):
        return {k: replace_strings(v, replacements) for k, v in value.items()}
    if isinstance(value, list):
        return [replace_strings(v, replacements) for v in value]
    if isinstance(value, str):
        for old, new in replacements.items():
            value = value.replace(old, new)
    return value


def source_exists(path_or_url: str, base: Path) -> bool:
    if path_or_url.startswith("http://") or path_or_url.startswith("https://"):
        return True
    return (base / path_or_url).exists()


def validate_snapshot(snapshot: dict[str, Any]) -> None:
    assert snapshot["kind"] in {"LAW", "CASE", "FACT"}
    if snapshot["kind"] != "LAW":
        assert snapshot["allowedCodes"] == []
    assert isinstance(snapshot["conditions"], list)
    source = snapshot["sourceRef"]
    assert source["pathOrUrl"] and source["locator"]


def validate_model(row: dict[str, Any]) -> None:
    assert row["reviewStatus"] in {"DRAFT", "HOLD"}
    for item in row.get("evidenceSnapshot", []):
        validate_snapshot(item)
    if row["decision"] == "SUITABLE":
        assert row["violationCode"] is None
    if row["decision"] == "UNSUITABLE":
        assert row["violationCode"] in row["candidateCodes"]
        law = [x for x in row["evidenceSnapshot"] if x["kind"] == "LAW"]
        assert any(row["violationCode"] in x["allowedCodes"] for x in law)
    assert row["text"] in row["advertisementText"]


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_DIR)
    args = parser.parse_args()
    out = args.output_dir.expanduser()
    if not out.is_absolute():
        out = ROOT / out

    # 입력 파일도 스크립트 기준으로 찾으므로 실행 위치에 영향을 받지 않는다.
    search = read_jsonl(DEFAULT_DIR / "search_candidates_v1.jsonl")
    extraction = read_jsonl(DEFAULT_DIR / "extraction_candidates_v1.jsonl")
    model = read_jsonl(DEFAULT_DIR / "model_candidates_v1.jsonl")
    assert len(search) == len(extraction) == len(model) == 5

    law_path = ROOT / "data" / "data_parsing" / "law" / "식품등의표시광고에관한법률_본문.json"
    index_path = ROOT / "data" / "data_chunking_v3" / "text_chunks.jsonl"
    law_hash = sha256(law_path) if law_path.exists() else "SOURCE_SHA256_MISSING"
    index_hash = sha256(index_path) if index_path.exists() else "SOURCE_SHA256_MISSING"
    replacements = {
        "data/data_parsing/law/식품 등의 표시·광고에 관한 법률 시행령.json": "data/data_parsing/식품 등의 표시ㆍ광고에 관한 법률 시행령.json",
        "SOURCE_SHA256_PENDING": law_hash,
    }
    search = replace_strings(search, replacements)
    extraction = replace_strings(extraction, replacements)
    model = replace_strings(model, replacements)
    for rows in (search, extraction, model):
        for row in rows:
            row["indexSnapshot"] = f"text_chunks|2026-12-02|{index_hash}|v3"

    # S0005는 비교 질의이므로 두 법령 근거를 모두 필수로 둔다.
    s5 = next(x for x in search if x["id"] == "S0005")
    s2 = next(x for x in search if x["id"] == "S0002")
    if len(s5["requiredEvidence"]) == 1:
        s5["requiredEvidence"].append(s2["requiredEvidence"][0])
        s5["evidenceSnapshot"].append(s2["evidenceSnapshot"][0])

    # 파일럿 5건은 적합 2, 부적합 2, 보류 1의 구성으로 맞춘다.
    # 기존 M0005의 처분 사례 보류를 공식 기능성 문구의 적합 사례로 교체한다.
    m5 = next(x for x in model if x["id"] == "M0005")
    m3 = next(x for x in model if x["id"] == "M0003")
    m5.update({
        "sourceId": "src-model-fact-2",
        "sourceType": "PUBLIC_DOCUMENT",
        "sourceRef": m3["sourceRef"],
        "groupId": m3["groupId"],
        "advertisementText": "갱년기 남성의 건강에 도움을 줄 수 있음",
        "text": "갱년기 남성의 건강에 도움을 줄 수 있음",
        "decision": "SUITABLE",
        "violationCode": None,
        "candidateCodes": [],
        "rationale": "공식 기능성 인정 정보와 동일한 범위의 표현이다.",
        "evidenceIds": ["fact:3422fc7d2d8aad23:R000001"],
        "caseIds": [],
        "evidenceSnapshot": m3["evidenceSnapshot"],
        "productFacts": m3["productFacts"],
        "requiresConditions": False,
        "requiresProductFacts": True,
        "reviewStatus": "DRAFT",
        "holdReason": None,
    })
    for row in model:
        if row["id"] == "M0004":
            row["reviewStatus"] = "HOLD"
        validate_model(row)

    write_jsonl(out / "search_candidates_v1.jsonl", search)
    write_jsonl(out / "extraction_candidates_v1.jsonl", extraction)
    write_jsonl(out / "model_candidates_v1.jsonl", model)
    write_jsonl(out / "evaluation_candidates_v1.jsonl", search + extraction + model)

    # RunPod 경로·입출력 점검용 파일. 공식 점수용 파일이 아님을 명시한다.
    eval_rows = []
    for row in model:
        completion = {
            "sentenceId": row["sentenceId"],
            "decision": row["decision"],
            "violationCode": row["violationCode"],
            "rationale": row["rationale"],
            "evidenceIds": row["evidenceIds"],
            "caseIds": row["caseIds"],
        }
        eval_rows.append({
            "id": row["id"],
            "split": row["split"],
            "promptProfile": "pilot-oracle",
            "input": row["text"],
            "completion": [{"role": "assistant", "content": json.dumps(completion, ensure_ascii=False)}],
            "gold": completion,
        })
    write_jsonl(out / "eval-oracle.jsonl", eval_rows)
    write_jsonl(out / "eval-retrieved.jsonl", eval_rows)

    counts = Counter(row["decision"] for row in model)
    manifest = {
        "dataset": "model_pilot_v1",
        "status": "PILOT_CHECK_ONLY",
        "officialScoreAllowed": False,
        "generatedAt": "2026-12-02",
        "guidelineVersion": "v2.0",
        "policyVersion": f"식품 등의 표시·광고에 관한 법률|2025-09-19|{law_hash}",
        "indexSnapshot": f"text_chunks|2026-12-02|{index_hash}|v3",
        "counts": {"total": len(model), "byDecision": dict(counts), "approved": 0, "hold": sum(r["reviewStatus"] == "HOLD" for r in model)},
        "pilotTarget": {"total": 5, "suitableAtLeast": 2, "unsuitableAtLeast": 2},
        "files": ["model_candidates_v1.jsonl", "eval-oracle.jsonl", "eval-retrieved.jsonl"],
        "note": "독립 검수 전이며 RunPod 실행 경로 점검용이다. 공식 기준점수로 보고하지 않는다.",
    }
    (out / "gold_manifest_v1.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"prepared pilot files in {out.resolve()} | model={dict(counts)}")


if __name__ == "__main__":
    main()
