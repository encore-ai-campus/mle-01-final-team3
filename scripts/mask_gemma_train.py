"""Gemma 판정 모델 학습 자료(prompt·completion)를 토큰으로 바꾸고, 답 부분만 학습하도록 표시한다.

원래 스크립트가 남아 있지 않아 12월 학습 결과 파일(masked_*.jsonl)의 구조를 보고 다시 만들었다.
입력 = 대화 템플릿(enable_thinking=False, 답 시작 표시까지) + 정답 JSON + <turn|>. 앞부분의 labels는 -100이다.
새 자료를 만들기 전에 반드시 --check로 지난 학습 612건과 모든 토큰이 같은지 확인한다.

  확인:  python scripts/mask_gemma_train.py --tokenizer <폴더> --check train.jsonl masked_train.jsonl
  생성:  python scripts/mask_gemma_train.py --tokenizer <폴더> --make train.jsonl masked_train.jsonl
"""
import argparse
import hashlib
import json
from pathlib import Path

PREFIX_END = [107, 105, 4368, 107, 100, 45518, 107, 101]  # 지난 학습 612건의 답 직전 토큰 8개
END_OF_TURN = 106


class TooLong(ValueError):
    """한 건의 길이가 한도를 넘는다."""


def read(path):
    return [json.loads(line) for line in Path(path).read_text(encoding="utf-8").splitlines() if line.strip()]


def mask(example, tokenizer, max_tokens=4096):
    """한 건을 input_ids·attention_mask·labels로 바꾼다. 형식이 다르면 조용히 넘기지 않고 멈춘다."""
    text = tokenizer.apply_chat_template(example["prompt"], tokenize=False, add_generation_prompt=True, enable_thinking=False)
    prompt = tokenizer(text, add_special_tokens=False)["input_ids"]
    if prompt[-len(PREFIX_END):] != PREFIX_END:
        raise ValueError(f"답 직전 토큰이 지난 학습과 다름: {prompt[-len(PREFIX_END):]}")
    if [item["role"] for item in example["completion"]] != ["assistant"]:
        raise ValueError("정답은 assistant 메시지 하나여야 함")
    answer = tokenizer(example["completion"][0]["content"], add_special_tokens=False)["input_ids"] + [END_OF_TURN]
    ids = prompt + answer
    if len(ids) > max_tokens:
        raise TooLong(f"{len(ids)}토큰이 한도 {max_tokens}를 넘음")
    return {"input_ids": ids, "attention_mask": [1] * len(ids), "labels": [-100] * len(prompt) + answer}


def shorten(example):
    """정답이 인용하지 않은 참고 사례 중 마지막 한 건을 입력에서 뺀다. 뺄 사례가 없으면 None. 법령 근거는 빼지 않는다."""
    data = json.loads(example["prompt"][-1]["content"])
    cited = json.loads(example["completion"][0]["content"])["caseIds"]
    spare = [no for no, item in enumerate(data["evidence"]) if item["kind"] == "CASE" and item["id"] not in cited]
    if not spare:
        return None
    removed = data["evidence"].pop(spare[-1])["id"]
    last = {**example["prompt"][-1], "content": json.dumps(data, ensure_ascii=False)}
    return {**example, "prompt": [*example["prompt"][:-1], last]}, removed


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--tokenizer", required=True, help="베이스 모델 폴더 또는 tokenizer.json이 있는 폴더")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--check", nargs=2, metavar=("원본", "지난결과"))
    mode.add_argument("--make", nargs=2, metavar=("원본", "새파일"))
    args = parser.parse_args()
    from transformers import AutoTokenizer
    tokenizer = AutoTokenizer.from_pretrained(args.tokenizer, local_files_only=True)
    source, target = args.check or args.make
    if args.make and Path(target).exists():
        raise SystemExit(f"멈춤: 이미 있는 파일이라 덮어쓰지 않음 {target}")
    rows = []
    for no, example in enumerate(read(source), 1):
        while True:
            try:
                rows.append(mask(example, tokenizer))
                break
            except TooLong as exc:
                shorter = shorten(example) if args.make else None
                if shorter is None:
                    raise SystemExit(f"멈춤: {source} {no}번째 줄: {exc}") from exc
                example, removed = shorter
                print(f"{no}번째 줄: {exc}. 참고 사례 1건을 뺌 ({removed})")
            except ValueError as exc:
                raise SystemExit(f"멈춤: {source} {no}번째 줄: {exc}") from exc
    if args.check:
        old = read(target)
        wrong = [no for no, (a, b) in enumerate(zip(rows, old), 1) if a != b]
        if wrong or len(rows) != len(old):
            raise SystemExit(f"불일치: 새로 만든 {len(rows)}건, 지난 결과 {len(old)}건, 다른 줄 {len(wrong)}건 {wrong[:10]}")
        print(f"일치: {len(rows)}건의 모든 토큰과 표시가 같음")
        return
    Path(target).write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8", newline="\n")
    print(f"저장 {len(rows)}건, 최대 {max(len(r['input_ids']) for r in rows)}토큰, "
          f"학습 토큰 {sum(x != -100 for r in rows for x in r['labels'])}개, SHA-256 {hashlib.sha256(Path(target).read_bytes()).hexdigest()}")


if __name__ == "__main__":
    main()
