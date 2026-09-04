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
    events: list = field(default_factory=list)
    result: dict | None = None
    error: str | None = None


class JobRunner:
    """Runs one job in a thread and publishes its events to any number of readers."""

    def __init__(self):
        self._jobs: dict[str, Job] = {}
        self._current: Job | None = None
        self._cond = threading.Condition()

    def current(self) -> Job | None:
        with self._cond:
            return self._current

    def get(self, job_id: str) -> Job | None:
        return self._jobs.get(job_id)

    def start(self, kind: str, work: Callable[[Callable[[str], None]], dict]) -> Job:
        with self._cond:
            if self._current is not None:
                raise JobBusy(f"a {self._current.kind} job is already running")
            job = Job(id=uuid.uuid4().hex, kind=kind)
            self._jobs[job.id] = job
            self._current = job
        threading.Thread(target=self._run, args=(job, work), daemon=True).start()
        return job

    def _append(self, job: Job, type_: str, text: str, resumed: bool = False) -> None:
        with self._cond:
            job.events.append(Event(i=len(job.events), type=type_, text=text, resumed=resumed))
            self._cond.notify_all()

    def _finish(self, job: Job, state: str, result: dict | None, error: str | None) -> None:
        """Set the terminal state and append its event under ONE lock.

        Two locks would leave a window where the job already reads as finished while its last event
        does not exist yet. A reader arriving in that window returns without ever yielding the done
        event, and the browser sits forever on a build that has actually finished.
        """
        with self._cond:
            job.result = result
            job.error = error
            job.state = state
            self._current = None
            job.events.append(Event(i=len(job.events), type=state, text=error or ""))
            self._cond.notify_all()

    def _run(self, job: Job, work: Callable[[Callable[[str], None]], dict]) -> None:
        def report(line: str) -> None:
            type_, resumed = classify(str(line))
            self._append(job, type_, str(line), resumed)

        try:
            result = work(report)
        except Exception as e:  # any failure ends the job; the message reaches the browser
            self._finish(job, ERROR, None, str(e) or e.__class__.__name__)
            return
        self._finish(job, DONE, result, None)

    def events_from(self, job: Job, index: int, heartbeat: float = 15.0) -> Iterator[Event | None]:
        """Yield events from `index` on, then block for new ones. `None` is a heartbeat tick.

        Ends after the terminal event, so a client that reads to exhaustion sees the whole job.
        """
        i = max(0, index)
        while True:
            with self._cond:
                while i >= len(job.events):
                    if job.state != RUNNING and i >= len(job.events):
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
