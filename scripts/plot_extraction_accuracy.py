"""지식 추출 정확도 차트: 결함 수정 전 → 수정 후 → 검수 승인 정답 기준 최종.

- 수정 전·후(AI 초안 정답 36청크)는 docs/지식그래프/지식추출_그래프_품질검증_보고서_v0.1.md §2.4 표의 값이다.
- 최종 값은 data/data_evaluation/extraction_eval/quality_report.json(검수 승인본 extraction_gold_v1.jsonl 34청크)에서 읽는다.

실행: uv run python scripts/plot_extraction_accuracy.py
출력: docs/images/extraction_accuracy_before_after.png
"""
from __future__ import annotations

import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib import font_manager  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
REPORT = ROOT / "data" / "data_evaluation" / "extraction_eval" / "quality_report.json"
OUT = ROOT / "docs" / "images" / "extraction_accuracy_before_after.png"

METRICS = ["개체 정밀도", "개체 재현율", "관계 정밀도", "관계 재현율"]
# 보고서 §2.4 (AI 초안 정답 36청크)
BEFORE = [0.77, 0.59, 0.88, 0.46]
AFTER = [0.92, 0.96, 0.95, 0.99]

# 한 색상의 밝음 → 어두움 순서(진행 단계). 값 라벨을 모든 막대에 달아 색에만 의존하지 않는다.
COLORS = ["#86B5F0", "#2A78D6", "#173F7A"]
TEXT, MUTED, GRID = "#222222", "#666666", "#E3E3E3"


def _korean_font() -> None:
    for name in ("Malgun Gothic", "AppleGothic", "NanumGothic", "Noto Sans CJK KR"):
        if any(f.name == name for f in font_manager.fontManager.ttflist):
            plt.rcParams["font.family"] = name
            break
    plt.rcParams["axes.unicode_minus"] = False


def main() -> None:
    report = json.loads(REPORT.read_text(encoding="utf-8"))
    overall = report["overall"]
    final = [overall["entity"]["precision"], overall["entity"]["recall"],
             overall["relation"]["precision"], overall["relation"]["recall"]]
    final_chunks = overall["chunks"]

    _korean_font()
    fig, ax = plt.subplots(figsize=(10, 5.2), dpi=200)
    series = [
        ("결함 수정 전 (초안 정답)", BEFORE, "{:.2f}"),
        ("결함 D1·D2·D3 수정 후 (초안 정답)", AFTER, "{:.2f}"),
        (f"최종 (검수 승인 정답 {final_chunks}청크)", final, "{:.3f}"),
    ]
    width, gap = 0.26, 0.012
    for i, (label, values, fmt) in enumerate(series):
        xs = [m + (i - 1) * (width + gap) for m in range(len(METRICS))]
        ax.bar(xs, values, width, color=COLORS[i], label=label, zorder=2)
        for x, v in zip(xs, values):
            ax.text(x, v + 0.015, fmt.format(v), ha="center", va="bottom", fontsize=10.5, color=TEXT)

    ax.set_xticks(range(len(METRICS)), METRICS, fontsize=13, color=TEXT)
    ax.set_ylim(0, 1.1)
    ax.set_yticks([0, 0.25, 0.5, 0.75, 1.0])
    ax.yaxis.set_major_formatter(lambda v, _: f"{v:.2f}")
    ax.tick_params(axis="y", colors=MUTED, labelsize=10.5, length=0)
    ax.tick_params(axis="x", length=0)
    ax.grid(axis="y", color=GRID, linewidth=1, zorder=0)
    for side in ("top", "right", "left"):
        ax.spines[side].set_visible(False)
    ax.spines["bottom"].set_color("#BBBBBB")

    fig.suptitle("지식 추출 정확도 — 수정 전 → 수정 후 → 검수 정답 최종", x=0.012, ha="left", fontsize=17, color=TEXT)
    ax.legend(loc="lower left", bbox_to_anchor=(0, 1.02), ncol=3, frameon=False, fontsize=11.5,
              handlelength=2.2, columnspacing=1.8, labelcolor=TEXT)
    fig.text(0.012, 0.015,
             f"수정 전·후: 개발 표본 36청크, AI 초안 정답. 최종: 같은 개발 표본 중 사람 검수 승인 {final_chunks}청크"
             "(낙관적). 홀드아웃 40청크 정밀도: 구조화 1.00 · OCR 사례집 0.98",
             fontsize=9.5, color=MUTED)
    fig.tight_layout(rect=(0, 0.04, 1, 0.94))
    fig.savefig(OUT, facecolor="white")
    print(OUT)


if __name__ == "__main__":
    main()
