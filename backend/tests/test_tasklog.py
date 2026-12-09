import time
from pathlib import Path

import pytest

from app.pipeline.tasklog import TaskLog, format_seconds


def test_task_log_records_stages_notes_and_a_summary(tmp_path: Path):
    log = TaskLog(tmp_path / "pipeline.log", task_id="task-1")
    with log.stage("rendering"):
        time.sleep(0.02)
    log.begin("ocr")
    log.note("ocr 10/71 pages")
    log.end()
    log.close()

    text = (tmp_path / "pipeline.log").read_text(encoding="utf-8")
    assert "task task-1" in text
    assert "stage=rendering start" in text
    assert "stage=rendering done" in text
    assert "ocr 10/71 pages" in text

    summary = text.split("# summary", 1)[1]
    assert "total" in summary
    assert "rendering" in summary
    assert "ocr" in summary


def test_a_failed_stage_is_marked_and_the_traceback_is_kept(tmp_path: Path):
    log = TaskLog(tmp_path / "pipeline.log", task_id="task-2")
    try:
        with log.stage("ocr"):
            raise RuntimeError("model exploded")
    except RuntimeError as exc:
        log.failure(exc)
    log.close()

    text = (tmp_path / "pipeline.log").read_text(encoding="utf-8")
    assert "stage=ocr FAILED" in text
    assert "RuntimeError: model exploded" in text
    assert "FAILED" in text.split("# summary", 1)[1]


def test_close_finishes_a_stage_that_was_left_open(tmp_path: Path):
    # The assembling stage is opened by hand and may never reach its own end().
    log = TaskLog(tmp_path / "pipeline.log", task_id="task-3")
    log.begin("assembling")
    log.close()

    summary = (tmp_path / "pipeline.log").read_text(encoding="utf-8").split("# summary", 1)[1]
    assert "assembling" in summary


def test_task_log_survives_an_unwritable_directory(tmp_path: Path):
    blocker = tmp_path / "blocked"
    blocker.write_text("not a directory", encoding="utf-8")

    log = TaskLog(blocker / "pipeline.log", task_id="task-4")
    with log.stage("rendering"):
        pass
    log.close()  # must not raise


def test_seconds_are_formatted_for_humans():
    assert format_seconds(4.25) == "4.2s"
    assert format_seconds(75) == "1m15.0s"
    assert format_seconds(3725) == "1h02m05.0s"
