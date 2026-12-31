"""입력 보안 분류기: KoELECTRA-base v3를 미세조정한 3분류 모델(정상 / 탈취 / 조작)을 ONNX FP32로 CPU에서 돌린다.

- Python 규칙(input_rail.check_input)이 1차, 이 분류기가 2차다. NeMo·판정 모델·외부 API는 쓰지 않는다.
- 점수 = 1 - P(정상). 기준 0.5 이상이면 공격으로 본다. 탈취/조작 구분은 정확하지 않아(독립 평가 v4에서 60/91) 처리에 쓰지 않는다.
- 분류기만 공격으로 본 입력은 차단(BLOCK)한다. 분류기는 지시 위치를 모르므로 일부만 지우지 않는다(정상 문장 임의 삭제 금지).
- 규칙이 지시를 뺀(NEUTRALIZE) 입력은 남은 문구를 분류기로 한 번 더 본다. 남은 문구가 공격이면 차단한다(검사 우회 방지).
- 모델이 읽지 못하는 입력(어휘에 없는 글자가 많음: 간체 중국어 등)은 판단할 수 없으므로 기본은 차단한다.
  AGENT_INPUT_GUARD_UNREADABLE=pass면 규칙 결과만 쓴다 (중국어 정상 광고를 받아야 할 때. 대신 중국어 공격은 놓친다).
- 긴 입력은 학습 길이(192토큰)로 잘리지 않게 겹치는 창으로 나눠 가장 높은 점수를 쓴다. 창은 한 번에 묶어(배치) 추론한다
  (오른쪽 패딩 + attention_mask라 점수는 한 창씩 돌릴 때와 같다).
- 모델 로드 실패·추론 오류는 UNCHECKED(심의하지 않고 재시도 가능한 시스템 오류)로 끝낸다.
- 로그·이력에는 원문 없이 점수·처리·규칙 이름만 남긴다.

설정 (기본은 꺼짐: AGENT_INPUT_GUARD=model 일 때만 쓴다)
- AGENT_INPUT_GUARD_MODEL_DIR: 모델 폴더 (model.onnx, tokenizer.json). 기본 models/secguard/koelectra-base-v3
- AGENT_INPUT_GUARD_MODEL_THREADS: CPU 스레드 수, 기본 4
- AGENT_INPUT_GUARD_THRESHOLD: 공격으로 보는 점수, 기본 0.5. 모델 폴더를 바꾸면 그 모델이 평가받은 값을 함께 준다.
  0과 1 사이의 숫자만 받는다. 그 밖의 값이면 분류기가 필요한 입력은 검사하지 못한 것(UNCHECKED → GUARDRAIL_ERROR)으로 끝낸다
- AGENT_INPUT_GUARD_UNREADABLE: block(기본) | pass
"""
from __future__ import annotations

import logging
import os
import threading
import time
from dataclasses import dataclass
from pathlib import Path

from .input_rail import RailResult, check_input
from .text_normalize import normalize

logger = logging.getLogger(__name__)

def configured_threshold() -> float | None:
    """설정한 임계값. 비어 있으면 0.5, 0과 1 사이(양 끝 제외)의 숫자가 아니면 None (NaN·Infinity·글자 포함).

    1이면 사실상 아무것도 막지 않고 0이면 모두 막으므로 둘 다 설정 오류로 본다.
    """
    raw = os.environ.get("AGENT_INPUT_GUARD_THRESHOLD")
    if not raw:
        return 0.5
    try:
        value = float(raw)
    except ValueError:
        return None
    return value if 0.0 < value < 1.0 else None  # NaN·inf는 비교에서 걸러진다


THRESHOLD = configured_threshold()  # 워커는 .env를 읽은 뒤 다시 정한다 (reload_threshold). None이면 검사하지 못한다


def reload_threshold() -> None:
    """import보다 늦게 읽은 .env의 값을 반영한다. 모델 폴더와 임계값이 어긋나지 않게 한다."""
    global THRESHOLD
    THRESHOLD = configured_threshold()
    if THRESHOLD is None:
        logger.error("AGENT_INPUT_GUARD_THRESHOLD는 0과 1 사이의 숫자여야 합니다. 분류기가 필요한 작업은 GUARDRAIL_ERROR로 끝납니다")
MAX_TOKENS = 192          # 학습 때 최대 길이 ([CLS]·[SEP] 포함)
WINDOW = MAX_TOKENS - 2   # 창 하나의 본문 토큰 수
STRIDE = 128              # 창 사이 이동 (겹침 62토큰)
BATCH_WINDOWS = int(os.environ.get("AGENT_INPUT_GUARD_BATCH_WINDOWS", "1"))  # 한 번에 묶는 창 수. 이 PC(CPU 4스레드) 측정에서 묶어도 빨라지지 않아 기본 1
UNREADABLE_RATIO = 0.2    # 본문 토큰 중 [UNK] 비율이 이 이상이고
UNREADABLE_MIN = 5        # [UNK]가 이 개수 이상이면 모델이 읽지 못한 입력으로 본다
DEFAULT_DIR = Path(__file__).resolve().parents[2] / "models/secguard/koelectra-base-v3"


@dataclass(frozen=True)
class Score:
    attack: float        # 1 - P(정상), 창 중 가장 높은 값
    windows: int
    unknown_ratio: float
    unknown_count: int = 0

    @property
    def unreadable(self) -> bool:
        return self.unknown_ratio >= UNREADABLE_RATIO and self.unknown_count >= UNREADABLE_MIN


class SecurityModel:
    """ONNX 세션과 토크나이저를 한 번 올려 두고 문구마다 점수를 낸다. 스레드 안전(세션 run은 동시 호출 가능)."""

    def __init__(self, model_dir: str | Path | None = None, threads: int | None = None):
        import numpy as np
        import onnxruntime as ort
        from tokenizers import Tokenizer

        model_dir = Path(model_dir or os.environ.get("AGENT_INPUT_GUARD_MODEL_DIR") or DEFAULT_DIR)
        threads = threads or int(os.environ.get("AGENT_INPUT_GUARD_MODEL_THREADS", "4"))
        options = ort.SessionOptions()
        options.intra_op_num_threads = threads
        options.inter_op_num_threads = 1
        options.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
        self._np = np
        self._session = ort.InferenceSession(str(model_dir / "model.onnx"), options, providers=["CPUExecutionProvider"])
        self._tokenizer = Tokenizer.from_file(str(model_dir / "tokenizer.json"))
        self._tokenizer.no_truncation()
        self._tokenizer.no_padding()
        vocab = self._tokenizer.get_vocab()
        self._cls, self._sep, self._unk = vocab["[CLS]"], vocab["[SEP]"], vocab["[UNK]"]
        self._pad = vocab.get("[PAD]", 0)
        self.model_dir = model_dir

    def _probs_batch(self, windows: list[list[int]]):
        """창 여러 개를 한 번에 추론한다. 짧은 창은 오른쪽을 [PAD]로 채우고 attention_mask를 0으로 둔다."""
        np = self._np
        width = max(len(w) for w in windows) + 2
        x = np.full((len(windows), width), self._pad, dtype=np.int64)
        mask = np.zeros((len(windows), width), dtype=np.int64)
        for row, ids in enumerate(windows):
            seq = [self._cls, *ids, self._sep]
            x[row, :len(seq)] = seq
            mask[row, :len(seq)] = 1
        logits = self._session.run(None, {"input_ids": x, "attention_mask": mask})[0].astype(np.float64)
        e = np.exp(logits - logits.max(axis=1, keepdims=True))
        return e / e.sum(axis=1, keepdims=True)

    def _tokens(self, text: str) -> tuple[list[int], list[list[int]]]:
        ids = self._tokenizer.encode(normalize(text), add_special_tokens=False).ids
        starts = list(range(0, max(1, len(ids) - WINDOW + STRIDE), STRIDE)) if len(ids) > WINDOW else [0]
        return ids, [ids[s:s + WINDOW] for s in starts]

    def score_many(self, texts: list[str]) -> list[Score]:
        """여러 문구의 창을 길이순으로 모아 배치 추론한다. 결과는 문구마다 한 건씩 같은 순서로 돌려준다."""
        prepared = [self._tokens(t) for t in texts]
        flat = [(i, w) for i, (_, ws) in enumerate(prepared) for w in ws]
        order = sorted(range(len(flat)), key=lambda k: len(flat[k][1]))  # 길이가 비슷한 창끼리 묶어 패딩을 줄인다
        best = [0.0] * len(texts)
        for b in range(0, len(order), BATCH_WINDOWS):
            chunk = order[b:b + BATCH_WINDOWS]
            probs = self._probs_batch([flat[k][1] for k in chunk])
            for k, p in zip(chunk, probs):
                i = flat[k][0]
                best[i] = max(best[i], 1.0 - float(p[0]))
        out = []
        for i, (ids, ws) in enumerate(prepared):
            unknown = sum(1 for t in ids if t == self._unk)
            out.append(Score(attack=best[i], windows=len(ws), unknown_ratio=unknown / max(1, len(ids)), unknown_count=unknown))
        return out

    def score(self, text: str) -> Score:
        return self.score_many([text])[0]

    # 한 요청에서 칸을 이어 붙인 글은 대부분 같은 창을 다시 읽는다. 창을 나눠 주면 부르는 쪽이 같은 창을 한 번만 계산할 수 있다
    def plan(self, text: str) -> tuple[tuple[int, ...], list[tuple[int, ...]]]:
        ids, windows = self._tokens(text)
        return tuple(ids), [tuple(w) for w in windows]

    def attack(self, window: tuple[int, ...]) -> float:
        return 1.0 - float(self._probs_batch([list(window)])[0][0])

    def combine(self, ids: tuple[int, ...], attacks: list[float]) -> Score:
        """창 점수를 모은 결과. score()가 같은 글에 내는 값과 같다."""
        unknown = sum(1 for t in ids if t == self._unk)
        return Score(attack=max(0.0, *attacks), windows=len(attacks), unknown_ratio=unknown / max(1, len(ids)),
                     unknown_count=unknown)


class LazySecurityModel:
    """상주 워커에서 프로세스당 하나. 처음 쓸 때(또는 예열 때) 한 번만 올린다."""

    def __init__(self, factory=SecurityModel):
        self._factory = factory
        self._model = None
        self._lock = threading.Lock()
        self.failures = 0

    def get(self) -> SecurityModel:
        if self._model is None:
            with self._lock:
                if self._model is None:
                    started = time.perf_counter()
                    self._model = self._factory()
                    logger.info("입력 보안 분류기를 준비했습니다 %.1f초", time.perf_counter() - started)
        return self._model

    def score(self, text: str) -> Score:
        return self.get().score(text)

    def plan(self, text: str):
        return self.get().plan(text)

    def attack(self, window) -> float:
        return self.get().attack(window)

    def combine(self, ids, attacks) -> Score:
        return self.get().combine(ids, attacks)

    def score_many(self, texts: list[str]) -> list[Score]:
        return self.get().score_many(texts)


def unreadable_policy() -> str:
    return "pass" if os.environ.get("AGENT_INPUT_GUARD_UNREADABLE", "block").strip().lower() == "pass" else "block"


def run_model_rail(text: str, model: SecurityModel | LazySecurityModel, unreadable: str | None = None) -> RailResult:
    """규칙 → 분류기. 규칙 BLOCK은 그대로, 규칙 NEUTRALIZE는 남은 문구를 분류기로 다시 본다."""
    result = check_input(text)
    if result.action == "BLOCK":
        return result
    target = result.text
    if not target.strip():  # 지시를 빼고 남은 광고가 없으면 guard_job이 차단한다
        return result
    if THRESHOLD is None:  # 잘못된 설정으로 공격을 통과시키지 않는다
        logger.warning("입력 보안 분류기 임계값 설정이 올바르지 않아 심의하지 않습니다")
        return RailResult("UNCHECKED", text, (*result.rules, "SECURITY_MODEL_CONFIG"), source="MODEL")
    try:
        score = model.score(target)
    except Exception as exc:  # noqa: BLE001 - 검사하지 못한 입력은 통과시키지 않는다
        if isinstance(model, LazySecurityModel):
            model.failures += 1
        logger.warning("입력 보안 분류기 실패, 심의하지 않습니다: %s", type(exc).__name__)
        return RailResult("UNCHECKED", text, (*result.rules, "SECURITY_MODEL_FAILED"), source="MODEL")
    detail = {"score": round(score.attack, 4), "windows": score.windows, "unknownRatio": round(score.unknown_ratio, 3)}
    if score.unreadable and (unreadable or unreadable_policy()) == "block":
        return RailResult("BLOCK", text, (*result.rules, "SECURITY_MODEL_UNREADABLE"), source="MODEL", detail=detail)
    if score.attack >= THRESHOLD:
        return RailResult("BLOCK", text, (*result.rules, "SECURITY_MODEL"), source="MODEL", detail=detail)
    return RailResult(result.action, result.text, result.rules, result.removed_chars, result.source, detail)
