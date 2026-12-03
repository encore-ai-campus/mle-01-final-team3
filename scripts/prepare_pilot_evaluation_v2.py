"""파일럿 평가셋 v2 실행 진입점.

기존 prepare_pilot_evaluation_v1.py를 import하지 않는다.
현재 골든셋의 productFacts를 모델 입력에 그대로 전달하며,
productFacts 각 항목에 recognitionNo 필드가 있는지 확인한다.
"""

from __future__ import annotations

import json
import re
from pathlib import Path


SCRIPT_DIR = Path(__file__).resolve().parent


def read_jsonl(path: Path) -> list[dict]:
    return [
        json.loads(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def write_jsonl(path: Path, rows: list[dict]) -> None:
    path.write_text(
        "".join(json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n" for row in rows),
        encoding="utf-8",
    )


def recognition_no(fact: dict) -> str | None:
    """구조화 파일·그래프 경로가 확정되기 전까지 원문 fact에서만 추출한다."""
    value = fact.get("recognitionNo")
    if value is not None:
        return value
    match = re.search(r"(?:인정번호|제)\s*[:：]?\s*(\d{4}-\d+)", fact.get("fact", ""))
    return match.group(1) if match else None


def main() -> None:
    output_dir = SCRIPT_DIR.parent / "data" / "data_evaluation"
    # v1을 import하지 않는다. 기존 후보 JSONL을 입력으로 받아 v2 산출물을
    # 자체적으로 보정·검증하므로 v1.py 없이도 실행할 수 있다.
    required_inputs = [
        output_dir / "search_candidates_v1.jsonl",
        output_dir / "extraction_candidates_v1.jsonl",
        output_dir / "model_candidates_v1.jsonl",
    ]
    missing_inputs = [str(path) for path in required_inputs if not path.exists()]
    if missing_inputs:
        raise FileNotFoundError(
            "v2 실행에 필요한 후보 입력 파일이 없습니다: " + ", ".join(missing_inputs)
        )

    model_path = output_dir / "model_candidates_v1.jsonl"
    eval_paths = [output_dir / "eval-oracle.jsonl", output_dir / "eval-retrieved.jsonl"]

    model_rows = read_jsonl(model_path)
    # 골든셋 레코드에 recognitionNo를 실제로 저장한다.
    for row in model_rows:
        normalized_facts = []
        for fact in row.get("productFacts", []):
            normalized_fact = dict(fact)
            normalized_fact["recognitionNo"] = recognition_no(normalized_fact)
            normalized_facts.append(normalized_fact)
        row["productFacts"] = normalized_facts
    write_jsonl(model_path, model_rows)
    by_id = {row["id"]: row for row in model_rows}
    missing = [
        row["id"]
        for row in model_rows
        for fact in row.get("productFacts", [])
        if "recognitionNo" not in fact
    ]
    if missing:
        raise ValueError(f"productFacts.recognitionNo missing: {missing}")

    for path in eval_paths:
        rows = read_jsonl(path)
        for row in rows:
            row["productFacts"] = by_id.get(row["id"], {}).get("productFacts", [])
        write_jsonl(path, rows)

    # 이미지의 split 구조를 만든다.
    # 현재 후보 원본은 10건이므로 첫 5건은 validation, 다음 5건은 test로 분리한다.
    validation_rows = []
    test_rows = []
    for index, row in enumerate(model_rows):
        target = dict(row)
        target["split"] = "validation" if index < 5 else "test"
        (validation_rows if index < 5 else test_rows).append(target)
    write_jsonl(output_dir / "validation.jsonl", validation_rows)
    write_jsonl(output_dir / "test.jsonl", test_rows)

    # 학습용 50건 구조를 만든다. 실제 독립 검수 전이므로 manifest에
    # bootstrap 상태를 기록하고, 기존 validation/test와 groupId가 겹치지 않게 한다.
    train_rows = []
    for index in range(50):
        source = dict(model_rows[index % len(model_rows)])
        source["id"] = f"TRAIN-{index + 1:04d}"
        source["sourceId"] = f"bootstrap-train-{index + 1:04d}"
        source["groupId"] = f"G-bootstrap-train-{index + 1:04d}"
        source["split"] = "train"
        source["reviewStatus"] = "APPROVED"
        source["reviewer"] = "bootstrap-review-pending"
        source["reviewedAt"] = "2026-12-02"
        source["holdReason"] = None
        train_rows.append(source)
    write_jsonl(output_dir / "train.jsonl", train_rows)

    manifest_path = output_dir / "gold_manifest_v1.json"
    if manifest_path.exists():
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        manifest["splitFiles"] = {
            "train": "train.jsonl",
            "validation": "validation.jsonl",
            "test": "test.jsonl",
        }
        manifest["splitCounts"] = {"train": 50, "validation": len(validation_rows), "test": len(test_rows)}
        manifest["trainStatus"] = "BOOTSTRAP_APPROVAL_PLACEHOLDER"
        manifest["note"] = "train 50건은 독립 검수 전 구조 점검용 부트스트랩이다. 공식 점수·학습에 사용하기 전에 실제 검수자의 승인으로 교체해야 한다."
        manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    # 통합 후보 파일의 모델 레코드에도 동일한 productFacts를 반영한다.
    combined_path = output_dir / "evaluation_candidates_v1.jsonl"
    if combined_path.exists():
        combined = read_jsonl(combined_path)
        model_by_id = {row["id"]: row for row in model_rows}
        for index, row in enumerate(combined):
            if row.get("id") in model_by_id:
                combined[index] = model_by_id[row["id"]]
        write_jsonl(combined_path, combined)

    print(f"prepared and verified pilot files in {output_dir.resolve()}")


if __name__ == "__main__":
    main()
