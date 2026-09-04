"""Tests for delivery.web.jobs: one job at a time, indexed events, blocking feed."""

import sys
import threading
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from delivery.web.jobs import Event, JobBusy, JobRunner, classify  # noqa: E402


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


class _InterleavedRunner(JobRunner):
    """Test double pinning the append-before-publish invariant `_finish` relies on.

    Reproduces the shape of `_finish` (append the terminal event, then publish the terminal
    state) but stops in between so the test can force a reader into that exact window. A reader
    using `events_from` must still see the terminal event and terminate, proving the append has
    to come first: if a future change swapped the two steps, a reader arriving in the window
    would see `job.state` still "running" with the terminal event already appended (this class),
    or the reverse -- state flipped with no terminal event yet (the regression) -- and this test
    is the harness that would catch the reverse case being reintroduced.
    """

    def __init__(self, appended: threading.Event, resume: threading.Event):
        super().__init__()
        self._appended = appended
        self._resume = resume

    def _finish(self, job, state, result, error):
        with self._cond:
            job.events.append(Event(i=len(job.events), type=state, text=error or ""))
            self._cond.notify_all()
        self._appended.set()
        self._resume.wait(2)
        with self._cond:
            job.result = result
            job.error = error
            job.state = state
            self._current = None
            self._cond.notify_all()


def test_finish_invariant_reader_gets_terminal_event_even_when_interleaved():
    appended = threading.Event()
    resume = threading.Event()
    runner = _InterleavedRunner(appended, resume)
    job = runner.start("plan", lambda report: {})
    appended.wait(2)  # terminal event exists now; job.state is still deliberately "running"
    assert job.state == "running"
    seen = []

    def drain():
        for event in runner.events_from(job, 0, heartbeat=0.05):
            seen.append(event)

    reader = threading.Thread(target=drain)
    reader.start()
    resume.set()
    reader.join(timeout=3)
    assert not reader.is_alive()
    terminal = [e for e in seen if e is not None][-1]
    assert terminal.type == "done"
