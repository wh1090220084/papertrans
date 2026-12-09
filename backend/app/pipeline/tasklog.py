"""Per-task pipeline log: one file per paper, next to its artifacts.

``logs/api.log`` answers "what is the service doing right now"; this file answers
"what happened to *this* paper" — stage durations, VRAM at every boundary, batch
timings, retries and the traceback if it died. It lives in the paper directory, so
deleting a task removes its log with it.
"""

import logging
import time
import traceback
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)


def vram_snapshot() -> dict[str, float] | None:
    """Allocated/reserved/free/total in GiB, or None when CUDA is unavailable."""
    try:
        import torch
    except ImportError:
        return None
    try:
        if not torch.cuda.is_available():
            return None
        free, total = torch.cuda.mem_get_info()
        return {
            "allocated": torch.cuda.memory_allocated() / 2**30,
            "reserved": torch.cuda.memory_reserved() / 2**30,
            "free": free / 2**30,
            "total": total / 2**30,
        }
    except Exception:  # noqa: BLE001 - diagnostics must never break a run
        return None


def format_vram(snapshot: dict[str, float] | None) -> str:
    if not snapshot:
        return "vram n/a"
    return (
        f"vram alloc={snapshot['allocated']:.1f}G "
        f"reserved={snapshot['reserved']:.1f}G "
        f"free={snapshot['free']:.1f}G"
    )


def format_seconds(seconds: float) -> str:
    if seconds < 60:
        return f"{seconds:.1f}s"
    minutes, rest = divmod(seconds, 60)
    if minutes < 60:
        return f"{int(minutes)}m{rest:04.1f}s"
    hours, minutes = divmod(int(minutes), 60)
    return f"{hours}h{minutes:02d}m{rest:04.1f}s"


class StageRecord:
    def __init__(self, name: str) -> None:
        self.name = name
        self.seconds = 0.0
        self.peak_allocated = 0.0
        self.min_free = float("inf")
        self.failed = False
        self.closed = False

    def observe(self, snapshot: dict[str, float] | None) -> None:
        if not snapshot:
            return
        self.peak_allocated = max(self.peak_allocated, snapshot["allocated"])
        self.min_free = min(self.min_free, snapshot["free"])

    def summary(self) -> str:
        flags = " FAILED" if self.failed else ""
        return (
            f"  {self.name:<12} {format_seconds(self.seconds):>9}"
            f"  peak_alloc={self.peak_allocated:.1f}G"
            f"  min_free={self.min_free:.1f}G{flags}"
        )


class TaskLog:
    """Append-only log for one translation, plus a summary at the end."""

    def __init__(self, path: Path, *, task_id: str) -> None:
        self.path = path
        self.task_id = task_id
        self.started = time.monotonic()
        self.stages: list[StageRecord] = []
        self._handle: Any = None
        self._open_since = time.monotonic()
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            # line-buffered: a wedged process still leaves the last lines on disk
            self._handle = path.open("w", encoding="utf-8", buffering=1)
        except OSError:
            logger.warning("cannot open task log %s", path, exc_info=True)
        self._write("# PaperTrans task log")
        self._write(f"task {task_id}")
        self._write(f"started {time.strftime('%Y-%m-%d %H:%M:%S')}")

    def _write(self, line: str) -> None:
        if self._handle is None:
            return
        try:
            self._handle.write(f"{time.strftime('%H:%M:%S')} {line}\n")
        except OSError:  # noqa: BLE001 - a full disk must not fail the task
            self._handle = None

    def note(self, message: str) -> None:
        self._write(message)

    def observe(self, snapshot: dict[str, float] | None) -> None:
        """Attribute a VRAM reading to the stage that is currently open."""
        for record in reversed(self.stages):
            if not record.closed:
                record.observe(snapshot)
                return

    def begin(self, name: str) -> StageRecord:
        record = StageRecord(name)
        self.stages.append(record)
        self._open_since = time.monotonic()
        snapshot = vram_snapshot()
        record.observe(snapshot)
        self._write(f"stage={name} start {format_vram(snapshot)}")
        return record

    def end(self, *, failed: bool = False) -> None:
        record = next((item for item in reversed(self.stages) if not item.closed), None)
        if record is None:
            return
        record.seconds = time.monotonic() - self._open_since
        record.failed = failed
        record.closed = True
        snapshot = vram_snapshot()
        record.observe(snapshot)
        verb = "FAILED" if failed else "done"
        self._write(
            f"stage={record.name} {verb} {format_seconds(record.seconds)} "
            f"{format_vram(snapshot)}"
        )

    @contextmanager
    def stage(self, name: str) -> Iterator[StageRecord]:
        record = self.begin(name)
        try:
            yield record
        except BaseException:
            self.end(failed=True)
            raise
        else:
            self.end()

    def failure(self, exc: BaseException) -> None:
        self._write(f"FAILED {type(exc).__name__}: {exc}")
        for line in traceback.format_exc().splitlines():
            self._write(f"  {line}")

    def close(self) -> None:
        self.end()  # closes a stage left open by an exception
        total = time.monotonic() - self.started
        self._write("")
        self._write("# summary")
        self._write(f"total {format_seconds(total)}")
        for record in self.stages:
            self._write(record.summary())
        self._write(f"finished {time.strftime('%Y-%m-%d %H:%M:%S')}")
        if self._handle is not None:
            try:
                self._handle.close()
            finally:
                self._handle = None
