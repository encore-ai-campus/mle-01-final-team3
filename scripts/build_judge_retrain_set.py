"""지난 학습 자료(train.jsonl 550건)에 승인된 새 예시를 서비스와 같은 검색 결과로 바꿔 이어 붙인다.

  1) 변환:  uv run python scripts/build_judge_retrain_set.py --convert model_train_addon_nutrient_v1.jsonl --index-version <색인 버전>
  2) 합치기: uv run python scripts/build_judge_retrain_set.py --merge <지난 train.jsonl>
결과는 tmp/finetune/retrain/ 아래에 쓴다(Git 제외). 이미 변환한 예시는 건너뛰고 남은 것만 한다.
검색에 정답 법령이 나오지 않은 예시는 그 법령을 입력에 넣어 쓴다(2026-12-30 결정). 넣은 목록은 매니페스트의
goldInserted에 남긴다. 이 예시들은 서비스가 실제로 만드는 입력과 다르다.
제품 정보(productFacts)가 있는 예시는 모델 입력에도 그 값을 넣는다. 검색에는 OpenAI(guarded_v17_llm)와 Neo4j를 쓴다.
"""
import argparse
import hashlib
import json
import random
import sys
import time
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
DATA, OUT = ROOT / "data/data_evaluation", ROOT / "tmp/finetune/retrain"
ADDONS = ("model_train_addon_v1", "model_train_addon_facts_v1", "model_train_addon_nutrient_v1", "model_train_addon_contrast_v1")
OLD_ROWS = 550


def write(path, rows):
    path.write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows), encoding="utf-8", newline="\n")


def user_data(example):
    return json.loads(example["prompt"][1]["content"])


def with_gold(search, row, chunks, registry, annex1):
    """검색 결과에 없는 정답 법령을 앞쪽 다섯 자리 중 한 곳에 넣는다. 자리가 늘 같으면 모델이 위치를 외울 수 있다."""
    from src.model import build_finetune_data as B
    from src.retrieval.evidence_notes import evidence_notes
    found, results = {item.result_id for item in search.results}, list(search.results)
    added = [value for value in B.gold_evidence_ids(row) if value not in found]
    for value in added:
        item = B.evidence_from_chunk(value, chunks[value.split(":", 1)[1]], registry, annex1)
        if item.evidence_type != "LEGAL_PROVISION":
            raise SystemExit(f"멈춤: 법령이 아닌 정답 근거는 넣지 않음 {row['id']} {value}")
        item = item.model_copy(update={"conditions": [*item.conditions, *evidence_notes(item.chunk_id)]})
        laws = sum(r.evidence_type == "LEGAL_PROVISION" for r in results)
        results.insert(random.Random(f"{row['id']}{value}").randint(0, min(4, laws)), item)
    return search.model_copy(update={"results": results}), added


def convert(name, index_version):
    from dotenv import load_dotenv
    load_dotenv(ROOT / ".env")
    from scripts.build_judge_train_facts import add_facts
    from src.model import build_finetune_data as B
    from src.retrieval.search_evidence import initialize_search, search_evidence
    from src.supervisor.review_worker import DEFAULT_LEGAL_STRATEGY

    source = DATA / name
    labels = {row["id"]: row for row in B.read_jsonl(source)}
    out, info = OUT / source.name, OUT / f"{source.stem}.manifest.json"
    before = [json.loads(line) for line in out.read_text(encoding="utf-8").splitlines()] if out.exists() else []
    old = json.loads(info.read_text(encoding="utf-8")) if before else {"ids": [], "goldInserted": {}}
    todo = [row for case, row in labels.items() if case not in old["ids"]]
    if not todo:
        print(f"{name}: 이미 모두 변환함 ({len(before)}건)")
        return
    OUT.mkdir(parents=True, exist_ok=True)
    rest = OUT / f"{source.stem}.todo.jsonl"
    write(rest, todo)
    chunks = B.load_chunks(B.DEFAULT_CHUNKS, {v.split(":", 1)[1] for row in todo for v in B.gold_evidence_ids(row)})
    registry, inserted, search_only = B.load_registry(B.DEFAULT_REGISTRY), {}, B.retrieved_search

    def retrieved(row, search_fn, annex1):
        search, added = with_gold(search_only(row, search_fn, annex1), row, chunks, registry, annex1)
        if added:
            inserted[row["id"]] = added
        return search

    B.retrieved_search = retrieved
    initialize_search(index_version, graph_expansion=True, legal_strategy=DEFAULT_LEGAL_STRATEGY, retriever="neo4j_fused")
    started = time.time()
    examples, manifest = B.build(rest, B.DEFAULT_CHUNKS, B.DEFAULT_REGISTRY, "retrieved", False, search_evidence, "train",
                                 provenance={"indexVersion": index_version, "legalStrategy": DEFAULT_LEGAL_STRATEGY,
                                             "retriever": "neo4j_fused", "sourceCommit": B.source_commit()})
    for example, case in zip(examples, manifest["ids"], strict=True):
        if labels[case]["productFacts"]:
            add_facts(example, labels[case])
        data = user_data(example)
        if data["text"] != labels[case]["text"] or not set(labels[case]["productFacts"]) <= set(data["productFacts"]):
            raise SystemExit(f"멈춤: 광고 문구나 제품 정보가 모델 입력과 다름 {case}")
    rest.unlink()
    examples = before + examples
    manifest |= {"gold": str(source.relative_to(ROOT)), "goldSha256": hashlib.sha256(source.read_bytes()).hexdigest(),
                 "ids": old["ids"] + manifest["ids"], "goldInserted": {**old.get("goldInserted", {}), **inserted}}
    write(out, examples)
    info.write_text(json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8")
    counts = [len(user_data(example)["evidence"]) for example in examples]
    print(f"{name}: {len(examples)}/{len(labels)}건 변환, 정답 법령을 넣은 것 {len(manifest['goldInserted'])}건, {time.time() - started:.0f}초, 근거 {min(counts)}~{max(counts)}개, "
          f"제품 정보 있는 입력 {sum(bool(user_data(e)['productFacts']) for e in examples)}건")
    for item in manifest["skipped"]:
        print(f"  제외 {item['id']}: {item['reason']}")


def merge(old_path):
    old = [json.loads(line) for line in old_path.read_text(encoding="utf-8").splitlines() if line.strip()]
    if len(old) != OLD_ROWS:
        raise SystemExit(f"멈춤: 지난 학습 자료가 {OLD_ROWS}건이 아님 ({len(old)}건)")
    missing = [name for name in ADDONS if not (OUT / f"{name}.jsonl").exists()]
    if missing:
        raise SystemExit(f"멈춤: 아직 변환하지 않은 예시 {missing}")
    new = [json.loads(line) for name in ADDONS for line in (OUT / f"{name}.jsonl").read_text(encoding="utf-8").splitlines()]
    if {e["prompt"][0]["content"] for e in old} != {e["prompt"][0]["content"] for e in new}:
        raise SystemExit("멈춤: 지난 자료와 새 예시의 시스템 문구가 다름")
    rows = old + new
    prompts = Counter(json.dumps(e["prompt"], ensure_ascii=False) for e in rows)
    if max(prompts.values()) > 1:
        raise SystemExit("멈춤: 입력이 똑같은 학습 예시가 있음")
    random.Random(42).shuffle(rows)
    target = OUT / "train.jsonl"
    write(target, rows)
    kinds = Counter(json.loads(e["completion"][0]["content"])["decision"] for e in rows)
    print(f"합계 {len(rows)}건 (지난 {len(old)} + 새 {len(new)}), {dict(kinds)}, SHA-256 {hashlib.sha256(target.read_bytes()).hexdigest()}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--convert", metavar="예시파일")
    parser.add_argument("--index-version")
    parser.add_argument("--merge", type=Path, metavar="지난train")
    args = parser.parse_args()
    if args.convert and args.index_version:
        convert(args.convert, args.index_version)
    elif args.merge:
        merge(args.merge)
    else:
        parser.error("--convert와 --index-version, 또는 --merge가 필요합니다")
