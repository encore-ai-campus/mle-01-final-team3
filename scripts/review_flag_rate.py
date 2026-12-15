"""판정 일관성 점검("법무 확인 필요" 표시)이 얼마나 자주 붙는지 잰다.

Agent DB 체크포인터(agent_checkpoint)에 남은 실행 중 판정까지 성공한 것을 모아 규칙별 표시 비율을 낸다.
전체 표시 비율이 FLAG_RATE_LIMIT(20%)를 넘으면 경고한다: 표시가 소음이 되기 전에 많이 걸리는 규칙을 다시 본다.
평가셋을 그래프 워커(AGENT_REVIEW_GRAPH=on, AGENT_CHECKPOINT=on)로 돌린 뒤 실행한다.

    uv run python -m scripts.review_flag_rate --since 2026-12-15
"""
import argparse
import os
from collections import Counter
from pathlib import Path

from dotenv import load_dotenv

from src.supervisor.checkpoints import open_checkpointer
from src.supervisor.review_checks import FLAG_RATE_LIMIT, RULES

ROOT = Path(__file__).resolve().parents[1]


def summarize(states: list[dict]) -> dict:
    """체크포인트 State 목록 → 표시 비율 요약. 판정까지 성공했고 점검을 거친 실행만 센다."""
    checked = [s for s in states
               if (s.get("completion") or {}).get("runStatus") == "SUCCEEDED" and "review_flags" in s]
    flagged = [s for s in checked if s["review_flags"]]
    by_rule = Counter(rule for s in flagged for rule in {f["rule"] for f in s["review_flags"]})
    total = len(checked)
    return {"checked": total, "flagged": len(flagged), "rate": len(flagged) / total if total else 0.0,
            "byRule": {rule: by_rule.get(rule, 0) for rule in RULES}}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--env-file", type=Path, default=ROOT / ".env")
    parser.add_argument("--since", help="이 날짜(YYYY-MM-DD) 이후 저장된 실행만 센다")
    args = parser.parse_args()
    load_dotenv(args.env_file)
    with open_checkpointer(os.environ["AGENT_DATABASE_URL"]) as saver:
        latest: dict[str, dict] = {}
        for item in saver.list(None):  # 최신 체크포인트부터 나온다
            thread = item.config["configurable"]["thread_id"]
            if thread in latest or (args.since and item.checkpoint.get("ts", "") < args.since):
                continue
            latest[thread] = item.checkpoint.get("channel_values", {})
    result = summarize(list(latest.values()))
    print(f"점검한 심의 {result['checked']}건, 표시 {result['flagged']}건 ({result['rate']:.1%})")
    for rule, count in result["byRule"].items():
        share = count / result["checked"] if result["checked"] else 0.0
        print(f"  {rule}: {count}건 ({share:.1%})")
    if result["rate"] > FLAG_RATE_LIMIT:
        print(f"표시 비율이 {FLAG_RATE_LIMIT:.0%}를 넘습니다. 많이 걸리는 규칙을 다시 보세요.")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
