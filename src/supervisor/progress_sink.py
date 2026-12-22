"""검색기·워커의 진행 기록에 순번(seq)을 붙여 백엔드로 보낸다 (docs/백엔드/실시간_경로추적_진행기록_계약.md).

- 검색기는 on_progress(event)로 기록을 넘기기만 한다. 이 객체가 그 on_progress다.
- 순번은 1부터, 한 실행에 최대 300건. 넘는 기록은 세기만 하고 보내지 않는다.
- 보내기는 별도 스레드가 받은 순서대로 묶어서(최대 20건) 한다. 실패하면 한 번 더 보내 보고, 그래도 안 되면 버린다.
- 어떤 오류도 심의를 멈추지 않는다 (계약 규칙 1). 백엔드가 이 주소를 모르면(404·405) 그 실행의 전송을 멈춘다.
"""
import logging
import queue
import threading
import time
from collections.abc import Callable

from src.retrieval.progress import MAX_EVENTS, make_event
from src.guardrail.output_privacy import protect_report

logger = logging.getLogger(__name__)
SendEvents = Callable[[str, list[dict]], None]  # (runId, [기록]) → 백엔드 전송. 실패면 예외
_STOP = object()


class ProgressSink:
    def __init__(self, run_id: str, send: SendEvents, *, limit: int = MAX_EVENTS, batch_size: int = 20,
                 retries: int = 1, retry_delay: float = 0.2):
        self.run_id, self._send = run_id, send
        self.limit, self.batch_size, self.retries, self.retry_delay = limit, batch_size, retries, retry_delay
        self.seq = 0
        self.over_limit = 0
        self.failed = 0
        self._disabled = False
        self._lock = threading.Lock()
        self._queue: queue.Queue = queue.Queue()
        self._thread = threading.Thread(target=self._loop, name=f"progress-{run_id}", daemon=True)
        self._thread.start()

    def __call__(self, event: dict) -> None:
        """on_progress. 검색기가 만든 기록 한 건을 받는다."""
        try:
            if protect_report(event) != event:
                return
            with self._lock:
                if self._disabled:
                    return
                if self.seq >= self.limit:
                    self.over_limit += 1
                    return
                self.seq += 1
                self._queue.put({"seq": self.seq, **event})
        except Exception as exc:  # noqa: BLE001 - 계약 규칙 1
            logger.warning("progress event dropped runId=%s error_type=%s", self.run_id, type(exc).__name__)

    def emit(self, step: str, status: str = "DONE", *, kind: str | None = None, data: dict | None = None) -> None:
        """워커가 직접 남기는 기록 (ACCEPTED·JUDGING·JUDGED)."""
        try:
            self(make_event(step, status, kind=kind, data=data))
        except Exception as exc:  # noqa: BLE001
            logger.warning("progress event dropped runId=%s error_type=%s", self.run_id, type(exc).__name__)

    def close(self, timeout: float = 5.0) -> None:
        """남은 기록을 보내고 끝낸다. 완료 통지 전에 불러서 화면이 판정 기록을 먼저 받게 한다."""
        if not self._thread.is_alive():
            return
        self._queue.put(_STOP)
        self._thread.join(timeout)
        if self.over_limit:
            logger.warning("progress events over limit runId=%s dropped=%d", self.run_id, self.over_limit)

    def _loop(self) -> None:
        while True:
            item = self._queue.get()
            if item is _STOP:
                return
            batch, stop = [item], False
            while len(batch) < self.batch_size:
                try:
                    more = self._queue.get_nowait()
                except queue.Empty:
                    break
                if more is _STOP:
                    stop = True
                    break
                batch.append(more)
            self._deliver(batch)
            if stop:
                return

    def _deliver(self, batch: list[dict]) -> None:
        if self._disabled:
            return
        for attempt in range(self.retries + 1):
            try:
                self._send(self.run_id, batch)
                return
            except Exception as exc:  # noqa: BLE001 - 전송 실패는 기록만 잃는다
                status = getattr(getattr(exc, "response", None), "status_code", None)
                if status in (404, 405):
                    with self._lock:
                        self._disabled = True
                    logger.warning("progress events disabled runId=%s HTTP %s", self.run_id, status)
                    return
                if attempt < self.retries:
                    time.sleep(self.retry_delay)
                    continue
                self.failed += len(batch)
                logger.warning("progress events not delivered runId=%s seq=%s-%s error_type=%s", self.run_id,
                               batch[0].get("seq"), batch[-1].get("seq"), type(exc).__name__)
