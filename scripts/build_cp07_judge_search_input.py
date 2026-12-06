"""CP07 최종 팀 데이터셋의 판정 검증 입력을 capture_initial_search 입력 형식으로 바꾼다.

읽는 것: 바깥 ZIP 안의 task_zips/CP07_team_judge_synthetic_validation_AI_VERIFIED.zip 에서
  data/judge/baseline_validation_input.jsonl (기존 승인 24건)
  data/judge/validation_input.jsonl          (AI_VERIFIED 40건)
의 id·split·model_input만. answer_key/·evidence/·test_only/는 열지 않는다.

  uv run python -m scripts.build_cp07_judge_search_input \
      --zip "C:/Users/<you>/Downloads/AdGuard_CP07_FINAL_TEAM_DATASETS.zip" \
      --out data/data_evaluation/cot_react/judge_cp07_val64/inputs/judge_search_input.jsonl

출력 한 줄: {"id", "text", "productCategory", "recognitionNo", "asOfDate", "split", "cp07Set"}.
운영 검색 요청(retrieval_request)은 광고 문구·제품 분류·인정번호·기준일만 쓰므로 제품명·조건(conditions)은
검색 요청에 실리지 않는다. 원본 model_input 해시는 cp07InputSha256로 남긴다.
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
from pathlib import Path
import zipfile

TASKS = {
    # 판정 검증 64건: capture_initial_search의 split은 "validation"으로 통일 (원래 split은 cp07Split)
    "judge": ("task_zips/CP07_team_judge_synthetic_validation_AI_VERIFIED.zip", (
        ("approved_baseline", "data/judge/baseline_validation_input.jsonl"),
        ("ai_verified", "data/judge/validation_input.jsonl"),
    ), "validation"),
    # 검색 126건: 원래 split(train / synthetic_validation)을 그대로 둔다
    "search": ("task_zips/CP07_team_search_AI_VERIFIED.zip", (
        ("search_ai_verified", "data/search/input.jsonl"),
    ), None),
}


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def convert(row: dict, cp07_set: str, split: str | None = "validation") -> dict:
    mi = row["model_input"]
    ad = mi["advertisement"]
    text = ad["text"] if isinstance(ad, dict) else ad
    product = mi.get("product") or {}
    canonical = json.dumps(mi, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return {
        "id": row["id"], "text": text, "productCategory": product["category"],
        "recognitionNo": product.get("recognition_no"), "asOfDate": mi["as_of_date"],
        "split": split or row["split"], "cp07Set": cp07_set, "cp07Split": row["split"],
        "cp07InputSha256": sha256_bytes(canonical.encode("utf-8")),
    }


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--zip", type=Path, required=True, help="AdGuard_CP07_FINAL_TEAM_DATASETS.zip")
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--task", choices=sorted(TASKS), default="judge")
    a = p.parse_args(argv)
    if a.out.exists():
        p.error(f"{a.out}가 이미 있습니다 (덮어쓰지 않음)")
    task_zip, task_sources, split = TASKS[a.task]

    outer_bytes = a.zip.read_bytes()
    with zipfile.ZipFile(io.BytesIO(outer_bytes)) as outer:
        inner_bytes = outer.read(task_zip)
    rows, sources = [], []
    with zipfile.ZipFile(io.BytesIO(inner_bytes)) as inner:
        for cp07_set, member in task_sources:
            data = inner.read(member)
            part = [json.loads(line) for line in data.decode("utf-8").splitlines() if line.strip()]
            rows += [convert(r, cp07_set, split) for r in part]
            sources.append({"member": member, "sha256": sha256_bytes(data), "rows": len(part), "cp07Set": cp07_set})
    ids = [r["id"] for r in rows]
    if len(set(ids)) != len(ids):
        raise SystemExit("ID 중복")

    a.out.parent.mkdir(parents=True, exist_ok=True)
    with a.out.open("w", encoding="utf-8", newline="\n") as fh:
        for r in rows:
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")
    meta = {
        "artifact": f"cp07_{a.task}_search_input",
        "datasetZip": {"name": a.zip.name, "sha256": sha256_bytes(outer_bytes)},
        "taskZip": {"member": task_zip, "sha256": sha256_bytes(inner_bytes)},
        "sources": sources, "rows": len(rows),
        "excluded": "answer_key/, evidence/, test_only/ 는 읽지 않음",
        "output": {"path": a.out.name, "sha256": sha256_bytes(a.out.read_bytes())},
    }
    (a.out.parent / "input_manifest.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(meta, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
