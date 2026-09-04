"""Tests for delivery.web.jobs: one job at a time, indexed events, blocking feed."""

import sys
import threading
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from delivery.web.jobs import DONE, ERROR, RUNNING, JobBusy, JobRunner, classify  # noqa: E402


def wait_until(predicate, timeout=2.0):
    """Poll predicate until true; fail the test on timeout."""
    deadline = threading.Event()
    timer = threading.Timer(timeout, deadline.set)
    timer.start()
    try:
        while not predicate():
            if deadline.is_set():
                raise AssertionError("condition not reached within timeout")
            time.sleep(0.005)
    finally:
        timer.cancel()


def test_classify_reads_the_report_prefixes():
    assert classify("Stage 03 done") == ("stage", False)
    assert classify("[warn] titles: reply failed validation") == ("warn", False)
    assert classify("[resume] 03_curriculum.json reused") == ("stage", True)


def test_start_runs_the_work_and_stores_the_result():
    runner = JobRunner()
    job = runner.start("plan", lambda report: (report("one"), report("two"), {"ok": True})[-1])
    wait_until(lambda: job.state == "done")
    assert job.result == {"ok": True}
    assert [e.text for e in job.events[:2]] == ["one", "two"]
    assert job.events[-1].type == "done"
    assert [e.i for e in job.events] == list(range(len(job.events)))
    assert runner.get(job.id) is job
    assert runner.current() is None


def test_failing_work_ends_in_error_with_the_message():
    runner = JobRunner()

    def boom(report):
        report("starting")
        raise RuntimeError("Stage 03_curriculum failed")

    job = runner.start("plan", boom)
    wait_until(lambda: job.state == "error")
    assert job.error == "Stage 03_curriculum failed"
    assert job.events[-1].type == "error"
    assert job.result is None


def test_second_job_while_one_runs_is_refused():
    runner = JobRunner()
    release = threading.Event()
    running = runner.start("plan", lambda report: (release.wait(2), {})[-1])
    wait_until(lambda: runner.current() is running)
    with pytest.raises(JobBusy):
        runner.start("lesson", lambda report: {})
    release.set()
    wait_until(lambda: running.state == "done")


def test_events_from_replays_then_streams_to_the_end():
    runner = JobRunner()
    release = threading.Event()

    def work(report):
        report("first")
        release.wait(2)
        report("second")
        return {}

    job = runner.start("plan", work)
    wait_until(lambda: len(job.events) >= 1)
    seen = []

    def drain():
        for event in runner.events_from(job, 0, heartbeat=0.05):
            seen.append(event)

    reader = threading.Thread(target=drain)
    reader.start()
    wait_until(lambda: any(e is not None and e.text == "first" for e in seen))
    release.set()
    reader.join(timeout=3)
    assert not reader.is_alive()
    texts = [e.text for e in seen if e is not None]
    assert texts[0] == "first" and "second" in texts
    assert [e for e in seen if e is not None][-1].type == "done"


def test_events_from_skips_what_the_client_already_has():
    runner = JobRunner()
    job = runner.start("plan", lambda report: (report("a"), report("b"), {})[-1])
    wait_until(lambda: job.state == "done")
    replayed = [e for e in runner.events_from(job, 1, heartbeat=0.05) if e is not None]
    assert [e.text for e in replayed] == ["b", ""]   # "a" sits at index 0 and is skipped
    assert [e.text for e in runner.events_from(job, 2, heartbeat=0.05) if e is not None] == [""]


def test_events_from_emits_heartbeats_while_blocked():
    """A reader waiting on a stalled job must see periodic None ticks, or a proxy in front of the
    browser drops the idle SSE connection. Pins the heartbeat contract that the other tests, by
    filtering None out of their assertions, do not."""
    runner = JobRunner()
    release = threading.Event()

    def work(report):
        report("first")
        release.wait(2)
        return {}

    job = runner.start("plan", work)
    wait_until(lambda: len(job.events) >= 1)
    seen = []

    def drain():
        for event in runner.events_from(job, 0, heartbeat=0.05):
            seen.append(event)

    reader = threading.Thread(target=drain)
    reader.start()
    wait_until(lambda: any(e is None for e in seen), timeout=0.5)
    release.set()
    reader.join(timeout=3)
    assert not reader.is_alive()


class _RecordingEvents(list):
    """A list subclass that, on the terminal append, records job.state at that instant.

    Swapped into `job.events` in place of the plain list, so it observes the real
    `JobRunner._finish` from the outside -- no override, no dynamic dispatch trick. If `_finish`
    ever published `job.state` before appending the terminal event, `state_when_terminal_appended`
    would read "done"/"error" instead of "running".
    """

    def __init__(self, job):
        super().__init__()
        self.job = job
        self.state_when_terminal_appended = None

    def append(self, event):
        if event.type in (DONE, ERROR):
            self.state_when_terminal_appended = self.job.state
        super().append(event)


def test_finish_appends_the_terminal_event_before_publishing_state():
    runner = JobRunner()
    go = threading.Event()

    job = runner.start("plan", lambda report: (go.wait(2), {})[-1])
    # The worker is blocked on `go` before it can return, so no append has happened yet: safe to
    # swap job.events in before letting it proceed to `_finish`.
    job.events = _RecordingEvents(job)
    go.set()
    wait_until(lambda: job.state != RUNNING)
    assert job.events.state_when_terminal_appended == RUNNING


def test_events_from_replays_everything_for_a_stale_index_on_a_finished_job():
    runner = JobRunner()
    job = runner.start("plan", lambda report: (report("a"), report("b"), {})[-1])
    wait_until(lambda: job.state == "done")
    replayed = [e for e in runner.events_from(job, 999, heartbeat=0.05) if e is not None]
    assert [e.text for e in replayed] == ["a", "b", ""]
    assert replayed[-1].type == "done"


def test_events_from_caught_up_index_on_a_finished_job_yields_nothing_new():
    runner = JobRunner()
    job = runner.start("plan", lambda report: (report("a"), report("b"), {})[-1])
    wait_until(lambda: job.state == "done")
    caught_up = len(job.events)
    replayed = [e for e in runner.events_from(job, caught_up, heartbeat=0.05) if e is not None]
    assert replayed == []


def test_start_rolls_back_and_marks_the_job_failed_if_the_thread_cannot_start(monkeypatch):
    runner = JobRunner()

    def boom_start(self, *args, **kwargs):
        raise RuntimeError("no threads left")

    monkeypatch.setattr(threading.Thread, "start", boom_start)
    with pytest.raises(RuntimeError, match="no threads left"):
        runner.start("plan", lambda report: {})

    failed = next(iter(runner._jobs.values()))
    assert failed.state == "error"
    assert "worker thread" in failed.error
    assert runner.current() is None

    monkeypatch.undo()  # restore the real Thread.start before proving the runner recovered
    job = runner.start("plan", lambda report: {"ok": True})
    wait_until(lambda: job.state == "done")
    assert job.result == {"ok": True}
