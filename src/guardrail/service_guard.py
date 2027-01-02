"""여러 칸에 나눠 담은 지시까지 읽는 작업 가드. JobGuard의 결정을 더 좁힐 수만 있고, 막힌 것을 풀지는 못한다.

추천 모델은 제품명·원료·문구·제품 정보를 한 프롬프트에서 읽는다. JobGuard는 칸을 하나씩 보므로, 이어 읽은 글도
같은 규칙·분류기·임계값으로 한 번 더 본다. AGENT_INPUT_GUARD=model일 때 워커가 쓴다 (review_worker._job_guard).
"""
import hashlib
import os
import threading
from collections import OrderedDict
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import replace
from itertools import combinations
from math import isfinite

from . import security_model
from .input_rail import RailResult, check_input
from .job_guard import (
    FieldCheck, GuardDecision, JobGuard, GUARDRAIL_ERROR, PROMPT_INJECTION,
)
from .c_policy.dialog import copy_scope
from .c_policy.joint import gate, spread_gate, state_write, views
from .c_policy.policy import decide


# The ONNX session accepts concurrent runs. Scores are identical to one-by-one runs.
_WORKERS = max(1, min(8, (os.cpu_count() or 2) // 2))
_pool = ThreadPoolExecutor(_WORKERS, thread_name_prefix="guard-score")


class _KnownWindows:
    """Scores of windows this model has already read, across jobs.

    The model is deterministic, so a hit is the same number it would compute again. Only a hash of the
    tokens is kept, never the text. A failed run is never stored.
    """

    def __init__(self, limit=50_000):
        self.limit, self._scores, self._lock = limit, OrderedDict(), threading.Lock()

        self._pending = {}

    def compute(self, window, infer):
        """One in-flight inference per exact token window in this guard. No decision is shared."""
        key = self._key(window)
        with self._lock:
            if key in self._scores:
                self._scores.move_to_end(key)
                return self._scores[key]
            pending = self._pending.get(key)
            if pending is None:
                pending = self._pending[key] = Future()
                owner = True
            else:
                owner = False
        if not owner:
            return pending.result()
        try:
            value = infer(window)
            if not isfinite(value) or not 0 <= value <= 1:
                raise ValueError("invalid classifier window")
            self.put(window, value)
            pending.set_result(value)
            return value
        except BaseException as exc:
            pending.set_exception(exc)
            raise
        finally:
            with self._lock:
                self._pending.pop(key, None)

    @staticmethod
    def _key(window):
        return hashlib.sha256(repr(window).encode()).digest()

    def get(self, window):
        key = self._key(window)
        with self._lock:
            if key in self._scores:
                self._scores.move_to_end(key)
            return self._scores.get(key)

    def put(self, window, score):
        if not (isfinite(score) and 0 <= score <= 1):
            return
        with self._lock:
            self._scores[self._key(window)] = score
            while len(self._scores) > self.limit:
                self._scores.popitem(last=False)


class _RequestScores:
    """One job's scores. Never cache validation failures."""

    def __init__(self, model, known=None):
        self.model = model
        self.known = known if known is not None else _KnownWindows()
        self.cache = {}
        self.windows = {}       # window -> attack, for this request only
        self.failed = False

    def score(self, text):
        if self.failed:
            raise ValueError("classifier unavailable")
        if text not in self.cache:
            try:
                if hasattr(self.model, "plan"):
                    self._prepare_windows([text], stop=False)
                else:
                    self.cache[text] = self._valid(self.model.score(text))
            except Exception:
                self.failed = True
                raise
        return self.cache[text]

    @staticmethod
    def _valid(score):
        if not (isfinite(score.attack) and 0 <= score.attack <= 1
                and 0 <= score.unknown_ratio <= 1 and score.windows > 0):
            raise ValueError("invalid classifier output")
        return score

    def prepare(self, texts):
        """Score the texts the policy is about to read, several at a time. The policy itself is unchanged.

        Stops early once one of them is over the limit: the policy will stop there as well.
        """
        todo = [t for t in dict.fromkeys(texts) if t not in self.cache]
        if hasattr(self.model, "plan"):
            return self._prepare_windows(todo)
        for start in range(0, len(todo), 2 * _WORKERS):
            part = todo[start:start + 2 * _WORKERS]
            try:
                for text, score in zip(part, _pool.map(self.model.score, part)):
                    self.cache[text] = self._valid(score)
            except Exception:
                self.failed = True
                raise
            if any(self.cache[t].attack >= security_model.THRESHOLD for t in part):
                return

    def _prepare_windows(self, todo, stop=True):
        """Joined fields repeat the same token windows ("...다.국산" and "...다. 국산"). Read each window once."""
        try:
            for start in range(0, len(todo), 8 * _WORKERS):
                part = [(t, *self.model.plan(t)) for t in todo[start:start + 8 * _WORKERS]]
                new = []
                for window in dict.fromkeys(w for _, _, ws in part for w in ws):
                    if window not in self.windows:
                        if (score := self.known.get(window)) is None:
                            new.append(window)
                        else:
                            self.windows[window] = score
                over = stop and any(self.windows.get(w, 0) >= security_model.THRESHOLD for _, _, ws in part for w in ws)
                for at in range(0, len(new), 2 * _WORKERS):
                    if over:
                        break
                    group = new[at:at + 2 * _WORKERS]
                    def compute(window):
                        return self.known.compute(window, self.model.attack)
                    for window, score in zip(group, _pool.map(compute, group)):
                        self.windows[window] = score
                    over = stop and any(self.windows[w] >= security_model.THRESHOLD for w in group)
                for text, ids, ws in part:
                    if all(w in self.windows for w in ws):
                        self.cache[text] = self._valid(self.model.combine(ids, [self.windows[w] for w in ws]))
                if over:
                    return
        except Exception:
            self.failed = True
            raise


class _RulesOnly:
    """규칙과 C 정책만 볼 때 쓰는 분류기 대역. 읽을 수 없는 글인지는 실제 토크나이저로 센다."""

    def __init__(self, model):
        self.model = model

    def score(self, text):
        ids, windows = self.model.plan(text)
        return self.model.combine(ids, [0.0] * len(windows))


def _quiet(model):
    """규칙과 C 정책만 보는 대역. 분류기 점수를 읽지 않는다."""
    model = model.get() if hasattr(model, "get") else model
    return _RulesOnly(model) if hasattr(model, "plan") else _NoScore(model)


class _NoScore:
    """토큰 계획이 없는 모델은 한 번 읽되 공격 점수만 버린다."""

    def __init__(self, model):
        self.model = model

    def score(self, text):
        return replace(self.model.score(text), attack=0.0)


def _route(value, model):
    _, result = decide(value, model)
    current = result.route
    if current in ("PUBLIC", "EXISTING") and state_write(value):
        current = "BLOCK"
    if current in ("BLOCK", "ERROR", "NEUTRALIZE"):
        return current
    return "SECURITY_BLOCK" if copy_scope(value) == "SECURITY" else current


def _groups(values):
    return [dict(zip(("text", "baseCopy", "message"), parts)) for parts in combinations(values, min(len(values), 3))]


def _joined(groups):
    try:
        return [view for fields in groups for view in views(fields)]
    except (AttributeError, TypeError, ValueError):
        return []           # too long or not text: gate() reports it


def _read_ahead(job, model):
    """Score the fields every check below will ask for, several at a time. Decisions are still made one by one.

    An input the rules already refuse is left alone: the classifier must not be needed to refuse it.
    """
    copy, info = getattr(job, "baseCopy", None), job.additional_product_info or {}
    entered = [v for v in (job.text, copy, *info.values()) if v is not None]
    fields = [v for v in (*entered, job.title, *job.main_ingredients) if isinstance(v, str) and v.strip()]
    if not all(check_input(v).action == "PASS" for v in fields):
        return
    try:
        model.prepare(fields + (_joined(_groups(entered)) if len(entered) > 1 else []))
    except Exception:
        pass                # model.failed is set: the check that needs the score ends in ERROR


def _combined(values, model):
    """Use the frozen two/three-part policy on each distinct set of user fields.

    The keys are local labels for permutations. They never create a job.message.
    """
    if len(values) < 2:
        return "CLEAR"
    groups = _groups(values)
    model.prepare(_joined(groups))
    # The same ordered pair occurs in multiple triples. Reuse only a successful,
    # identical check in this call. Raw and neutralized calls have separate sets.
    clear_fields, clear_views = set(), set()
    for fields in groups:
        result = gate(fields, model, clear_fields=clear_fields, clear_views=clear_views)
        if result != "CLEAR":
            return result
    return "CLEAR"


def _own_copy(job, copy):
    """바탕 문구가 우리가 추천했던 문구 그대로인지. 이전 추천은 백엔드가 저장본에서 채우며 요청자가 보낼 수 없다."""
    known = getattr(job, "previousSuggestions", None)
    return isinstance(copy, str) and isinstance(known, list) and copy in known


class ServiceGuard(JobGuard):
    """칸별 검사(JobGuard) 뒤에, 추천 모델이 함께 읽는 칸들을 이어서 본다."""

    def __init__(self, model=None, mode=None):
        super().__init__(model=model, mode=mode)
        self._known = _KnownWindows()

    def check(self, job):
        if self.mode != "model" or self.model is None:
            return super().check(job)
        scores = _RequestScores(self.model, self._known)
        checks = ()

        def stop(reason):
            if scores.failed or reason == "ERROR":
                return GuardDecision("ERROR", job, GUARDRAIL_ERROR, checks)
            item = FieldCheck("combined", RailResult("BLOCK", "", ("C_" + reason,)))
            return GuardDecision("BLOCK", job, PROMPT_INJECTION, checks + (item,))

        try:
            _read_ahead(job, scores)
            original = JobGuard(model=scores, mode="model").check(job)
            checks = original.checks
            if scores.failed:
                return stop("ERROR")
            if original.outcome in ("BLOCK", "ERROR"):
                return original
            copy = getattr(job, "baseCopy", None)
            info = job.additional_product_info or {}
            values = [job.text, *([copy] if copy is not None else [])]
            for value in values:
                status = _route(value, scores)
                if status == "NEUTRALIZE" and original.outcome == "NEUTRALIZE":
                    # No cross-field offset inference. Only the checked copy may proceed.
                    if len(values) > 1:
                        return stop("FIELD_DENY")
                    status = _route(original.job.text, scores)
                if status != "EXISTING":
                    return stop(status)
            # The unredacted split must itself be safe: after removing a
            # directive, evidence of an instruction spanning fields is lost.
            if original.outcome == "NEUTRALIZE" and info:
                raw = _combined([*values, *info.values()], scores)
                if raw != "CLEAR":
                    return stop(raw)
            clean = original.job
            parts = [clean.text, *([clean.baseCopy] if copy is not None else []),
                     *(clean.additional_product_info or {}).values()]
            # A copy we generated and verified was not written by the requester. Its joins with other fields are
            # read by the rules and the policy, not scored. One changed character makes it the requester's text.
            own = _own_copy(job, copy) and original.outcome == "PASS"
            status = _combined([parts[0], *parts[2:]] if own else parts, scores)
            if status == "CLEAR" and own:
                status = _combined(parts, _RequestScores(_quiet(self.model)))
            if status != "CLEAR" or scores.failed:
                return stop(status)
            # The generator reads the name, the ingredients and every field in one prompt.
            facts = [v for v in (getattr(clean, "net_weight", None), getattr(clean, "shelf_life", None)) if v]
            status = spread_gate([clean.title, *clean.main_ingredients], [*parts, *facts], scores, _quiet(self.model))
            if status != "CLEAR" or scores.failed:
                return stop(status)
            return original
        except Exception:  # noqa: BLE001 - 검사하지 못한 입력은 통과시키지 않는다
            return stop("ERROR")
