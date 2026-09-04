# Web Frontend Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Give the StudyPlanAI demo a browser interface that can create a plan, deliver the daily lesson, grade the quiz and track progress, without changing the generation pipeline.

**Architecture:** A FastAPI adapter in `demo/delivery/web/` reuses `core/`, `backends/` and `storage/` exactly as `delivery/cli.py` does. Plan building and lesson generation run as background jobs whose progress reaches the browser over Server-Sent Events, using the `BuildContext.report` callback that already exists. A React + Vite single-page app in `FrontEnd/` renders four screens and holds no domain logic.

**Tech Stack:** Python 3.10+, FastAPI, uvicorn, pytest (existing), React 18, react-router-dom, Vite, hand-written CSS.

**Spec:** `docs/superpowers/specs/2026-09-04-web-frontend-design.md`

## Global Constraints

- Do not modify anything under `demo/core/`, `demo/backends/` or `demo/prompts/`. The only changes outside `demo/delivery/web/` are: two new methods in `demo/storage/json_store.py`, one new command in `demo/delivery/cli.py`, `requirements.txt`, `FrontEnd/`, and docs.
- `demo/delivery/cli.py` must keep working exactly as it does today. Its existing tests must keep passing untouched.
- Language: English for code, comments, commit messages and docs. Lesson content stays in the language from `config.json`.
- Python: standard library plus `requests`, `fastapi`, `uvicorn`, `httpx` (test-only). No other dependency without a stated reason.
- Frontend: React, react-router-dom and Vite only. No UI kit, no CSS framework, no state-management library.
- No test may contact a model, a search API or the network. Use `FakeModel` from `demo/tests/conftest.py`.
- Tests run from the repository root: `.venv/Scripts/python.exe -m pytest demo/tests -q`.
- Every new Python file starts with a one-line module docstring, matching the existing style.
- Commit after every task. Commit messages are imperative, English, no `Co-Authored-By` line (the supervisor adds attribution when committing).

## File Structure

| File | Responsibility |
|---|---|
| `demo/delivery/web/__init__.py` | package marker |
| `demo/delivery/web/jobs.py` | `JobRunner`: one background job at a time, indexed event log, blocking event feed. Knows nothing about study plans. |
| `demo/delivery/web/service.py` | the operations the routes call: app state, input validation, running a build, grading a quiz, completing a day. No HTTP types. |
| `demo/delivery/web/models.py` | Pydantic request bodies |
| `demo/delivery/web/app.py` | `create_app(cfg, storage, environ)`: routes only, translating HTTP to `service.py`; static mount for `FrontEnd/dist` |
| `demo/storage/json_store.py` | gains `record_progress` and `save_answers` |
| `demo/delivery/cli.py` | gains the `web` command |
| `demo/tests/test_web_jobs.py` | JobRunner |
| `demo/tests/test_web_service.py` | grading, progress, state, validation |
| `demo/tests/test_web_api.py` | every route through `TestClient` |
| `FrontEnd/src/api.js` | the only module that talks to the server |
| `FrontEnd/src/state.jsx` | the app-state context: one `/api/state` load, `refresh()`, the offline flag |
| `FrontEnd/src/App.jsx` | routing and the shared shell (header, settings panel, offline banner) |
| `FrontEnd/src/pages/*.jsx` | one file per screen |
| `FrontEnd/src/components/*.jsx` | reusable pieces |
| `FrontEnd/src/theme.css` | the whole stylesheet |

---

### Task 1: JobRunner

**Files:**
- Create: `demo/delivery/web/__init__.py`
- Create: `demo/delivery/web/jobs.py`
- Test: `demo/tests/test_web_jobs.py`

**Interfaces:**
- Consumes: nothing.
- Produces:
  - `classify(line: str) -> tuple[str, bool]` — returns `(event_type, resumed)`.
  - `Event` dataclass: `i: int, type: str, text: str, resumed: bool = False`.
  - `Job` dataclass: `id: str, kind: str, state: str, events: list[Event], result: dict | None, error: str | None`.
  - `JobBusy(RuntimeError)`.
  - `JobRunner.start(kind: str, work: Callable[[Callable[[str], None]], dict]) -> Job`
  - `JobRunner.current() -> Job | None`
  - `JobRunner.get(job_id: str) -> Job | None`
  - `JobRunner.events_from(job: Job, index: int, heartbeat: float = 15.0) -> Iterator[Event | None]` — yields stored events from `index`, then blocks for new ones, yielding `None` every `heartbeat` seconds while the job runs; stops after yielding the terminal event.

- [ ] **Step 1: Write the failing test**

Create `demo/tests/test_web_jobs.py`:

```python
"""Tests for delivery.web.jobs: one job at a time, indexed events, blocking feed."""

import sys
import threading
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from delivery.web.jobs import JobBusy, JobRunner, classify  # noqa: E402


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
```

- [ ] **Step 2: Run the test to verify it fails**

Run: `.venv/Scripts/python.exe -m pytest demo/tests/test_web_jobs.py -q`
Expected: FAIL with `ModuleNotFoundError: No module named 'delivery.web'`

- [ ] **Step 3: Write the implementation**

Create `demo/delivery/web/__init__.py`:

```python
"""HTTP delivery: a FastAPI adapter over the same core/ the CLI uses."""
```

Create `demo/delivery/web/jobs.py`:

```python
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
```

- [ ] **Step 4: Run the test to verify it passes**

Run: `.venv/Scripts/python.exe -m pytest demo/tests/test_web_jobs.py -q`
Expected: PASS, 6 tests

- [ ] **Step 5: Run the whole suite**

Run: `.venv/Scripts/python.exe -m pytest demo/tests -q`
Expected: PASS, no regression

- [ ] **Step 6: Commit**

```bash
git add demo/delivery/web/__init__.py demo/delivery/web/jobs.py demo/tests/test_web_jobs.py
git commit -m "Add a job runner with a replayable event log"
```

---

### Task 2: Progress and answers in storage

**Files:**
- Modify: `demo/storage/json_store.py` (add two methods to `JsonStorage`)
- Test: `demo/tests/test_storage.py` (append)

**Interfaces:**
- Consumes: `JsonStorage.load_plan`, `save_plan`, `load_lesson`, `save_lesson`.
- Produces:
  - `JsonStorage.record_progress(day: int, entry: dict) -> dict | None` — merges `entry` into `plan["progress"][str(day)]`, saves, returns the updated plan (or `None` when there is no plan).
  - `JsonStorage.save_answers(day: int, answers: list) -> None` — sets `answers` on `day_NN.json`; no-op when the lesson does not exist.

- [ ] **Step 1: Write the failing test**

Append to `demo/tests/test_storage.py`:

```python
def test_record_progress_creates_and_merges_the_entry(tmp_path):
    s = JsonStorage(tmp_path)
    assert s.record_progress(1, {"score": 3}) is None  # no plan yet
    s.save_plan(PLAN)
    plan = s.record_progress(1, {"score": 3, "total": 4})
    assert plan["progress"] == {"1": {"score": 3, "total": 4}}
    plan = s.record_progress(1, {"completed_on": "2026-09-04"})
    assert plan["progress"]["1"] == {"score": 3, "total": 4, "completed_on": "2026-09-04"}
    assert s.load_plan()["progress"]["1"]["score"] == 3
    assert "progress" not in PLAN  # the module-level fixture was not mutated


def test_save_answers_writes_into_the_lesson_file(tmp_path):
    s = JsonStorage(tmp_path)
    s.save_answers(1, [0, 1])  # no lesson yet, no error
    s.save_lesson(1, {"day": 1, "quiz": []})
    s.save_answers(1, [0, 1, None])
    assert s.load_lesson(1)["answers"] == [0, 1, None]
```

- [ ] **Step 2: Run the test to verify it fails**

Run: `.venv/Scripts/python.exe -m pytest demo/tests/test_storage.py -q`
Expected: FAIL with `AttributeError: 'JsonStorage' object has no attribute 'record_progress'`

- [ ] **Step 3: Write the implementation**

In `demo/storage/json_store.py`, inside `class JsonStorage`, after `save_plan`, add:

```python
    def record_progress(self, day: int, entry: dict) -> dict | None:
        """Merge `entry` into plan['progress'][str(day)] and save. None when there is no plan.

        Additive: a plan written before this field existed simply gains it on first use, and the
        CLI, which never reads it, keeps working.
        """
        plan = self.load_plan()
        if plan is None:
            return None
        progress = plan.setdefault("progress", {})
        progress[str(day)] = {**progress.get(str(day), {}), **entry}
        self.save_plan(plan)
        return plan
```

and, after `save_lesson`, add:

```python
    def save_answers(self, day: int, answers: list) -> None:
        """Store the chosen option indices on the lesson they answer. No-op if it is not there."""
        lesson = self.load_lesson(day)
        if lesson is None:
            return
        lesson["answers"] = answers
        self.save_lesson(day, lesson)
```

- [ ] **Step 4: Run the test to verify it passes**

Run: `.venv/Scripts/python.exe -m pytest demo/tests/test_storage.py -q`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add demo/storage/json_store.py demo/tests/test_storage.py
git commit -m "Store quiz answers and per-day progress"
```

---

### Task 3: Service layer

**Files:**
- Create: `demo/delivery/web/service.py`
- Test: `demo/tests/test_web_service.py`

**Interfaces:**
- Consumes: `core.context.BuildContext/PlanInputs`, `core.pipeline.build_plan`, `core.lesson.build_lesson_prompt`, `backends.model.LocalModelClient`, `backends.search.make_search_client/ENV_KEY`, `JsonStorage`, Task 2's two methods.
- Produces:
  - `ValidationError(ValueError)`
  - `validate_inputs(body: dict, cfg: dict) -> PlanInputs`
  - `app_state(cfg, storage, environ, runner) -> dict`
  - `plan_summary(plan: dict, today: date) -> dict`
  - `streak(plan: dict, today: date) -> int`
  - `build_plan_job(cfg, storage, environ, inputs) -> Callable[[Callable[[str], None]], dict]`
  - `build_lesson_job(cfg, storage, day) -> Callable[[Callable[[str], None]], dict]`
  - `public_lesson(lesson: dict) -> dict`
  - `grade_quiz(lesson: dict, answers: list) -> dict`
  - `submit_quiz(storage, day, answers) -> dict`
  - `complete_day(storage, day, today: date) -> dict`

- [ ] **Step 1: Write the failing test**

Create `demo/tests/test_web_service.py`:

```python
"""Tests for delivery.web.service: validation, grading, progress. No model, no network."""

import sys
from datetime import date
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import delivery.web.service as service  # noqa: E402
from storage.json_store import JsonStorage  # noqa: E402

CFG = {"backend": "ollama", "model": "test-model", "language": "Italian"}
PLAN = {
    "topic": "Algebra", "total_days": 3, "minutes_per_day": 30, "level": "beginner",
    "language": "Italian", "model": "test-model", "created": "2026-09-01", "current_day": 1,
    "summary": "", "days": [{"day": d, "title": f"T{d}", "goal": "g", "prerequisites": "none",
                             "kind": "study", "module_ids": ["a"]} for d in (1, 2, 3)],
}
LESSON = {
    "day": 1, "title": "T1", "explanation": "Testo", "key_points": ["k"],
    "exercises": [{"question": "q", "solution": "s"}],
    "quiz": [{"question": "Q1", "options": ["a", "b", "c", "d"], "answer": 1},
             {"question": "Q2", "options": ["a", "b", "c", "d"], "answer": 3}],
}


@pytest.fixture
def storage(tmp_path):
    s = JsonStorage(tmp_path)
    s.save_plan(dict(PLAN))
    s.save_lesson(1, dict(LESSON))
    return s


def test_validate_inputs_accepts_a_good_body_and_takes_language_from_config():
    inputs = service.validate_inputs(
        {"topic": "Algebra", "total_days": 3, "minutes_per_day": 30, "level": "beginner"}, CFG)
    assert inputs.topic == "Algebra" and inputs.total_days == 3
    assert inputs.language == "Italian"


@pytest.mark.parametrize("body", [
    {"topic": "A", "total_days": 3, "minutes_per_day": 30, "level": "beginner"},
    {"topic": "Algebra", "total_days": 0, "minutes_per_day": 30, "level": "beginner"},
    {"topic": "Algebra", "total_days": 61, "minutes_per_day": 30, "level": "beginner"},
    {"topic": "Algebra", "total_days": 3, "minutes_per_day": 5, "level": "beginner"},
    {"topic": "Algebra", "total_days": 3, "minutes_per_day": 481, "level": "beginner"},
    {"topic": "Algebra", "total_days": 3, "minutes_per_day": 30, "level": "expert"},
])
def test_validate_inputs_rejects_what_the_cli_rejects(body):
    with pytest.raises(service.ValidationError):
        service.validate_inputs(body, CFG)


def test_public_lesson_hides_the_answers_until_they_are_given():
    public = service.public_lesson(LESSON)
    assert public["answered"] is False
    assert all("answer" not in q for q in public["quiz"])
    assert public["exercises"] == LESSON["exercises"]

    answered = service.public_lesson({**LESSON, "answers": [1, 0]})
    assert answered["answered"] is True
    assert [q["answer"] for q in answered["quiz"]] == [1, 3]
    assert answered["answers"] == [1, 0]
    assert answered["result"] == service.grade_quiz(LESSON, [1, 0])


def test_grade_quiz_counts_and_explains_every_question():
    graded = service.grade_quiz(LESSON, [1, 0])
    assert graded["score"] == 1 and graded["total"] == 2
    assert graded["corrections"] == [
        {"index": 0, "chosen": 1, "correct": 1, "ok": True},
        {"index": 1, "chosen": 0, "correct": 3, "ok": False},
    ]


def test_grade_quiz_treats_a_skipped_answer_as_wrong():
    graded = service.grade_quiz(LESSON, [None, 3])
    assert graded["score"] == 1
    assert graded["corrections"][0] == {"index": 0, "chosen": None, "correct": 1, "ok": False}


def test_grade_quiz_pads_a_short_answer_list():
    assert service.grade_quiz(LESSON, [])["score"] == 0
    assert service.grade_quiz(LESSON, [])["corrections"][1]["chosen"] is None


def test_submit_quiz_saves_the_answers_and_the_score(storage):
    result = service.submit_quiz(storage, 1, [1, 3])
    assert result == {"score": 2, "total": 2, "corrections": [
        {"index": 0, "chosen": 1, "correct": 1, "ok": True},
        {"index": 1, "chosen": 3, "correct": 3, "ok": True}]}
    assert storage.load_lesson(1)["answers"] == [1, 3]
    assert storage.load_plan()["progress"]["1"] == {"score": 2, "total": 2}


def test_submit_quiz_overwrites_a_previous_attempt(storage):
    service.submit_quiz(storage, 1, [0, 0])
    service.submit_quiz(storage, 1, [1, 3])
    assert storage.load_plan()["progress"]["1"]["score"] == 2
    assert storage.load_lesson(1)["answers"] == [1, 3]


def test_submit_quiz_without_a_lesson_is_an_error(storage):
    with pytest.raises(service.ValidationError):
        service.submit_quiz(storage, 2, [0])


def test_complete_day_advances_and_records_the_date(storage):
    plan = service.complete_day(storage, 1, today=date(2026, 9, 4))
    assert plan["current_day"] == 2
    assert plan["progress"]["1"]["completed_on"] == "2026-09-04"
    assert storage.load_plan()["current_day"] == 2


def test_complete_day_is_idempotent(storage):
    service.complete_day(storage, 1, today=date(2026, 9, 4))
    plan = service.complete_day(storage, 1, today=date(2026, 9, 5))
    assert plan["current_day"] == 2
    assert plan["progress"]["1"]["completed_on"] == "2026-09-04"


def test_complete_day_rejects_a_day_outside_the_plan(storage):
    with pytest.raises(service.ValidationError):
        service.complete_day(storage, 9, today=date(2026, 9, 4))


def test_streak_counts_consecutive_days_up_to_today():
    plan = {**PLAN, "progress": {"1": {"completed_on": "2026-09-02"},
                                 "2": {"completed_on": "2026-09-03"}}}
    assert service.streak(plan, date(2026, 9, 3)) == 2
    assert service.streak(plan, date(2026, 9, 4)) == 2   # yesterday still counts
    assert service.streak(plan, date(2026, 9, 5)) == 0   # the chain is broken
    assert service.streak({**PLAN, "progress": {}}, date(2026, 9, 5)) == 0


def test_plan_summary_reports_what_the_home_screen_needs():
    plan = {**PLAN, "current_day": 3, "progress": {"1": {"completed_on": "2026-09-03", "score": 2, "total": 2},
                                                   "2": {"completed_on": "2026-09-04"}}}
    assert service.plan_summary(plan, date(2026, 9, 4)) == {
        "topic": "Algebra", "current_day": 3, "total_days": 3, "completed": 2, "streak": 2}


def test_app_state_without_a_plan(tmp_path):
    state = service.app_state(CFG, JsonStorage(tmp_path), {}, runner=None)
    assert state["has_plan"] is False
    assert state["interrupted_build"] is None
    assert state["plan_summary"] is None
    assert state["config"] == {"model": "test-model", "backend": "ollama",
                               "language": "Italian", "search_enabled": False}


def test_app_state_reports_an_interrupted_build_and_never_the_api_key(tmp_path):
    storage = JsonStorage(tmp_path)
    storage.build_store().save("00_inputs", {
        "topic": "Algebra", "total_days": 3, "minutes_per_day": 30,
        "level": "beginner", "language": "Italian", "status": "in_progress"})
    state = service.app_state(CFG, storage, {service.ENV_KEY: "secret"}, runner=None)
    assert state["interrupted_build"] == {"topic": "Algebra", "total_days": 3,
                                          "minutes_per_day": 30, "level": "beginner"}
    assert state["config"]["search_enabled"] is True
    assert "secret" not in str(state)
```

- [ ] **Step 2: Run the test to verify it fails**

Run: `.venv/Scripts/python.exe -m pytest demo/tests/test_web_service.py -q`
Expected: FAIL with `ModuleNotFoundError: No module named 'delivery.web.service'`

- [ ] **Step 3: Write the implementation**

Create `demo/delivery/web/service.py`:

```python
"""What the HTTP routes actually do. No HTTP types here: the same calls the CLI makes, plus
grading and progress. Everything that touches disk goes through JsonStorage.
"""

from datetime import date, datetime, timedelta
from typing import Callable

from backends.model import LocalModelClient, call_model
from backends.search import ENV_KEY, make_search_client
from core.context import BuildContext, PlanInputs
from core.lesson import build_lesson_prompt
from core.pipeline import build_plan

LEVELS = ("beginner", "intermediate", "advanced")


class ValidationError(ValueError):
    """The request cannot be served as sent. The message is shown to the user."""


# --- setup inputs -----------------------------------------------------------

def _positive_int(body: dict, key: str, low: int, high: int) -> int:
    value = body.get(key)
    if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
        raise ValidationError(f"{key} must be a whole number between {low} and {high}")
    return value


def validate_inputs(body: dict, cfg: dict) -> PlanInputs:
    """The same four inputs the CLI asks for, with the same limits. Language comes from config."""
    topic = body.get("topic")
    if not isinstance(topic, str) or len(topic.strip()) <= 2:
        raise ValidationError("topic must be longer than 2 characters")
    level = body.get("level")
    if level not in LEVELS:
        raise ValidationError(f"level must be one of {', '.join(LEVELS)}")
    return PlanInputs(
        topic=topic.strip(),
        total_days=_positive_int(body, "total_days", 1, 60),
        minutes_per_day=_positive_int(body, "minutes_per_day", 10, 480),
        level=level,
        language=cfg.get("language", "English"),
    )


# --- state ------------------------------------------------------------------

def _completed_dates(plan: dict) -> list[date]:
    out = []
    for entry in (plan.get("progress") or {}).values():
        stamp = entry.get("completed_on")
        if isinstance(stamp, str):
            try:
                out.append(datetime.strptime(stamp, "%Y-%m-%d").date())
            except ValueError:
                continue
    return sorted(set(out))


def streak(plan: dict, today: date) -> int:
    """Consecutive completion days ending today or yesterday; 0 once the chain is broken."""
    days = _completed_dates(plan)
    if not days:
        return 0
    last = days[-1]
    if (today - last).days > 1:
        return 0
    count, expected = 0, last
    for day in reversed(days):
        if day != expected:
            break
        count += 1
        expected -= timedelta(days=1)
    return count


def plan_summary(plan: dict, today: date) -> dict:
    return {
        "topic": plan.get("topic", ""),
        "current_day": plan.get("current_day", 1),
        "total_days": plan.get("total_days", 0),
        "completed": len(plan.get("progress") or {}),
        "streak": streak(plan, today),
    }


def app_state(cfg: dict, storage, environ, runner, today: date | None = None) -> dict:
    """Everything the app needs on load: is there a plan, a running job, an interrupted build."""
    today = today or date.today()
    plan = storage.load_plan()
    store = storage.build_store()
    interrupted = None
    if store.status() == "in_progress":
        saved = store.load("00_inputs") or {}
        interrupted = {k: saved.get(k) for k in
                       ("topic", "total_days", "minutes_per_day", "level")}
    job = runner.current() if runner is not None else None
    return {
        "has_plan": plan is not None,
        "plan_summary": plan_summary(plan, today) if plan else None,
        "interrupted_build": interrupted,
        "running_job": {"id": job.id, "kind": job.kind} if job else None,
        "config": {
            "model": cfg.get("model", ""),
            "backend": cfg.get("backend", "ollama"),
            "language": cfg.get("language", "English"),
            "search_enabled": bool(environ.get(ENV_KEY)),
        },
    }


# --- jobs -------------------------------------------------------------------

def make_context(cfg: dict, storage, environ, inputs: PlanInputs, report) -> BuildContext:
    """The same BuildContext cmd_create builds, with report going to the job instead of print."""
    search = make_search_client(cfg, environ)
    search_cfg = cfg.get("search") or {}
    return BuildContext(
        inputs=inputs,
        model=LocalModelClient(cfg),
        search=search,
        store=storage.build_store(),
        report=report,
        model_name=cfg["model"],
        search_provider=search.name if search is not None else "none",
        num_ctx_curriculum=cfg.get("num_ctx_curriculum", 16384),
        max_results_per_query=search_cfg.get("max_results_per_query", 5),
    )


def build_plan_job(cfg: dict, storage, environ, inputs: PlanInputs) -> Callable:
    """Return the work function for a 'plan' job: build, save, clear the old lessons."""
    def work(report) -> dict:
        ctx = make_context(cfg, storage, environ, inputs, report)
        plan = build_plan(ctx)
        storage.save_plan(plan)
        storage.clear_lessons()
        return plan
    return work


def build_lesson_job(cfg: dict, storage, day: int) -> Callable:
    """Return the work function for a 'lesson' job: one model call, saved under day_NN.json."""
    def work(report) -> dict:
        plan = storage.load_plan()
        if plan is None:
            raise ValidationError("no plan")
        report(f"Generating lesson for day {day} with {cfg['model']}")
        lesson = call_model(cfg, build_lesson_prompt(plan, day))
        storage.save_lesson(day, lesson)
        return lesson
    return work


# --- lessons and quiz -------------------------------------------------------

def public_lesson(lesson: dict) -> dict:
    """The lesson as the browser may see it: correct options removed until the quiz is submitted."""
    answered = isinstance(lesson.get("answers"), list)
    quiz = []
    for question in lesson.get("quiz", []):
        shown = {"question": question.get("question", ""), "options": question.get("options", [])}
        if answered:
            shown["answer"] = question.get("answer")
        quiz.append(shown)
    shown_lesson = {**lesson, "quiz": quiz, "answered": answered}
    if answered:
        # Graded here, once, so the browser never has to score anything itself.
        shown_lesson["result"] = grade_quiz(lesson, lesson["answers"])
    return shown_lesson


def grade_quiz(lesson: dict, answers: list) -> dict:
    """Score the answers and say, per question, what was chosen and what was right."""
    questions = lesson.get("quiz", [])
    corrections, score = [], 0
    for index, question in enumerate(questions):
        chosen = answers[index] if index < len(answers) else None
        correct = question.get("answer")
        ok = chosen is not None and chosen == correct
        score += 1 if ok else 0
        corrections.append({"index": index, "chosen": chosen, "correct": correct, "ok": ok})
    return {"score": score, "total": len(questions), "corrections": corrections}


def submit_quiz(storage, day: int, answers: list) -> dict:
    lesson = storage.load_lesson(day)
    if lesson is None:
        raise ValidationError(f"day {day} has no lesson yet")
    result = grade_quiz(lesson, answers)
    storage.save_answers(day, list(answers))
    storage.record_progress(day, {"score": result["score"], "total": result["total"]})
    return result


def complete_day(storage, day: int, today: date | None = None) -> dict:
    """Record the completion date and, if this is the current day, move to the next one."""
    today = today or date.today()
    plan = storage.load_plan()
    if plan is None:
        raise ValidationError("no plan")
    if not 1 <= day <= plan["total_days"]:
        raise ValidationError(f"day must be between 1 and {plan['total_days']}")
    already = (plan.get("progress") or {}).get(str(day), {}).get("completed_on")
    plan = storage.record_progress(day, {"completed_on": already or today.isoformat()})
    if plan["current_day"] == day:
        plan["current_day"] = day + 1
        storage.save_plan(plan)
    return plan
```

- [ ] **Step 4: Run the test to verify it passes**

Run: `.venv/Scripts/python.exe -m pytest demo/tests/test_web_service.py -q`
Expected: PASS

- [ ] **Step 5: Run the whole suite**

Run: `.venv/Scripts/python.exe -m pytest demo/tests -q`
Expected: PASS

- [ ] **Step 6: Commit**

```bash
git add demo/delivery/web/service.py demo/tests/test_web_service.py
git commit -m "Add the web service layer: validation, grading, progress"
```

---

### Task 4: FastAPI routes

**Files:**
- Create: `demo/delivery/web/models.py`
- Create: `demo/delivery/web/app.py`
- Modify: `requirements.txt`
- Test: `demo/tests/test_web_api.py`

**Interfaces:**
- Consumes: everything from Tasks 1–3.
- Produces:
  - `create_app(cfg: dict, storage: JsonStorage, environ: Mapping | None = None, runner: JobRunner | None = None, dist_dir: Path | None = None) -> FastAPI`
  - The app exposes `app.state.runner` so tests can inspect jobs.

- [ ] **Step 1: Add the dependencies**

Replace `requirements.txt` with:

```
requests>=2.31

# Web delivery: the API behind FrontEnd/ (demo.py web)
fastapi>=0.110
uvicorn>=0.29

# Dev only: run the tests in demo/tests/
pytest>=8
httpx>=0.27
```

Install: `.venv/Scripts/python.exe -m pip install -r requirements.txt`

- [ ] **Step 2: Write the failing test**

Create `demo/tests/test_web_api.py`:

```python
"""Tests for delivery.web.app: every route, against a tmp data dir, with the model patched."""

import sys
import threading
import time
from pathlib import Path
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import delivery.web.service as service  # noqa: E402
from delivery.web.app import create_app  # noqa: E402
from delivery.web.jobs import JobRunner  # noqa: E402
from storage.json_store import JsonStorage  # noqa: E402

CFG = {"backend": "ollama", "model": "test-model", "language": "Italian", "num_ctx": 8192}
PLAN = {
    "topic": "Algebra", "total_days": 2, "minutes_per_day": 30, "level": "beginner",
    "language": "Italian", "model": "test-model", "created": "2026-09-01", "current_day": 1,
    "summary": "s", "days": [{"day": 1, "title": "T1", "goal": "g", "prerequisites": "none"},
                             {"day": 2, "title": "T2", "goal": "g", "prerequisites": "Day 1"}],
}
LESSON = {"day": 1, "title": "T1", "explanation": "Testo", "key_points": [],
          "exercises": [], "quiz": [{"question": "Q", "options": ["a", "b"], "answer": 1}]}
GOOD_BODY = {"topic": "Algebra", "total_days": 2, "minutes_per_day": 30, "level": "beginner"}


@pytest.fixture
def client(tmp_path):
    storage = JsonStorage(tmp_path)
    app = create_app(CFG, storage, environ={}, runner=JobRunner())
    with TestClient(app) as c:
        c.storage = storage
        c.runner = app.state.runner
        yield c


def wait_for(job, state, timeout=3.0):
    limit = threading.Event()
    timer = threading.Timer(timeout, limit.set)
    timer.start()
    try:
        while job.state != state:
            if limit.is_set():
                raise AssertionError(f"job stayed in {job.state}")
            time.sleep(0.005)
    finally:
        timer.cancel()


def test_state_without_a_plan(client):
    body = client.get("/api/state").json()
    assert body["has_plan"] is False and body["config"]["model"] == "test-model"


def test_plan_is_404_until_there_is_one(client):
    assert client.get("/api/plan").status_code == 404
    client.storage.save_plan(PLAN)
    assert client.get("/api/plan").json()["topic"] == "Algebra"


def test_delete_plan_clears_everything(client):
    client.storage.save_plan(PLAN)
    client.storage.save_lesson(1, LESSON)
    client.storage.build_store().save("00_inputs", {"status": "in_progress"})
    assert client.delete("/api/plan").status_code == 204
    assert client.storage.load_plan() is None
    assert client.storage.load_lesson(1) is None
    assert client.storage.build_store().status() is None


@pytest.mark.parametrize("bad", [
    {**GOOD_BODY, "topic": "x"}, {**GOOD_BODY, "total_days": 0},
    {**GOOD_BODY, "minutes_per_day": 1}, {**GOOD_BODY, "level": "expert"}])
def test_post_plan_rejects_bad_input(client, bad):
    r = client.post("/api/plan", json=bad)
    assert r.status_code == 400 and "error" in r.json()


def test_post_plan_starts_a_job_that_saves_the_plan(client):
    with patch.object(service, "build_plan", return_value=PLAN) as bp:
        r = client.post("/api/plan", json=GOOD_BODY)
        assert r.status_code == 202
        job = client.runner.get(r.json()["job_id"])
        wait_for(job, "done")
    bp.assert_called_once()
    assert client.storage.load_plan()["topic"] == "Algebra"


def test_post_plan_while_a_job_runs_is_409(client):
    release = threading.Event()
    client.runner.start("plan", lambda report: (release.wait(2), {})[-1])
    assert client.post("/api/plan", json=GOOD_BODY).status_code == 409
    release.set()


def test_resume_needs_an_interrupted_build(client):
    assert client.post("/api/plan/resume").status_code == 404
    client.storage.build_store().save("00_inputs", {
        "topic": "Algebra", "total_days": 2, "minutes_per_day": 30,
        "level": "beginner", "language": "Italian", "status": "in_progress"})
    with patch.object(service, "build_plan", return_value=PLAN):
        r = client.post("/api/plan/resume")
        assert r.status_code == 202
        wait_for(client.runner.get(r.json()["job_id"]), "done")


def test_get_lesson_hides_the_answer_then_shows_it(client):
    client.storage.save_plan(PLAN)
    assert client.get("/api/lesson/1").status_code == 404
    client.storage.save_lesson(1, LESSON)
    body = client.get("/api/lesson/1").json()
    assert body["answered"] is False and "answer" not in body["quiz"][0]
    client.post("/api/lesson/1/quiz", json={"answers": [1]})
    body = client.get("/api/lesson/1").json()
    assert body["answered"] is True and body["quiz"][0]["answer"] == 1
    assert body["result"]["score"] == 1


def test_post_lesson_generates_and_saves_it(client):
    client.storage.save_plan(PLAN)
    with patch.object(service, "call_model", return_value=LESSON) as cm:
        r = client.post("/api/lesson/1")
        assert r.status_code == 202
        wait_for(client.runner.get(r.json()["job_id"]), "done")
    assert "Today is DAY 1 of 2" in cm.call_args.args[1]
    assert client.storage.load_lesson(1)["title"] == "T1"


def test_post_lesson_says_when_it_already_exists(client):
    client.storage.save_plan(PLAN)
    client.storage.save_lesson(1, LESSON)
    r = client.post("/api/lesson/1")
    assert r.status_code == 200 and r.json() == {"already": True}


def test_post_lesson_rejects_a_day_outside_the_plan(client):
    client.storage.save_plan(PLAN)
    assert client.post("/api/lesson/9").status_code == 400


def test_quiz_scores_and_persists(client):
    client.storage.save_plan(PLAN)
    client.storage.save_lesson(1, LESSON)
    body = client.post("/api/lesson/1/quiz", json={"answers": [1]}).json()
    assert body["score"] == 1 and body["total"] == 1
    assert client.storage.load_plan()["progress"]["1"]["score"] == 1


def test_complete_advances_the_day(client):
    client.storage.save_plan(PLAN)
    plan = client.post("/api/day/1/complete").json()
    assert plan["current_day"] == 2
    assert client.post("/api/day/9/complete").status_code == 400


def test_job_snapshot_lists_the_artifacts_on_disk(client):
    client.storage.build_store().save("00_inputs", {"status": "in_progress"})
    client.storage.build_store().save("03_curriculum", {"modules": []})
    release = threading.Event()
    job = client.runner.start("plan", lambda report: (report("hello"), release.wait(2), {})[-1])
    deadline = time.monotonic() + 3
    while not job.events and time.monotonic() < deadline:
        time.sleep(0.005)
    body = client.get(f"/api/jobs/{job.id}").json()
    assert body["state"] == "running" and body["kind"] == "plan"
    assert body["artifacts"] == ["00_inputs", "03_curriculum"]
    assert body["events"][0]["text"] == "hello"
    release.set()
    wait_for(job, "done")
    assert client.get("/api/jobs/nope").status_code == 404


def test_job_events_stream_replays_and_ends(client):
    job = client.runner.start("plan", lambda report: (report("a"), report("b"), {})[-1])
    wait_for(job, "done")
    with client.stream("GET", f"/api/jobs/{job.id}/events?from=1") as r:
        assert r.status_code == 200
        text = "".join(r.iter_text())
    assert '"text":"b"' in text.replace(" ", "")
    assert '"type":"done"' in text.replace(" ", "")
    assert '"text":"a"' not in text.replace(" ", "")
```

- [ ] **Step 3: Run the test to verify it fails**

Run: `.venv/Scripts/python.exe -m pytest demo/tests/test_web_api.py -q`
Expected: FAIL with `ModuleNotFoundError: No module named 'delivery.web.app'`

- [ ] **Step 4: Write the request models**

Create `demo/delivery/web/models.py`:

```python
"""Request bodies. Field-level checks stay in service.validate_inputs so the CLI and the API
reject exactly the same things."""

from pydantic import BaseModel


class PlanRequest(BaseModel):
    topic: str = ""
    total_days: int | None = None
    minutes_per_day: int | None = None
    level: str = ""


class QuizRequest(BaseModel):
    answers: list[int | None] = []
```

- [ ] **Step 5: Write the app**

Create `demo/delivery/web/app.py`:

```python
"""FastAPI routes. They translate HTTP to service.py and back, and nothing else."""

import json
import os
from dataclasses import asdict
from pathlib import Path
from typing import Mapping

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles

from delivery.web import service
from delivery.web.jobs import JobBusy, JobRunner
from delivery.web.models import PlanRequest, QuizRequest
from storage.json_store import ARTIFACT_NAMES

DIST_DIR = Path(__file__).resolve().parents[3] / "FrontEnd" / "dist"
DEV_ORIGIN = "http://localhost:5173"
NO_UI = ("The API is running. The interface has not been built yet:\n"
         "  cd FrontEnd && npm install && npm run build\n"
         "For UI development run  npm run dev  and open http://localhost:5173\n")


def _error(status: int, message: str) -> JSONResponse:
    return JSONResponse({"error": message}, status_code=status)


def create_app(cfg: dict, storage, environ: Mapping | None = None,
               runner: JobRunner | None = None, dist_dir: Path | None = None) -> FastAPI:
    environ = os.environ if environ is None else environ
    dist_dir = DIST_DIR if dist_dir is None else dist_dir
    app = FastAPI(title="StudyPlanAI")
    app.state.runner = runner or JobRunner()
    app.add_middleware(CORSMiddleware, allow_origins=[DEV_ORIGIN], allow_methods=["*"],
                       allow_headers=["*"])

    def plan_or_error():
        plan = storage.load_plan()
        return plan, (None if plan else _error(404, "no plan yet"))

    # --- state and plan ---

    @app.get("/api/state")
    def get_state():
        return service.app_state(cfg, storage, environ, app.state.runner)

    @app.get("/api/plan")
    def get_plan():
        plan, missing = plan_or_error()
        return missing or plan

    @app.delete("/api/plan", status_code=204)
    def delete_plan():
        storage.delete_plan()
        storage.clear_lessons()
        storage.build_store().wipe()
        return Response(status_code=204)

    @app.post("/api/plan", status_code=202)
    def post_plan(body: PlanRequest):
        try:
            inputs = service.validate_inputs(body.model_dump(), cfg)
        except service.ValidationError as e:
            return _error(400, str(e))
        storage.build_store().wipe()
        return _start("plan", service.build_plan_job(cfg, storage, environ, inputs))

    @app.post("/api/plan/resume", status_code=202)
    def resume_plan():
        store = storage.build_store()
        if store.status() != "in_progress":
            return _error(404, "there is no interrupted build to resume")
        saved = store.load("00_inputs") or {}
        try:
            inputs = service.validate_inputs(saved, cfg)
        except service.ValidationError as e:
            return _error(400, f"the interrupted build cannot be resumed: {e}")
        return _start("plan", service.build_plan_job(cfg, storage, environ, inputs))

    # --- lessons ---

    @app.get("/api/lesson/{day}")
    def get_lesson(day: int):
        lesson = storage.load_lesson(day)
        if lesson is None:
            return _error(404, f"day {day} has no lesson yet")
        return service.public_lesson(lesson)

    @app.post("/api/lesson/{day}", status_code=202)
    def post_lesson(day: int):
        plan, missing = plan_or_error()
        if missing:
            return missing
        if not 1 <= day <= plan["total_days"]:
            return _error(400, f"day must be between 1 and {plan['total_days']}")
        if storage.load_lesson(day) is not None:
            return JSONResponse({"already": True}, status_code=200)
        return _start("lesson", service.build_lesson_job(cfg, storage, day))

    @app.post("/api/lesson/{day}/quiz")
    def post_quiz(day: int, body: QuizRequest):
        try:
            return service.submit_quiz(storage, day, body.answers)
        except service.ValidationError as e:
            return _error(400, str(e))

    @app.post("/api/day/{day}/complete")
    def post_complete(day: int):
        try:
            return service.complete_day(storage, day)
        except service.ValidationError as e:
            return _error(400, str(e))

    # --- jobs ---

    def _start(kind: str, work):
        try:
            job = app.state.runner.start(kind, work)
        except JobBusy as e:
            return _error(409, str(e))
        return JSONResponse({"job_id": job.id}, status_code=202)

    def _artifacts() -> list[str]:
        store = storage.build_store()
        return [name for name in ARTIFACT_NAMES if store.path(name).exists()]

    @app.get("/api/jobs/{job_id}")
    def get_job(job_id: str):
        job = app.state.runner.get(job_id)
        if job is None:
            return _error(404, "unknown job")
        return {"id": job.id, "kind": job.kind, "state": job.state, "error": job.error,
                "artifacts": _artifacts() if job.kind == "plan" else [],
                "events": [asdict(e) for e in job.events]}

    @app.get("/api/jobs/{job_id}/events")
    def get_job_events(job_id: str, request: Request):
        job = app.state.runner.get(job_id)
        if job is None:
            return _error(404, "unknown job")
        start = int(request.query_params.get("from", 0))

        def stream():
            for event in app.state.runner.events_from(job, start):
                if event is None:
                    yield ": ping\n\n"
                else:
                    yield f"data: {json.dumps(asdict(event))}\n\n"

        return StreamingResponse(stream(), media_type="text/event-stream",
                                 headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})

    # --- the built UI ---

    if (dist_dir / "index.html").exists():
        if (dist_dir / "assets").is_dir():
            app.mount("/assets", StaticFiles(directory=dist_dir / "assets"), name="assets")

        @app.get("/{full_path:path}")
        def spa(full_path: str):
            candidate = dist_dir / full_path
            if full_path and candidate.is_file():
                return FileResponse(candidate)
            return FileResponse(dist_dir / "index.html")
    else:
        @app.get("/")
        def no_ui():
            return PlainTextResponse(NO_UI)

    return app
```

- [ ] **Step 6: Run the test to verify it passes**

Run: `.venv/Scripts/python.exe -m pytest demo/tests/test_web_api.py -q`
Expected: PASS

- [ ] **Step 7: Run the whole suite**

Run: `.venv/Scripts/python.exe -m pytest demo/tests -q`
Expected: PASS

- [ ] **Step 8: Commit**

```bash
git add demo/delivery/web/app.py demo/delivery/web/models.py demo/tests/test_web_api.py requirements.txt
git commit -m "Serve the demo over HTTP with a FastAPI adapter"
```

---

### Task 5: The `web` command

**Files:**
- Modify: `demo/delivery/cli.py` (add `cmd_web`, register it, extend the docstring)
- Modify: `demo/demo.py` (docstring only)
- Test: `demo/tests/test_cli.py` (append)

**Interfaces:**
- Consumes: `create_app` from Task 4.
- Produces: `cli.cmd_web(cfg, storage, *, host="127.0.0.1", port=8000, open_browser=True)`.

- [ ] **Step 1: Write the failing test**

Append to `demo/tests/test_cli.py`:

```python
def test_web_command_is_registered():
    assert cli.COMMANDS["web"] is cli.cmd_web


def test_web_serves_the_app_on_localhost(storage):
    with patch("uvicorn.run") as run, patch("webbrowser.open") as browser:
        cli.cmd_web(CFG, storage, port=8123)
    run.assert_called_once()
    assert run.call_args.kwargs["host"] == "127.0.0.1"
    assert run.call_args.kwargs["port"] == 8123
    browser.assert_called_once_with("http://127.0.0.1:8123")


def test_web_can_skip_the_browser(storage):
    with patch("uvicorn.run"), patch("webbrowser.open") as browser:
        cli.cmd_web(CFG, storage, open_browser=False)
    browser.assert_not_called()
```

- [ ] **Step 2: Run the test to verify it fails**

Run: `.venv/Scripts/python.exe -m pytest demo/tests/test_cli.py -q`
Expected: FAIL with `AttributeError: module 'delivery.cli' has no attribute 'cmd_web'`

- [ ] **Step 3: Write the implementation**

In `demo/delivery/cli.py`, add to the module docstring's command list:

```
  web      Serve the browser interface on http://127.0.0.1:8000.
```

Add this function just before the `COMMANDS` dict:

```python
def cmd_web(cfg: dict, storage: JsonStorage, *, host: str = "127.0.0.1", port: int = 8000,
            open_browser: bool = True) -> None:
    """Serve the API and the built SPA from one process.

    fastapi and uvicorn are imported here, not at module level, so the four original commands
    keep working on an install that only has requests.
    """
    import webbrowser

    import uvicorn

    from delivery.web.app import create_app

    url = f"http://{host}:{port}"
    print(f"StudyPlanAI is at {url}   (Ctrl+C to stop)")
    if open_browser:
        webbrowser.open(url)
    uvicorn.run(create_app(cfg, storage), host=host, port=port, log_level="warning")
```

Register it:

```python
COMMANDS = {
    "create": cmd_create,
    "today": cmd_today,
    "status": cmd_status,
    "reset": cmd_reset,
    "web": cmd_web,
}
```

In `demo/demo.py`, add the same line to the docstring's command list.

- [ ] **Step 4: Run the test to verify it passes**

Run: `.venv/Scripts/python.exe -m pytest demo/tests/test_cli.py -q`
Expected: PASS

- [ ] **Step 5: Check the command by hand**

Run: `cd demo && python demo.py web`
Expected: the browser opens on a plain-text page explaining how to build the UI. Stop with Ctrl+C.

- [ ] **Step 6: Commit**

```bash
git add demo/delivery/cli.py demo/demo.py demo/tests/test_cli.py
git commit -m "Add the web command to the demo CLI"
```

---

### Task 6: Frontend scaffold, API client and shell

**Files:**
- Create: `FrontEnd/package.json`, `FrontEnd/vite.config.js`, `FrontEnd/index.html`, `FrontEnd/.gitignore`
- Create: `FrontEnd/src/main.jsx`, `FrontEnd/src/state.jsx`, `FrontEnd/src/App.jsx`, `FrontEnd/src/api.js`, `FrontEnd/src/theme.css`
- Create: `FrontEnd/src/components/SettingsPanel.jsx`
- Modify: `.gitignore` at the repository root (ignore `FrontEnd/node_modules` and `FrontEnd/dist`)

**Interfaces:**
- Consumes: the API from Task 4.
- Produces, from `api.js`: `getState`, `getPlan`, `deletePlan`, `createPlan(body)`, `resumePlan()`, `getLesson(day)`, `generateLesson(day)`, `submitQuiz(day, answers)`, `completeDay(day)`, `getJob(id)`, `subscribeJob(id, from, {onEvent, onEnd})` returning an unsubscribe function, and `ApiError` carrying `status` and `message`.
  From `state.jsx`: `StateProvider({ children })` and `useAppState() -> { state, refresh, offline }`.
  The context lives in its own file so pages can read it without importing `App.jsx`, which imports
  them — a cycle that survives a bundler but breaks Vite's hot reload.

- [ ] **Step 1: Scaffold the project**

`FrontEnd/package.json`:

```json
{
  "name": "studyplanai-frontend",
  "private": true,
  "type": "module",
  "scripts": {
    "dev": "vite",
    "build": "vite build",
    "preview": "vite preview"
  },
  "dependencies": {
    "react": "^18.3.1",
    "react-dom": "^18.3.1",
    "react-router-dom": "^6.26.0"
  },
  "devDependencies": {
    "@vitejs/plugin-react": "^4.3.1",
    "vite": "^5.4.0"
  }
}
```

`FrontEnd/vite.config.js`:

```js
import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// The dev server proxies the API to the Python process, so the app runs the same
// way in development and from FrontEnd/dist.
export default defineConfig({
  plugins: [react()],
  server: { port: 5173, proxy: { '/api': 'http://127.0.0.1:8000' } },
})
```

`FrontEnd/index.html`:

```html
<!doctype html>
<html lang="it">
  <head>
    <meta charset="utf-8" />
    <meta name="viewport" content="width=device-width, initial-scale=1" />
    <title>StudyPlanAI</title>
  </head>
  <body>
    <div id="root"></div>
    <script type="module" src="/src/main.jsx"></script>
  </body>
</html>
```

`FrontEnd/.gitignore`:

```
node_modules/
dist/
```

Append to the repository-root `.gitignore`:

```
FrontEnd/node_modules/
FrontEnd/dist/
```

Run: `cd FrontEnd && npm install`

- [ ] **Step 2: Write the API client**

`FrontEnd/src/api.js`:

```js
// The only module that talks to the server. Every call returns parsed JSON or throws ApiError.

export class ApiError extends Error {
  constructor(status, message) {
    super(message)
    this.status = status
  }
}

async function request(path, options = {}) {
  let response
  try {
    response = await fetch(`/api${path}`, {
      headers: { 'Content-Type': 'application/json' },
      ...options,
    })
  } catch {
    throw new ApiError(0, 'Il server non risponde. È in esecuzione python demo.py web?')
  }
  if (response.status === 204) return null
  const body = await response.json().catch(() => ({}))
  if (!response.ok) throw new ApiError(response.status, body.error || `Errore ${response.status}`)
  return body
}

const post = (path, body) =>
  request(path, { method: 'POST', body: body === undefined ? undefined : JSON.stringify(body) })

export const getState = () => request('/state')
export const getPlan = () => request('/plan')
export const deletePlan = () => request('/plan', { method: 'DELETE' })
export const createPlan = (body) => post('/plan', body)
export const resumePlan = () => post('/plan/resume')
export const getLesson = (day) => request(`/lesson/${day}`)
export const generateLesson = (day) => post(`/lesson/${day}`)
export const submitQuiz = (day, answers) => post(`/lesson/${day}/quiz`, { answers })
export const completeDay = (day) => post(`/day/${day}/complete`)
export const getJob = (id) => request(`/jobs/${id}`)

// Follow a job's events. Returns a function that stops listening.
export function subscribeJob(id, from, { onEvent, onEnd }) {
  const source = new EventSource(`/api/jobs/${id}/events?from=${from}`)
  source.onmessage = (message) => {
    const event = JSON.parse(message.data)
    onEvent(event)
    if (event.type === 'done' || event.type === 'error') {
      source.close()
      onEnd(event)
    }
  }
  source.onerror = () => source.close()
  return () => source.close()
}
```

- [ ] **Step 3: Write the shell**

`FrontEnd/src/main.jsx`:

```jsx
import React from 'react'
import { createRoot } from 'react-dom/client'
import { BrowserRouter } from 'react-router-dom'
import App from './App.jsx'
import { StateProvider } from './state.jsx'
import './theme.css'

createRoot(document.getElementById('root')).render(
  <React.StrictMode>
    <BrowserRouter>
      <StateProvider>
        <App />
      </StateProvider>
    </BrowserRouter>
  </React.StrictMode>,
)
```

`FrontEnd/src/state.jsx` — loads `/api/state` once and shares it. It is a separate file because
`App.jsx` imports the pages and the pages need the context: putting it in `App.jsx` would make every
page import the module that imports it.

```jsx
import { createContext, useCallback, useContext, useEffect, useState } from 'react'
import { getState } from './api.js'

const StateContext = createContext(null)
export const useAppState = () => useContext(StateContext)

export function StateProvider({ children }) {
  const [state, setState] = useState(null)
  const [offline, setOffline] = useState(false)

  const refresh = useCallback(async () => {
    try {
      setState(await getState())
      setOffline(false)
    } catch {
      setOffline(true)
    }
  }, [])

  useEffect(() => { refresh() }, [refresh])
  useEffect(() => {
    if (!offline) return undefined
    const timer = setInterval(refresh, 3000)
    return () => clearInterval(timer)
  }, [offline, refresh])

  return (
    <StateContext.Provider value={{ state, refresh, offline }}>{children}</StateContext.Provider>
  )
}
```

`FrontEnd/src/App.jsx` — the header, the settings panel, the offline banner and the routes:

```jsx
import { useState } from 'react'
import { Link, Route, Routes } from 'react-router-dom'
import SettingsPanel from './components/SettingsPanel.jsx'
import Today from './pages/Today.jsx'
import NewPlan from './pages/NewPlan.jsx'
import Lesson from './pages/Lesson.jsx'
import Plan from './pages/Plan.jsx'
import { useAppState } from './state.jsx'

export default function App() {
  const { offline } = useAppState()
  const [settingsOpen, setSettingsOpen] = useState(false)

  return (
    <>
      {offline && <div className="banner">Server non raggiungibile. Riprovo…</div>}
      <header className="topbar">
        <Link to="/" className="brand">StudyPlanAI</Link>
        <nav>
          <Link to="/">Oggi</Link>
          <Link to="/plan">Piano</Link>
          <button className="link" onClick={() => setSettingsOpen(true)}>Impostazioni</button>
        </nav>
      </header>
      {settingsOpen && <SettingsPanel onClose={() => setSettingsOpen(false)} />}
      <main>
        <Routes>
          <Route path="/" element={<Today />} />
          <Route path="/new" element={<NewPlan />} />
          <Route path="/plan" element={<Plan />} />
          <Route path="/day/:day" element={<Lesson />} />
        </Routes>
      </main>
    </>
  )
}
```

`FrontEnd/src/components/SettingsPanel.jsx`:

```jsx
import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { deletePlan } from '../api.js'
import { useAppState } from '../state.jsx'

export default function SettingsPanel({ onClose }) {
  const { state, refresh } = useAppState()
  const [confirming, setConfirming] = useState(false)
  const navigate = useNavigate()
  const config = state?.config

  async function reset() {
    await deletePlan()
    await refresh()
    onClose()
    navigate('/new')
  }

  return (
    <div className="overlay" onClick={onClose}>
      <aside className="panel" onClick={(e) => e.stopPropagation()}>
        <h2>Impostazioni</h2>
        <dl>
          <dt>Modello</dt><dd>{config?.model}</dd>
          <dt>Backend</dt><dd>{config?.backend}</dd>
          <dt>Lingua</dt><dd>{config?.language}</dd>
          <dt>Ricerca web</dt><dd>{config?.search_enabled ? 'attiva' : 'disattivata'}</dd>
        </dl>
        <p className="muted">Si cambiano in demo/config.json.</p>
        {confirming ? (
          <div className="row">
            <button className="danger" onClick={reset}>Sì, cancella tutto</button>
            <button onClick={() => setConfirming(false)}>Annulla</button>
          </div>
        ) : (
          <button className="danger" onClick={() => setConfirming(true)}>Cancella il piano</button>
        )}
        <button className="link close" onClick={onClose}>Chiudi</button>
      </aside>
    </div>
  )
}
```

- [ ] **Step 4: Write the stylesheet**

`FrontEnd/src/theme.css` — one file, custom properties, light and dark from the OS setting.
Required rules: `:root` tokens (`--bg`, `--surface`, `--text`, `--muted`, `--accent`, `--border`,
`--ok`, `--bad`) with a `@media (prefers-color-scheme: dark)` override; `body` using the system font
stack with `line-height: 1.65`; `.topbar` as a sticky flex header; `main` capped at `72rem` and
centred; `.reading` capped at `38rem` for the explanation column; `.card`, `.btn`/`button`,
`button.link`, `.danger`, `.muted`, `.banner`, `.overlay`, `.panel`, `.row`, `.stack` utilities.
No animation except a 150ms colour transition on interactive elements.

- [ ] **Step 5: Verify the app builds and runs**

Run in one terminal: `cd demo && python demo.py web`
Run in another: `cd FrontEnd && npm run dev`
Open `http://localhost:5173`. Expected: the header renders, Settings shows the model from
`config.json`, and the browser console has no errors. The pages themselves are stubs until Task 7 —
create `Today.jsx`, `NewPlan.jsx`, `Plan.jsx` and `Lesson.jsx` now, each exporting a component that
renders its own name, so the app compiles.

- [ ] **Step 6: Commit**

```bash
git add FrontEnd .gitignore
git commit -m "Scaffold the React frontend with its API client and shell"
```

---

### Task 7: Today and Plan pages

**Files:**
- Create: `FrontEnd/src/pages/Today.jsx` (replacing the stub)
- Create: `FrontEnd/src/pages/Plan.jsx` (replacing the stub)
- Create: `FrontEnd/src/components/ProgressBar.jsx`

**Interfaces:**
- Consumes: `useAppState()`, `getPlan`, `api.js`.
- Produces: nothing other pages import, except `ProgressBar({ value, max })`.

- [ ] **Step 1: Write ProgressBar**

```jsx
export default function ProgressBar({ value, max }) {
  const pct = max > 0 ? Math.round((value / max) * 100) : 0
  return (
    <div className="progress" role="progressbar" aria-valuenow={value} aria-valuemax={max}>
      <div className="progress-fill" style={{ width: `${pct}%` }} />
      <span className="progress-label">{value} / {max} giorni</span>
    </div>
  )
}
```

- [ ] **Step 2: Write the Today page**

Behaviour, exactly:
- While `state` is null, render nothing.
- If `state.has_plan` is false, `<Navigate to="/new" replace />`.
- Load the plan with `getPlan()` on mount.
- `current_day > total_days` → a completion card with a link to `/new`.
- Otherwise a card with: `Giorno N di M`, the day's `title`, its `goal`, `minutes_per_day` minutes,
  and a primary button linking to `/day/N`.
- Below the card: `<ProgressBar value={current_day - 1} max={total_days} />` and, when
  `plan_summary.streak > 0`, `Sei di fila da {streak} giorni`.

```jsx
import { useEffect, useState } from 'react'
import { Link, Navigate } from 'react-router-dom'
import { getPlan } from '../api.js'
import { useAppState } from '../state.jsx'
import ProgressBar from '../components/ProgressBar.jsx'

export default function Today() {
  const { state } = useAppState()
  const [plan, setPlan] = useState(null)

  useEffect(() => {
    if (state?.has_plan) getPlan().then(setPlan).catch(() => setPlan(null))
  }, [state?.has_plan])

  if (!state) return null
  if (!state.has_plan) return <Navigate to="/new" replace />
  if (!plan) return <p className="muted">Carico il piano…</p>

  const day = plan.current_day
  if (day > plan.total_days) {
    return (
      <section className="card">
        <h1>Piano completato</h1>
        <p>Hai finito «{plan.topic}» in {plan.total_days} giorni.</p>
        <Link className="btn" to="/new">Inizia un nuovo argomento</Link>
      </section>
    )
  }

  const info = plan.days[day - 1]
  return (
    <>
      <section className="card">
        <p className="muted">Giorno {day} di {plan.total_days} — {plan.topic}</p>
        <h1>{info.title}</h1>
        <p>{info.goal}</p>
        <p className="muted">{plan.minutes_per_day} minuti</p>
        <Link className="btn primary" to={`/day/${day}`}>Inizia</Link>
      </section>
      <ProgressBar value={day - 1} max={plan.total_days} />
      {state.plan_summary?.streak > 0 && (
        <p className="muted">Sei di fila da {state.plan_summary.streak} giorni.</p>
      )}
    </>
  )
}
```

- [ ] **Step 3: Write the Plan page**

Behaviour: load the plan; render every day as a row with a status marker (`✓` when
`progress[day].completed_on` exists, `▸` when `day === current_day`, blank otherwise), the title,
`Ripasso` when `kind === 'review'`, and the score as `3/4` when `progress[day].score` is a number.
Completed days and the current day link to `/day/N`; future days do not.

```jsx
import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { getPlan } from '../api.js'

export default function Plan() {
  const [plan, setPlan] = useState(null)
  useEffect(() => { getPlan().then(setPlan).catch(() => setPlan(null)) }, [])
  if (!plan) return <p className="muted">Nessun piano.</p>

  const progress = plan.progress || {}
  return (
    <section>
      <h1>{plan.topic}</h1>
      <p className="muted">
        {plan.total_days} giorni × {plan.minutes_per_day} min — livello {plan.level}
      </p>
      {plan.summary && <p className="reading">{plan.summary}</p>}
      <ol className="daylist">
        {plan.days.map((d) => {
          const done = Boolean(progress[String(d.day)]?.completed_on)
          const score = progress[String(d.day)]?.score
          const open = done || d.day <= plan.current_day
          const label = (
            <>
              <span className="mark">{done ? '✓' : d.day === plan.current_day ? '▸' : ''}</span>
              <span className="daynum">Giorno {d.day}</span>
              <span className="daytitle">{d.title}</span>
              {d.kind === 'review' && <span className="tag">Ripasso</span>}
              {typeof score === 'number' && (
                <span className="score">{score}/{progress[String(d.day)].total}</span>
              )}
            </>
          )
          return (
            <li key={d.day} className={done ? 'done' : d.day === plan.current_day ? 'current' : ''}>
              {open ? <Link to={`/day/${d.day}`}>{label}</Link> : <span>{label}</span>}
            </li>
          )
        })}
      </ol>
    </section>
  )
}
```

- [ ] **Step 4: Verify by hand**

With `demo/data/plan.json` present (copy an existing one, or generate a 3-day plan first), run the
dev server and check: Today shows the current day and the progress bar; Plan lists every day with
the right markers; future days are not clickable.

- [ ] **Step 5: Commit**

```bash
git add FrontEnd/src
git commit -m "Add the Today and Plan screens"
```

---

### Task 8: New plan and build progress

**Files:**
- Create: `FrontEnd/src/pages/NewPlan.jsx` (replacing the stub)
- Create: `FrontEnd/src/components/StageList.jsx`
- Create: `FrontEnd/src/components/JobProgress.jsx`

**Interfaces:**
- Consumes: `createPlan`, `resumePlan`, `getJob`, `subscribeJob`, `useAppState`.
- Produces: `JobProgress({ jobId, kind, onDone, onError })` — reused by Task 9.

- [ ] **Step 1: Write StageList**

The seven artifacts, in pipeline order, with the label shown to the user. A stage is `done` when its
artifact name is in `artifacts`, `active` when it is the first one that is not, `todo` after that.

```jsx
const STAGES = [
  ['00_inputs', 'Impostazioni'],
  ['01_queries', 'Ricerca web'],
  ['02_sources', 'Fonti'],
  ['03_curriculum', 'Programma'],
  ['04_schedule', 'Calendario'],
  ['05_review', 'Revisione'],
  ['06_repair', 'Correzioni'],
]

export default function StageList({ artifacts }) {
  const firstTodo = STAGES.findIndex(([name]) => !artifacts.includes(name))
  return (
    <ol className="stages">
      {STAGES.map(([name, label], i) => {
        const status = artifacts.includes(name) ? 'done' : i === firstTodo ? 'active' : 'todo'
        return <li key={name} className={status}>{label}</li>
      })}
    </ol>
  )
}
```

- [ ] **Step 2: Write JobProgress**

Behaviour: on mount fetch `getJob(jobId)` to get the events already produced and the artifacts, then
`subscribeJob(jobId, events.length, …)`. Append every event to a log. Poll `getJob` every 3 seconds
while running, only to refresh `artifacts`. On a `done` event call `onDone(job.result)` after one
final `getJob`; on `error` call `onError(text)`.

```jsx
import { useEffect, useState } from 'react'
import { getJob, subscribeJob } from '../api.js'
import StageList from './StageList.jsx'

export default function JobProgress({ jobId, kind, onDone, onError }) {
  const [events, setEvents] = useState([])
  const [artifacts, setArtifacts] = useState([])

  useEffect(() => {
    let stop = () => {}
    let poll
    getJob(jobId).then((job) => {
      setEvents(job.events)
      setArtifacts(job.artifacts)
      if (job.state !== 'running') {
        return job.state === 'done' ? onDone(job) : onError(job.error)
      }
      poll = setInterval(() => {
        getJob(jobId).then((j) => setArtifacts(j.artifacts)).catch(() => {})
      }, 3000)
      stop = subscribeJob(jobId, job.events.length, {
        onEvent: (event) => setEvents((list) => [...list, event]),
        onEnd: (event) => {
          clearInterval(poll)
          if (event.type === 'done') getJob(jobId).then(onDone).catch(() => onDone(null))
          else onError(event.text)
        },
      })
    })
    return () => { stop(); clearInterval(poll) }
  }, [jobId])

  return (
    <section className="progressview">
      {kind === 'plan' && <StageList artifacts={artifacts} />}
      <ul className="log">
        {events.filter((e) => e.text).map((e) => (
          <li key={e.i} className={e.type}>{e.text}</li>
        ))}
      </ul>
    </section>
  )
}
```

- [ ] **Step 3: Write the NewPlan page**

Behaviour, in order:
1. If `state.running_job?.kind === 'plan'`, show `JobProgress` for it straight away.
2. Else if `state.interrupted_build` is set, show what it was and two buttons: *Riprendi*
   (calls `resumePlan()`) and *Ricomincia* (dismisses and shows the form).
3. Else the form: topic (text, required, more than 2 characters), total days (number, 1–60, default
   10), minutes per day (number, 10–480, default 60), level (select, three options, default
   `beginner`). Under it: `Modello: {config.model} · lingua {config.language} · ricerca web
   {attiva|disattivata}` and a note that generation takes several minutes.
4. On submit call `createPlan`, then render `JobProgress` for the returned `job_id`.
5. `onDone` → `refresh()` then `navigate('/')`. `onError` → show the message and a *Riprendi* button
   that calls `resumePlan()` and starts a new `JobProgress`.
6. Any `ApiError` from `createPlan` is rendered above the form.

```jsx
import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { createPlan, resumePlan } from '../api.js'
import { useAppState } from '../state.jsx'
import JobProgress from '../components/JobProgress.jsx'

const LEVELS = [['beginner', 'principiante'], ['intermediate', 'intermedio'], ['advanced', 'avanzato']]

export default function NewPlan() {
  const { state, refresh } = useAppState()
  const navigate = useNavigate()
  const [jobId, setJobId] = useState(state?.running_job?.kind === 'plan' ? state.running_job.id : null)
  const [error, setError] = useState(null)
  const [skipResume, setSkipResume] = useState(false)
  const [form, setForm] = useState({ topic: '', total_days: 10, minutes_per_day: 60, level: 'beginner' })

  if (!state) return null
  const config = state.config

  const start = (promise) => promise.then((r) => { setError(null); setJobId(r.job_id) })
                                    .catch((e) => setError(e.message))

  if (jobId) {
    return (
      <>
        {error && <p className="error">{error}</p>}
        <JobProgress
          key={jobId}
          jobId={jobId}
          kind="plan"
          onDone={async () => { await refresh(); navigate('/') }}
          onError={(message) => { setError(message); setJobId(null) }}
        />
      </>
    )
  }

  if (state.interrupted_build && !skipResume) {
    const b = state.interrupted_build
    return (
      <section className="card">
        <h1>C'è una generazione interrotta</h1>
        <p>«{b.topic}» — {b.total_days} giorni × {b.minutes_per_day} min, livello {b.level}.</p>
        {error && <p className="error">{error}</p>}
        <div className="row">
          <button className="primary" onClick={() => start(resumePlan())}>Riprendi</button>
          <button onClick={() => setSkipResume(true)}>Ricomincia da capo</button>
        </div>
      </section>
    )
  }

  function submit(e) {
    e.preventDefault()
    start(createPlan({
      topic: form.topic,
      total_days: Number(form.total_days),
      minutes_per_day: Number(form.minutes_per_day),
      level: form.level,
    }))
  }

  const set = (key) => (e) => setForm({ ...form, [key]: e.target.value })

  return (
    <form className="card stack" onSubmit={submit}>
      <h1>Nuovo piano di studio</h1>
      {error && <p className="error">{error}</p>}
      <label>Cosa vuoi studiare
        <input value={form.topic} onChange={set('topic')} minLength={3} required autoFocus />
      </label>
      <label>Per quanti giorni
        <input type="number" min="1" max="60" value={form.total_days} onChange={set('total_days')} />
      </label>
      <label>Minuti al giorno
        <input type="number" min="10" max="480" value={form.minutes_per_day} onChange={set('minutes_per_day')} />
      </label>
      <label>Livello di partenza
        <select value={form.level} onChange={set('level')}>
          {LEVELS.map(([value, label]) => <option key={value} value={value}>{label}</option>)}
        </select>
      </label>
      <p className="muted">
        Modello: {config.model} · lingua {config.language} · ricerca web{' '}
        {config.search_enabled ? 'attiva' : 'disattivata'}. La generazione richiede alcuni minuti.
      </p>
      <button className="primary" type="submit">Genera il piano</button>
    </form>
  )
}
```

- [ ] **Step 4: Verify by hand**

`python demo.py reset`, then from the browser create a 3-day / 30-minute / beginner plan. Expected:
the stages light up one by one, the log fills, and the app lands on Today when it finishes. Reload
the page mid-build: the progress view comes back with the events replayed, not an empty log.

- [ ] **Step 5: Commit**

```bash
git add FrontEnd/src
git commit -m "Create plans from the browser with live build progress"
```

---

### Task 9: Lesson page

**Files:**
- Create: `FrontEnd/src/pages/Lesson.jsx` (replacing the stub)
- Create: `FrontEnd/src/components/Explanation.jsx`
- Create: `FrontEnd/src/components/Exercise.jsx`
- Create: `FrontEnd/src/components/Quiz.jsx`

**Interfaces:**
- Consumes: `getLesson`, `generateLesson`, `submitQuiz`, `completeDay`, `JobProgress`.
- Produces: nothing other pages import.

- [ ] **Step 1: Write Explanation**

Splits the text on blank lines into paragraphs and puts the key points beside it.

```jsx
export default function Explanation({ text, keyPoints }) {
  const paragraphs = (text || '').split(/\n\s*\n/).filter((p) => p.trim())
  return (
    <div className="lesson-body">
      <article className="reading">
        {paragraphs.map((p, i) => <p key={i}>{p}</p>)}
      </article>
      {keyPoints?.length > 0 && (
        <aside className="keypoints">
          <h3>Punti chiave</h3>
          <ul>{keyPoints.map((k, i) => <li key={i}>{k}</li>)}</ul>
        </aside>
      )}
    </div>
  )
}
```

- [ ] **Step 2: Write Exercise**

```jsx
import { useState } from 'react'

export default function Exercise({ index, exercise }) {
  const [shown, setShown] = useState(false)
  return (
    <div className="exercise">
      <h3>Esercizio {index + 1}</h3>
      <p className="reading">{exercise.question}</p>
      {shown
        ? <p className="solution reading">{exercise.solution}</p>
        : <button onClick={() => setShown(true)}>Mostra la soluzione</button>}
    </div>
  )
}
```

- [ ] **Step 3: Write Quiz**

Holds one selected index per question, submits them all at once, and only then renders the
correction. When `initialResult` is given (the day was already answered), it renders in the
corrected state immediately and does not allow a new submission unless *Riprova* is pressed.

```jsx
import { useState } from 'react'

export default function Quiz({ questions, initialAnswers, initialResult, onSubmit }) {
  const [answers, setAnswers] = useState(initialAnswers || questions.map(() => null))
  const [result, setResult] = useState(initialResult || null)
  const [sending, setSending] = useState(false)

  async function send() {
    setSending(true)
    try {
      setResult(await onSubmit(answers))
    } finally {
      setSending(false)
    }
  }

  function classFor(qi, oi) {
    if (!result) return answers[qi] === oi ? 'option chosen' : 'option'
    const correction = result.corrections[qi]
    if (oi === correction.correct) return 'option correct'
    if (oi === correction.chosen) return 'option wrong'
    return 'option'
  }

  return (
    <div className="quiz">
      {questions.map((q, qi) => (
        <fieldset key={qi}>
          <legend>{qi + 1}. {q.question}</legend>
          {q.options.map((option, oi) => (
            <label key={oi} className={classFor(qi, oi)}>
              <input
                type="radio"
                name={`q${qi}`}
                checked={answers[qi] === oi}
                disabled={Boolean(result)}
                onChange={() => setAnswers(answers.map((a, i) => (i === qi ? oi : a)))}
              />
              {option}
            </label>
          ))}
        </fieldset>
      ))}
      {result ? (
        <p className="score-line">Punteggio: {result.score} su {result.total}</p>
      ) : (
        <button className="primary" onClick={send} disabled={sending}>
          {sending ? 'Correggo…' : 'Correggi'}
        </button>
      )}
    </div>
  )
}
```

- [ ] **Step 4: Write the Lesson page**

Behaviour, in order:
1. Read `day` from the route. `getLesson(day)`; a 404 means it has to be generated.
2. On 404 call `generateLesson(day)`. A `202` gives a `job_id` → render `JobProgress` with
   `kind="lesson"`; `{"already": true}` → re-fetch. A `409` shows "C'è già una generazione in corso".
3. Once the lesson is loaded, render a three-step stepper: *Spiegazione*, *Esercizi*, *Quiz*, with
   the current step visible and Avanti/Indietro buttons. Clicking a step goes there directly.
4. The Quiz step gets `initialAnswers`/`initialResult` from `lesson.answers` and `lesson.result`
   when `lesson.answered` is true. The page never computes a score: `GET /api/lesson/{day}` already
   carries the graded `result` for a day that was answered.
5. Below the quiz: **Segna come completato** → `completeDay(day)` → `refresh()` → navigate to `/`.
   Hidden when the day is already in `progress`.

```jsx
import { useEffect, useState } from 'react'
import { useNavigate, useParams } from 'react-router-dom'
import { completeDay, generateLesson, getLesson, submitQuiz } from '../api.js'
import { useAppState } from '../state.jsx'
import Explanation from '../components/Explanation.jsx'
import Exercise from '../components/Exercise.jsx'
import JobProgress from '../components/JobProgress.jsx'
import Quiz from '../components/Quiz.jsx'

const STEPS = ['Spiegazione', 'Esercizi', 'Quiz']

export default function Lesson() {
  const day = Number(useParams().day)
  const { refresh } = useAppState()
  const navigate = useNavigate()
  const [lesson, setLesson] = useState(null)
  const [jobId, setJobId] = useState(null)
  const [error, setError] = useState(null)
  const [step, setStep] = useState(0)

  async function load() {
    try {
      setLesson(await getLesson(day))
    } catch (e) {
      if (e.status !== 404) return setError(e.message)
      try {
        const started = await generateLesson(day)
        if (started?.job_id) setJobId(started.job_id)
        else setLesson(await getLesson(day))
      } catch (e2) {
        setError(e2.message)
      }
    }
  }

  useEffect(() => { setLesson(null); setStep(0); load() }, [day])

  if (error) return <p className="error">{error}</p>
  if (jobId) {
    return (
      <JobProgress
        jobId={jobId} kind="lesson"
        onDone={() => { setJobId(null); load() }}
        onError={(message) => { setJobId(null); setError(message) }}
      />
    )
  }
  if (!lesson) return <p className="muted">Preparo la lezione…</p>

  const answered = lesson.answered

  return (
    <article>
      <p className="muted">Giorno {day}</p>
      <h1>{lesson.title}</h1>
      <nav className="stepper">
        {STEPS.map((label, i) => (
          <button key={label} className={i === step ? 'step active' : 'step'} onClick={() => setStep(i)}>
            {label}
          </button>
        ))}
      </nav>

      {step === 0 && <Explanation text={lesson.explanation} keyPoints={lesson.key_points} />}
      {step === 1 && lesson.exercises.map((ex, i) => <Exercise key={i} index={i} exercise={ex} />)}
      {step === 2 && (
        <>
          <Quiz
            questions={lesson.quiz}
            initialAnswers={answered ? lesson.answers : null}
            initialResult={answered ? lesson.result : null}
            onSubmit={(answers) => submitQuiz(day, answers)}
          />
          <button
            className="primary complete"
            onClick={async () => { await completeDay(day); await refresh(); navigate('/') }}
          >
            Segna come completato
          </button>
        </>
      )}

      <div className="row">
        <button disabled={step === 0} onClick={() => setStep(step - 1)}>Indietro</button>
        <button disabled={step === STEPS.length - 1} onClick={() => setStep(step + 1)}>Avanti</button>
      </div>
    </article>
  )
}
```

- [ ] **Step 5: Verify by hand**

Open Today → Inizia. Expected: the generation progress appears, then the explanation in a narrow
column with the key points beside it; solutions are hidden until asked for; the quiz shows nothing
until *Correggi*, then marks the right and wrong options and the score; *Segna come completato*
returns to Today on day 2. Reopen day 1 from the Plan page: the quiz comes back already corrected.

- [ ] **Step 6: Commit**

```bash
git add FrontEnd/src
git commit -m "Add the lesson screen with exercises and a graded quiz"
```

---

### Task 10: Documentation and end-to-end check

**Files:**
- Modify: `CLAUDE.md`, `README.md`, `roadmap.md`
- Create: `FrontEnd/README.md`

- [ ] **Step 1: Run the full test suite**

Run: `.venv/Scripts/python.exe -m pytest demo/tests -q`
Expected: PASS, every test

- [ ] **Step 2: Run the end-to-end check**

1. `cd FrontEnd && npm run build`
2. `cd demo && python demo.py reset`
3. `python demo.py web` — the browser opens on the built SPA, not the plain-text page
4. Create a 3-day / 30-minute / beginner plan from the browser
5. Study day 1: read, reveal a solution, answer the quiz, mark it completed
6. `python demo.py status` in a terminal — it must show day 2 as current, proving the CLI and the
   browser share the same files
7. Check that `demo/data/plan.json` has exactly 3 entries in `days`, a `progress` object with day 1,
   and that `demo/data/lessons/day_01.json` has an `answers` list

- [ ] **Step 3: Update the docs**

In `CLAUDE.md` → "Current stage: DEMO" → "In scope", add after the CLI bullet:

```markdown
- Browser interface: a React + Vite SPA in `FrontEnd/` over a FastAPI adapter in `demo/delivery/web/`
  (`python demo.py web`). It drives the same four inputs, shows build progress over SSE, delivers the
  daily lesson and grades the quiz. Design: `docs/superpowers/specs/2026-09-04-web-frontend-design.md`.
  The CLI keeps working unchanged.
- Quiz grading and per-day progress: `plan.json → progress` and `day_NN.json → answers`.
```

In the same file's "How to test a change", add a step 6:

```markdown
6. Browser: `cd FrontEnd && npm run build`, then `cd demo && python demo.py web` and repeat steps 2–4
   from the interface. Frontend changes only need `npm run dev` with the Python server running.
```

Update the dependency line in "Conventions" to mention `fastapi`, `uvicorn` and `httpx`, and note
that `FrontEnd/` is the only Node toolchain in the repository.

In `roadmap.md`, mark under Phase 1 that the interactive quiz and the progress model are done
through the browser, and note in Phase 5 that a first web UI already exists as part of the demo.

In `README.md`, add a "Browser interface" section with the two commands from Step 2.

Create `FrontEnd/README.md` with: what it is, `npm install`, `npm run dev` (needs
`python demo.py web` running), `npm run build`, and a one-paragraph map of `src/`.

- [ ] **Step 4: Commit**

```bash
git add CLAUDE.md README.md roadmap.md FrontEnd/README.md
git commit -m "Document the browser interface"
```

---

## Self-Review

**Spec coverage.** Section 3 architecture → Tasks 1, 3, 4. Section 3.1 progress streaming → Tasks 1,
4, 8. Section 3.2 jobs → Task 1. Section 4.1–4.3 API → Task 4. Section 4.4 static files → Task 4
Step 5. Section 5 storage → Task 2. Section 6.1 structure → Task 6. Section 6.2 pages → Tasks 7, 8,
9. Section 6.3 look → Task 6 Step 4. Section 7 errors → Task 4 (`_error`), Task 6 (`ApiError`, the
offline banner), Task 8 (resume on failure). Section 8 testing → Tasks 1–5. Section 9 running it →
Task 5, Task 10.

**Deviation from the spec, deliberate:** `GET /api/state` also returns `plan_summary`
(`topic`, `current_day`, `total_days`, `completed`, `streak`), because the streak is domain
arithmetic and the spec forbids domain logic in the frontend. The spec has been updated to match.

**Type consistency.** `record_progress(day, entry)` is called with `{"score", "total"}` in
`submit_quiz` and `{"completed_on"}` in `complete_day`, both matching Task 2. `JobRunner.start(kind,
work)` is called in `app.py` through `_start`, matching Task 1. `events_from(job, index, heartbeat)`
is called with two positional arguments in `app.py` and with `heartbeat` in the tests. `public_lesson`
returns `answered`, which `Lesson.jsx` reads. `JobProgress` is given `jobId`, `kind`, `onDone`,
`onError` in both Task 8 and Task 9.
