"""One background job at a time, with an indexed event log a browser can replay and follow.

Knows nothing about study plans: a job is a callable that receives a report(str) function.
"""

import threading
import uuid
from dataclasses import dataclass, field
from typing import Callable, Iterator

RUNNING, DONE, ERROR = "running", "done", "error"


class JobBusy(RuntimeError):
    """A job is already running. Only one runs at a time: one user, one machine, one model."""


def classify(line: str) -> tuple[str, bool]:
    """Map a line reported by the pipeline to (event type, whether it was a resumed stage)."""
    if line.startswith("[warn] "):
        return "warn", False
    if line.startswith("[resume] "):
        return "stage", True
    return "stage", False


@dataclass
class Event:
    i: int
    type: str
    text: str
    resumed: bool = False


@dataclass
class Job:
    id: str
    kind: str
    state: str = RUNNING
    events: list[Event] = field(default_factory=list)
    result: dict | None = None
    error: str | None = None


class JobRunner:
    """Runs one job in a thread and publishes its events to any number of readers."""

    def __init__(self):
        self._jobs: dict[str, Job] = {}  # grows for the process lifetime: fine for a single-user local tool
        self._current: Job | None = None
        self._cond = threading.Condition()

    def current(self) -> Job | None:
        with self._cond:
            return self._current

    def get(self, job_id: str) -> Job | None:
        with self._cond:
            return self._jobs.get(job_id)

    def start(self, kind: str, work: Callable[[Callable[[str], None]], dict]) -> Job:
        with self._cond:
            if self._current is not None:
                raise JobBusy(f"a {self._current.kind} job is already running")
            job = Job(id=uuid.uuid4().hex, kind=kind)
            self._jobs[job.id] = job
            self._current = job
        try:
            threading.Thread(target=self._run, args=(job, work), daemon=True).start()
        except BaseException as e:
            # The worker thread never ran at all: put the job in its terminal error state (not
            # just clear _current), or GET /api/jobs/{id} would report a job that will never run
            # as "running" forever. Reuses `_finish` so this still appends-then-publishes.
            self._finish(job, ERROR, None, f"the worker thread could not be started: {e}")
            raise
        return job

    def _append(self, job: Job, type_: str, text: str, resumed: bool = False) -> None:
        with self._cond:
            job.events.append(Event(i=len(job.events), type=type_, text=text, resumed=resumed))
            self._cond.notify_all()

    def _finish(self, job: Job, state: str, result: dict | None, error: str | None) -> None:
        """Append the terminal event, then publish the terminal state, in one lock hold.

        `job.state`, `job.result` and `job.events` are plain attributes readers check lock-free
        (both `wait_until` in the tests and the future GET /api/jobs/{id} route do). The lock only
        protects readers that take it, such as `events_from`; it does nothing for those. What
        protects them is write order: the GIL makes attribute writes visible to other threads in
        the order this method performs them, so appending the terminal event *before* setting
        `job.state` guarantees a lock-free reader can never observe "finished" without the terminal
        event already present. Publishing the state first would open exactly that window.
        """
        with self._cond:
            job.events.append(Event(i=len(job.events), type=state, text=error or ""))
            job.result = result
            job.error = error
            job.state = state
            self._current = None
            self._cond.notify_all()

    def _run(self, job: Job, work: Callable[[Callable[[str], None]], dict]) -> None:
        def report(line: str) -> None:
            type_, resumed = classify(str(line))
            self._append(job, type_, str(line), resumed)

        result = None
        error = None
        state = DONE
        try:
            result = work(report)
        except BaseException as e:
            # BaseException, not Exception: SystemExit (the delivery layer calls sys.exit() in
            # several places) and a re-raised KeyboardInterrupt must still terminate the job, or
            # `_current` stays set forever and every later start() raises JobBusy for good. Not
            # re-raised: a worker thread has nobody to propagate to, and the job's error state
            # (set below, via `finally`) is the report -- `_finish` already captures the failure
            # completely (state, message, terminal event).
            state = ERROR
            error = str(e) or e.__class__.__name__
        finally:
            self._finish(job, state, result, error)

    def events_from(self, job: Job, index: int, heartbeat: float = 15.0) -> Iterator[Event | None]:
        """Yield events from `index` on, then block for new ones. `None` is a heartbeat tick.

        `index` is resolved under the lock before anything else. `index == len(job.events)` is a
        legitimate caught-up client and keeps its normal behaviour (wait for what comes next).
        `index > len(job.events)` cannot be caught-up -- it is a stale or bogus id, e.g. from a
        previous, longer job -- so it replays from 0 instead: otherwise the generator would sit
        waiting for events that are never going to reach that index and, once the job ends,
        return without ever yielding the terminal event, leaving the browser with an empty
        stream. A negative index is clamped up to 0. Ends after the terminal event, so a client
        that reads to exhaustion sees the whole job.
        """
        with self._cond:
            n = len(job.events)
            i = 0 if index > n else max(0, index)
        while True:
            with self._cond:
                while i >= len(job.events):
                    if job.state != RUNNING:
                        return
                    if not self._cond.wait(timeout=heartbeat):
                        break
                pending = job.events[i:]
                i += len(pending)
            if not pending:
                yield None
                continue
            for event in pending:
                yield event
                if event.type in (DONE, ERROR):
                    return
