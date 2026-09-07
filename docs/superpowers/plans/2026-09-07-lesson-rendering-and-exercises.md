# Lesson Rendering and Extra Exercises Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Render the lesson's LaTeX, bold and code in the browser, let the reader ask for more exercises, validate the lesson the way every other model reply is validated, and restyle the four screens.

**Architecture:** The lesson text becomes a small, deliberate markup vocabulary produced by `prompts/lesson.txt` and interpreted in exactly one React component (`FormattedText.jsx`, react-markdown + KaTeX, raw HTML off). A new role in `core/exercises.py` adds three exercises at a time to a lesson already on disk, through the same single-job runner, capped at twelve per day. `core/lesson.py` gains the validator the lesson has never had, used by both deliveries, on top of a retry helper extracted from the existing `call_role`.

**Tech Stack:** Python 3.10+ (stdlib + requests, fastapi, uvicorn; pytest with httpx for tests), React 18 + Vite, react-markdown 9, remark-math 6, rehype-katex 7, katex 0.16.

**Spec:** `docs/superpowers/specs/2026-09-07-lesson-rendering-and-exercises-design.md`

## Global Constraints

- Language: **English** for code, comments, commit messages and docs. Generated lesson content follows `config.json → language` (currently Italian). UI strings shown to the reader are Italian.
- `core/` has no I/O side effects. `backends/` talk to servers, `storage/` owns file paths, `delivery/` owns the interfaces (`cli.py`, `web/`).
- Prompts live in `demo/prompts/*.txt` as `str.format` templates. **Literal braces must be doubled (`{{ }}`)** — a LaTeX formula like `$\sqrt{{x^2+y^2}}$` in a prompt file is written with doubled braces. Never inline a prompt in Python.
- Model output is untrusted: parse through `extract_json()`, then validate the shape. Normalise minor deviations with a warning; raise `ArtifactError` only when the artifact is unusable. `ArtifactError` buys exactly one retry.
- No new Python dependency. `requirements.txt` is not touched. The four new npm packages go in `FrontEnd/package.json` — the only Node toolchain in the repository.
- Nothing is fetched from a CDN at runtime: KaTeX's stylesheet and fonts are bundled by Vite. The app must keep working with no network.
- Tests mock the model and the search API. Run them from the repository root: `.venv/Scripts/python.exe -m pytest demo/tests -q`. Baseline before this plan: **432 passing**.
- `demo/config.json` and `demo/data/*` are git-ignored user data. Never commit them.
- `MAX_EXERCISES_PER_DAY = 12`, `BATCH = 3`.

---

## File Structure

**Created**

- `demo/core/exercises.py` — the "more exercises" role: prompt building, validation, the cap. No I/O.
- `demo/prompts/more_exercises.txt` — its prompt.
- `demo/tests/test_exercises.py` — tests for that role.
- `FrontEnd/src/components/FormattedText.jsx` — the only component that interprets model markup.

**Modified**

- `demo/storage/json_store.py` — atomic `_write_json`; new `append_exercises`.
- `demo/core/context.py` — `call_validated` extracted out of `call_role`.
- `demo/core/lesson.py` — `validate_lesson`, `validate_exercise_list`, `generate_lesson`.
- `demo/delivery/cli.py` — `cmd_today` generates through `generate_lesson`.
- `demo/delivery/web/service.py` — same for the lesson job; new exercises job; `public_lesson` gains `extra_exercises` and `exercises_full` and loses `paragraphs`; `explanation_paragraphs` deleted.
- `demo/delivery/web/app.py` — `POST /api/lesson/{day}/exercises`.
- `demo/prompts/lesson.txt`, `schedule_titles.txt`, `repair_titles.txt` — formatting rules.
- `FrontEnd/package.json`, `FrontEnd/src/main.jsx` — dependencies and the KaTeX stylesheet.
- `FrontEnd/src/api.js`, `pages/Lesson.jsx`, `pages/Today.jsx`, `pages/Plan.jsx`, `components/Explanation.jsx`, `components/Exercise.jsx`, `components/Quiz.jsx` — rendering and the new button.
- `FrontEnd/src/theme.css` — the design pass.
- `demo/tests/test_storage.py`, `test_context.py`, `test_lesson.py`, `test_prompts.py`, `test_web_service.py`, `test_web_api.py`.
- `CLAUDE.md` — the new surface.

---

## Task 1: Atomic JSON writes

Independent of everything else and cheap. Do it first so every later task inherits it.

**Files:**
- Modify: `demo/storage/json_store.py:34-37`
- Test: `demo/tests/test_storage.py`

**Interfaces:**
- Consumes: nothing.
- Produces: `_write_json(path: Path, obj: dict) -> None`, same signature as today. Behaviour change only: the target file is either the old content or the new one, never a half-written mix.

- [ ] **Step 1: Write the failing test**

Append to `demo/tests/test_storage.py`. Check the imports at the top of that file first: it must import `json`, `pytest`, and `_write_json` from `storage.json_store` (add whichever are missing to the existing import lines).

```python
def test_write_json_replaces_the_file_in_one_step(tmp_path):
    path = tmp_path / "plan.json"
    _write_json(path, {"topic": "Algebra"})
    _write_json(path, {"topic": "Regex"})
    assert json.loads(path.read_text(encoding="utf-8")) == {"topic": "Regex"}
    assert list(tmp_path.glob("*.tmp")) == []


def test_write_json_leaves_the_previous_file_intact_when_serialising_fails(tmp_path):
    """A half-written plan.json reads back as 'no plan at all', so the old one must survive."""
    path = tmp_path / "plan.json"
    _write_json(path, {"topic": "Algebra"})
    with pytest.raises(TypeError):
        _write_json(path, {"topic": object()})
    assert json.loads(path.read_text(encoding="utf-8")) == {"topic": "Algebra"}
    assert list(tmp_path.glob("*.tmp")) == []
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `.venv/Scripts/python.exe -m pytest demo/tests/test_storage.py -k write_json -v`
Expected: `test_write_json_leaves_the_previous_file_intact_when_serialising_fails` FAILS — the current code truncates the real file, so after the `TypeError` it contains partial JSON and `json.loads` raises `JSONDecodeError`.

- [ ] **Step 3: Write the implementation**

In `demo/storage/json_store.py`, add `import os` and `import tempfile` to the imports at the top, then replace `_write_json`:

```python
def _write_json(path: Path, obj: dict) -> None:
    """Serialise into a temporary file beside the target, then replace it in one step.

    Writing straight into the target truncates it first, so an interrupt mid-write leaves a
    half-written file. For plan.json that is not a corrupt file the user can inspect: usable_plan()
    correctly reads it as "no plan at all", the interface offers to start over, and the history is
    gone. os.replace is atomic on Windows as well as POSIX.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(dir=path.parent, prefix=f"{path.name}.", suffix=".tmp")
    tmp = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(obj, f, indent=2, ensure_ascii=False)
        os.replace(tmp, path)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
```

- [ ] **Step 4: Run the tests to verify they pass**

Run: `.venv/Scripts/python.exe -m pytest demo/tests/test_storage.py -v`
Expected: PASS, including the 12 storage tests that already existed.

- [ ] **Step 5: Run the whole suite**

Run: `.venv/Scripts/python.exe -m pytest demo/tests -q`
Expected: 434 passed.

- [ ] **Step 6: Commit**

```bash
git add demo/storage/json_store.py demo/tests/test_storage.py
git commit -m "Write JSON through a temporary file so an interrupt cannot truncate a plan"
```

---

## Task 2: One retry implementation, two callers

`call_role` already does model call → validate → one retry, but it is welded to `BuildContext`, which the lesson path does not have. Extract the body; leave the plan pipeline's behaviour bit-for-bit identical.

**Files:**
- Modify: `demo/core/context.py:49-61`
- Test: `demo/tests/test_context.py`

**Interfaces:**
- Consumes: `ArtifactError` (already in this module).
- Produces:
  - `call_validated(model, prompt: str, validator: Callable[[dict], Any], *, warn: Callable[[str], None], label: str = "reply", num_ctx: int | None = None) -> Any` — `validator` takes the raw reply only.
  - `call_role(ctx, stage_name, prompt, validator, *, num_ctx=None) -> dict` — unchanged signature; `validator` still takes `(reply, ctx)`.

- [ ] **Step 1: Write the failing test**

Append to `demo/tests/test_context.py`. Its top already has `sys.path` setup and imports from `core.context`; add `call_validated` to that import line.

```python
def test_call_validated_retries_once_then_returns():
    model = FakeModel([{"bad": True}, {"good": True}])
    warnings = []
    attempts = []

    def validator(reply):
        attempts.append(reply)
        if "good" not in reply:
            raise ArtifactError("not good")
        return reply

    result = call_validated(model, "P", validator, warn=warnings.append, label="Lesson")
    assert result == {"good": True}
    assert model.calls == 2 and len(attempts) == 2
    assert warnings == ["Lesson: reply failed validation (not good); retrying once"]


def test_call_validated_gives_up_after_the_second_failure():
    model = FakeModel([{"bad": 1}, {"bad": 2}])

    def validator(reply):
        raise ArtifactError("never good")

    with pytest.raises(ArtifactError):
        call_validated(model, "P", validator, warn=lambda m: None)
    assert model.calls == 2


def test_call_validated_passes_num_ctx_through():
    model = FakeModel([{"ok": True}])
    call_validated(model, "P", lambda reply: reply, warn=lambda m: None, num_ctx=16384)
    assert model.num_ctx == [16384]
```

`FakeModel` comes from `demo/tests/conftest.py`; add `from conftest import FakeModel` to the imports of `test_context.py` if it is not already there.

- [ ] **Step 2: Run the tests to verify they fail**

Run: `.venv/Scripts/python.exe -m pytest demo/tests/test_context.py -k call_validated -v`
Expected: FAIL with `ImportError: cannot import name 'call_validated'`.

- [ ] **Step 3: Write the implementation**

In `demo/core/context.py`, replace `call_role` with these two functions:

```python
def call_validated(model, prompt: str, validator: Callable, *, warn: Callable[[str], None],
                   label: str = "reply", num_ctx: int | None = None):
    """Ask the model, validate the reply; on ArtifactError retry the same prompt once.

    ModelOutputError (unparseable reply after call_model's own HTTP retry) propagates unchanged.
    `validator` receives the raw reply; a caller that needs more context binds it in a closure.
    """
    for attempt in (1, 2):
        reply = model.complete_json(prompt, num_ctx=num_ctx)
        try:
            return validator(reply)
        except ArtifactError as e:
            if attempt == 2:
                raise
            warn(f"{label}: reply failed validation ({e}); retrying once")


def call_role(ctx: BuildContext, stage_name: str, prompt: str, validator: Callable, *, num_ctx: int | None = None) -> dict:
    """call_validated for a pipeline role: the validator also sees the BuildContext."""
    return call_validated(ctx.model, prompt, lambda reply: validator(reply, ctx),
                          warn=ctx.warn, label=stage_name, num_ctx=num_ctx)
```

- [ ] **Step 4: Run the tests to verify they pass**

Run: `.venv/Scripts/python.exe -m pytest demo/tests/test_context.py -v`
Expected: PASS, including the 6 tests that were there before — they pin `call_role`'s existing behaviour and must not have changed.

- [ ] **Step 5: Run the whole suite**

Run: `.venv/Scripts/python.exe -m pytest demo/tests -q`
Expected: 437 passed.

- [ ] **Step 6: Commit**

```bash
git add demo/core/context.py demo/tests/test_context.py
git commit -m "Free the validate-and-retry loop from the build context"
```

---

## Task 3: The lesson gets a validator

The lesson is the only model reply in the project that reaches disk unvalidated. Both deliveries generate lessons, so the whole generate-validate-retry step moves into `core/lesson.py` and both call it.

**Files:**
- Modify: `demo/core/lesson.py` (whole file)
- Modify: `demo/delivery/web/service.py:162-175` (`build_lesson_job`) and its imports
- Modify: `demo/delivery/cli.py:157-183` (`cmd_today`) and its imports
- Test: `demo/tests/test_lesson.py`, `demo/tests/test_web_api.py`

**Interfaces:**
- Consumes: `call_validated` and `ArtifactError` from Task 2.
- Produces:
  - `validate_exercise_list(value, warn, label: str = "Lesson") -> list[dict]` — used again by Task 8.
  - `validate_lesson(reply, expected_day: int, expected_title: str, warn) -> dict`
  - `generate_lesson(model, plan: dict, day: int, warn) -> dict`

- [ ] **Step 1: Write the failing test**

Append to `demo/tests/test_lesson.py`. Add to its imports:

```python
import pytest
from conftest import FakeModel
from core.context import ArtifactError
from core.lesson import generate_lesson, validate_exercise_list, validate_lesson
```

```python
GOOD = {
    "day": 1, "title": "Numeri", "explanation": "Un testo.", "key_points": ["k1", " "],
    "exercises": [{"question": "q", "solution": "s"}],
    "quiz": [{"question": "Q", "options": ["a", "b", "c", "d"], "answer": 2}],
}


def warns():
    out = []
    return out, out.append


def test_validate_lesson_keeps_a_good_reply_and_drops_blank_key_points():
    seen, warn = warns()
    lesson = validate_lesson(dict(GOOD), 1, "Numeri", warn)
    assert lesson["key_points"] == ["k1"]
    assert lesson["exercises"] == [{"question": "q", "solution": "s"}]
    assert lesson["quiz"] == GOOD["quiz"]
    assert seen == []


def test_validate_lesson_refuses_a_reply_with_no_explanation():
    with pytest.raises(ArtifactError):
        validate_lesson({**GOOD, "explanation": "   "}, 1, "Numeri", warns()[1])


def test_validate_lesson_refuses_a_reply_with_neither_exercises_nor_quiz():
    with pytest.raises(ArtifactError):
        validate_lesson({**GOOD, "exercises": [], "quiz": []}, 1, "Numeri", warns()[1])


def test_validate_lesson_drops_a_question_whose_options_are_not_distinct():
    """Observed on 2026-09-07: two options differing only by a trailing space, identical on screen."""
    seen, warn = warns()
    reply = {**GOOD, "quiz": [{"question": "Q", "options": ["abc", "abc ", "x", "y"], "answer": 0}]}
    lesson = validate_lesson(reply, 1, "Numeri", warn)
    assert lesson["quiz"] == [] and lesson["exercises"]  # survives on its exercises
    assert any("identical options" in w for w in seen)


def test_validate_lesson_drops_a_question_whose_answer_is_out_of_range():
    seen, warn = warns()
    reply = {**GOOD, "quiz": [{"question": "Q", "options": ["a", "b"], "answer": 5}]}
    assert validate_lesson(reply, 1, "Numeri", warn)["quiz"] == []
    assert any("outside its options" in w for w in seen)


def test_validate_lesson_drops_a_question_with_an_empty_option():
    """Removing the blank one instead would shift the indices under the answer."""
    seen, warn = warns()
    reply = {**GOOD, "quiz": [{"question": "Q", "options": ["a", "", "c"], "answer": 2}]}
    assert validate_lesson(reply, 1, "Numeri", warn)["quiz"] == []


def test_validate_lesson_takes_the_day_and_the_title_from_the_plan():
    seen, warn = warns()
    lesson = validate_lesson({**GOOD, "day": 7, "title": ""}, 1, "Numeri", warn)
    assert lesson["day"] == 1 and lesson["title"] == "Numeri"
    assert len(seen) == 2


def test_validate_exercise_list_drops_a_half_written_exercise():
    seen, warn = warns()
    kept = validate_exercise_list(
        [{"question": "q", "solution": "s"}, {"question": "q2"}, "nonsense"], warn)
    assert kept == [{"question": "q", "solution": "s"}]
    assert len(seen) == 2


def test_generate_lesson_retries_once_on_a_bad_reply():
    plan = {**PLAN, "days": [{"day": 1, "title": "Numeri", "goal": "g", "prerequisites": "none"},
                             {"day": 2, "title": "Somme", "goal": "g"}]}
    model = FakeModel([{"explanation": ""}, dict(GOOD)])
    lesson = generate_lesson(model, plan, 1, lambda m: None)
    assert model.calls == 2 and lesson["title"] == "Numeri"
    assert "Today is DAY 1 of 2" in model.prompts[0]
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `.venv/Scripts/python.exe -m pytest demo/tests/test_lesson.py -v`
Expected: FAIL with `ImportError: cannot import name 'validate_lesson' from 'core.lesson'`.

- [ ] **Step 3: Write the implementation**

Replace the contents of `demo/core/lesson.py` with:

```python
"""The daily lesson: its prompt, its validator, and the one call that produces it.

Both deliveries generate lessons, so the whole generate-validate-retry step lives here rather than
once in cmd_today and once in the web job.
"""

from core.context import ArtifactError, call_validated
from core.prompts import load_prompt

MIN_OPTIONS = 2
STEP = "Lesson"


def build_lesson_prompt(plan: dict, day: int) -> str:
    info = plan["days"][day - 1]
    outline = "\n".join(f"  Day {d['day']}: {d['title']}" for d in plan["days"])
    return load_prompt("lesson").format(
        topic=plan["topic"],
        level=plan["level"],
        minutes_per_day=plan["minutes_per_day"],
        explanation_minutes=max(5, int(plan["minutes_per_day"] * 0.4)),
        language=plan.get("language", "English"),
        plan_outline=outline,
        day=day,
        total_days=plan["total_days"],
        title=info["title"],
        goal=info.get("goal", ""),
        prerequisites=info.get("prerequisites", "none"),
    )


def _clean(value) -> str:
    return str(value if value is not None else "").strip()


def _string_list(value) -> list[str]:
    return [s for s in (_clean(v) for v in value) if s] if isinstance(value, list) else []


def validate_exercise_list(value, warn, label: str = STEP) -> list[dict]:
    """The {question, solution} pairs in `value`; anything else is dropped with a warning."""
    kept = []
    if not isinstance(value, list):
        return kept
    for i, item in enumerate(value, start=1):
        question = _clean(item.get("question")) if isinstance(item, dict) else ""
        solution = _clean(item.get("solution")) if isinstance(item, dict) else ""
        if not question or not solution:
            warn(f"{label}: exercise #{i} has no question or no solution; dropped")
            continue
        kept.append({"question": question, "solution": solution})
    return kept


def validate_quiz(value, warn) -> list[dict]:
    """The answerable questions in `value`. A question is dropped whole, never repaired.

    Removing one bad option would shift the indices underneath `answer` and silently mark a
    different option correct, so anything wrong with the options costs the whole question.
    """
    kept = []
    if not isinstance(value, list):
        return kept
    for i, q in enumerate(value, start=1):
        question = _clean(q.get("question")) if isinstance(q, dict) else ""
        raw = q.get("options") if isinstance(q, dict) else None
        options = [_clean(o) for o in raw] if isinstance(raw, list) else []
        answer = q.get("answer") if isinstance(q, dict) else None
        if not question or len(options) < MIN_OPTIONS or not all(options):
            warn(f"{STEP}: quiz question #{i} has no text, too few options or an empty one; dropped")
            continue
        if len(set(options)) != len(options):
            warn(f"{STEP}: quiz question #{i} has two identical options; dropped")
            continue
        if isinstance(answer, bool) or not isinstance(answer, int) or not 0 <= answer < len(options):
            warn(f"{STEP}: quiz question #{i} has answer {answer!r} outside its options; dropped")
            continue
        kept.append({"question": question, "options": options, "answer": answer})
    return kept


def validate_lesson(reply, expected_day: int, expected_title: str, warn) -> dict:
    """Normalise a lesson reply. ArtifactError only when the lesson cannot be studied at all."""
    if not isinstance(reply, dict):
        raise ArtifactError("not an object")
    explanation = _clean(reply.get("explanation"))
    if not explanation:
        raise ArtifactError("no explanation")

    exercises = validate_exercise_list(reply.get("exercises"), warn)
    quiz = validate_quiz(reply.get("quiz"), warn)
    if not exercises and not quiz:
        raise ArtifactError("neither an exercise nor a quiz question survived validation")

    day = reply.get("day")
    if isinstance(day, bool) or not isinstance(day, int) or day != expected_day:
        warn(f"{STEP}: the reply says day {day!r}, expected {expected_day}; using {expected_day}")
    title = _clean(reply.get("title"))
    if not title:
        warn(f'{STEP}: no title in the reply; using the plan\'s "{expected_title}"')
        title = expected_title

    return {
        "day": expected_day,
        "title": title,
        "explanation": explanation,
        "key_points": _string_list(reply.get("key_points")),
        "exercises": exercises,
        "quiz": quiz,
    }


def generate_lesson(model, plan: dict, day: int, warn) -> dict:
    """One model call for day `day`, validated, with one retry on a shape problem."""
    title = plan["days"][day - 1].get("title", "")
    return call_validated(
        model, build_lesson_prompt(plan, day),
        lambda reply: validate_lesson(reply, day, title, warn),
        warn=warn, label=STEP)
```

Then in `demo/delivery/web/service.py`, change the import line

```python
from backends.model import LocalModelClient, call_model
```

to

```python
from backends.model import LocalModelClient
```

and add `generate_lesson` to the `core.lesson` import, so it reads:

```python
from core.lesson import generate_lesson
```

(the `build_lesson_prompt` import is no longer needed there), and replace the body of `build_lesson_job`:

```python
def build_lesson_job(cfg: dict, storage, day: int) -> Callable:
    """Return the work function for a 'lesson' job: one validated model call, saved as day_NN.json."""
    def work(report) -> dict:
        plan = usable_plan(storage)
        if plan is None:
            raise ValidationError("no plan")
        report(f"Generating lesson for day {day} with {cfg['model']}")
        lesson = generate_lesson(LocalModelClient(cfg), plan, day, report)
        storage.save_lesson(day, lesson)
        return lesson
    return work
```

In `demo/delivery/cli.py`, change

```python
from backends.model import LocalModelClient, call_model
from core.lesson import build_lesson_prompt
```

to

```python
from backends.model import LocalModelClient
from core.lesson import generate_lesson
```

and replace the generation branch inside `cmd_today` (currently lines 167-171):

```python
    else:
        print(f"Generating lesson for day {day} with {cfg['model']}...\n")
        lesson = generate_lesson(LocalModelClient(cfg), plan, day, lambda m: print(f"[warn] {m}"))
        storage.save_lesson(day, lesson)
```

- [ ] **Step 4: Fix the two API tests that patched the old call**

`demo/tests/test_web_api.py` patches `service.call_model`, which no longer exists. In that file, add `from conftest import FakeModel` to the imports, then change `test_post_lesson_generates_and_saves_it` to:

```python
def test_post_lesson_generates_and_saves_it(client):
    client.storage.save_plan(PLAN)
    model = FakeModel([LESSON])
    with patch.object(service, "LocalModelClient", lambda cfg: model):
        r = client.post("/api/lesson/1")
        assert r.status_code == 202
        wait_for(client.runner.get(r.json()["job_id"]), "done")
    assert "Today is DAY 1 of 2" in model.prompts[0]
    assert client.storage.load_lesson(1)["title"] == "T1"
```

`demo/tests/test_cli.py` needs three changes. First, its `LESSON` fixture is
`{"day": 1, "title": "Numeri", "explanation": "Testo", "key_points": [], "exercises": [], "quiz": []}` —
neither an exercise nor a quiz question, which is exactly the case `validate_lesson` refuses. Give it
one quiz question, so it is a lesson the app would agree to save:

```python
LESSON = {"day": 1, "title": "Numeri", "explanation": "Testo", "key_points": [],
          "exercises": [], "quiz": [{"question": "Q", "options": ["a", "b"], "answer": 1}]}
```

Then add `from conftest import FakeModel` to its imports and replace the two tests that patch
`cli.call_model`:

```python
def test_today_generates_saves_and_advances(storage, capsys):
    storage.save_plan(PLAN)
    model = FakeModel([LESSON])
    with patch.object(cli, "LocalModelClient", lambda cfg: model), \
         patch("builtins.input", return_value="y"):
        cli.cmd_today(CFG, storage)
    assert model.calls == 1
    assert "Today is DAY 1 of 2" in model.prompts[0]
    assert storage.load_lesson(1) == LESSON
    assert storage.load_plan()["current_day"] == 2
    assert "Tomorrow: Day 2 - Somme" in capsys.readouterr().out


def test_today_reuses_saved_lesson_without_model(storage, capsys):
    storage.save_plan(PLAN)
    storage.save_lesson(1, LESSON)
    model = FakeModel([])
    with patch.object(cli, "LocalModelClient", lambda cfg: model), \
         patch("builtins.input", return_value="n"):
        cli.cmd_today(CFG, storage)
    assert model.calls == 0
    assert "already generated" in capsys.readouterr().out
    assert storage.load_plan()["current_day"] == 1
```

`storage.load_lesson(1) == LESSON` still holds: `validate_lesson` returns exactly the six keys that
fixture has, with the same values. Leave every patch that concerns the *plan* pipeline alone, and
leave `tests/test_model_backend.py` alone — it tests `call_model` itself, which still exists.

- [ ] **Step 5: Run the tests to verify they pass**

Run: `.venv/Scripts/python.exe -m pytest demo/tests/test_lesson.py demo/tests/test_web_api.py demo/tests/test_cli.py -v`
Expected: PASS.

- [ ] **Step 6: Run the whole suite**

Run: `.venv/Scripts/python.exe -m pytest demo/tests -q`
Expected: 446 passed.

- [ ] **Step 7: Commit**

```bash
git add demo/core/lesson.py demo/delivery/cli.py demo/delivery/web/service.py demo/tests/
git commit -m "Validate the lesson, in both places that generate one"
```

---

## Task 4: Teach the prompts the vocabulary

**Files:**
- Modify: `demo/prompts/lesson.txt`, `demo/prompts/schedule_titles.txt`, `demo/prompts/repair_titles.txt`
- Test: `demo/tests/test_prompts.py`

**Interfaces:**
- Consumes: nothing.
- Produces: no Python surface. `test_every_prompt_formats_with_dummy_values` already parametrises over every file in `prompts/`, so a brace mistake fails the suite automatically.

- [ ] **Step 1: Write the failing test**

Append to `demo/tests/test_prompts.py`:

```python
def test_lesson_prompt_asks_for_latex_bold_and_code():
    rendered = load_prompt("lesson")
    assert "$$" in rendered
    assert "double asterisks" in rendered
    assert "backticks" in rendered


@pytest.mark.parametrize("name", ["schedule_titles", "repair_titles"])
def test_title_prompts_forbid_markup(name):
    """A day title reaches the terminal through demo.py status, where nothing renders."""
    assert "no LaTeX" in load_prompt(name)
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `.venv/Scripts/python.exe -m pytest demo/tests/test_prompts.py -k "latex or markup" -v`
Expected: FAIL on the assertions.

- [ ] **Step 3: Edit `demo/prompts/lesson.txt`**

Replace the first bullet of the "Write today's lesson. Rules:" block — the one beginning "The explanation must be complete and self-contained" — with these two bullets, keeping the other rules ("Give 3 exercises…", "Give a 4-question multiple-choice quiz…") exactly as they are:

```
- The explanation must be complete and self-contained, sized for about {explanation_minutes} minutes of reading, written for a {level} learner. Use concrete examples.
- Formatting. It applies to the explanation, the key points, every exercise and its solution, and every quiz question and option:
  - write every formula, symbol and variable in LaTeX between single dollar signs, like $\sqrt{{x^2 + y^2}}$ or $v = (3, 2)$, and between double dollar signs, like $$A\mathbf{{x}} = \mathbf{{b}}$$, for a formula that deserves a line of its own;
  - mark the three to six key terms of the day in bold, with double asterisks, at their first occurrence only and nowhere else;
  - write code, identifiers, file names and literal character sequences between backticks;
  - separate paragraphs with a blank line, and start each item of a list on its own line with "- " or "1. ";
  - do not use headings of any kind.
```

The doubled braces are mandatory: this file is a `str.format` template, and `{x^2 + y^2}` would be read as a placeholder.

- [ ] **Step 4: Edit the two title prompts**

In `demo/prompts/schedule_titles.txt`, replace the `- "title":` rule with:

```
- "title": specific and concrete, at most 80 characters, derived from the day's outcomes (e.g. "Gradient descent: the update rule step by step"). Never generic. Plain text only: no LaTeX, no dollar signs, no backticks, no asterisks — a title is also printed in a terminal, where nothing is rendered. If the subject needs a mathematical symbol, write it as a plain Unicode character, like ℝⁿ, √ or ≤.
```

In `demo/prompts/repair_titles.txt`, append this sentence to the paragraph that starts "Rewrite days {flagged_days}.":

```
Titles are plain text only: no LaTeX, no dollar signs, no backticks, no asterisks; write a mathematical symbol as a plain Unicode character, like ℝⁿ, √ or ≤.
```

- [ ] **Step 5: Run the tests to verify they pass**

Run: `.venv/Scripts/python.exe -m pytest demo/tests/test_prompts.py -v`
Expected: PASS, including `test_every_prompt_formats_with_dummy_values[lesson]`, which is what catches an undoubled brace in the LaTeX examples.

- [ ] **Step 6: Commit**

```bash
git add demo/prompts/ demo/tests/test_prompts.py
git commit -m "Ask for the markup deliberately, and keep it out of the titles"
```

---

## Task 5: Render the markup in the browser

**Files:**
- Modify: `FrontEnd/package.json` (via npm)
- Create: `FrontEnd/src/components/FormattedText.jsx`
- Modify: `FrontEnd/src/main.jsx`, `components/Explanation.jsx`, `components/Exercise.jsx`, `components/Quiz.jsx`, `pages/Lesson.jsx:172`, `pages/Today.jsx`, `pages/Plan.jsx`

**Interfaces:**
- Consumes: the `explanation`, `title`, `key_points`, `exercises` and `quiz` fields the API already returns.
- Produces: `<FormattedText inline?>{string}</FormattedText>` — the only component in the app that interprets markup. Task 10 uses it for the added exercises through `Exercise.jsx`, unchanged.

- [ ] **Step 1: Install the dependencies**

```bash
cd FrontEnd && npm install react-markdown@^9 remark-math@^6 rehype-katex@^7 katex@^0.16
```

- [ ] **Step 2: Write the component**

Create `FrontEnd/src/components/FormattedText.jsx`:

```jsx
import Markdown from 'react-markdown'
import remarkMath from 'remark-math'
import rehypeKatex from 'rehype-katex'

// The one place in the app that interprets the model's markup: LaTeX between dollars, **bold**,
// `code`, and lists. react-markdown does not render raw HTML unless rehype-raw is added — which is
// exactly why it is safe to point at a model's reply, so never add it. KaTeX draws a broken formula
// in red where it stands instead of throwing, so one malformed expression cannot take a page down.
const REMARK = [remarkMath]
const REHYPE = [[rehypeKatex, { throwOnError: false, errorColor: 'var(--bad)' }]]

// A stray "#" must not open a heading level in the document outline: the screen owns the headings.
const BLOCK = { h1: 'p', h2: 'p', h3: 'p', h4: 'p', h5: 'p', h6: 'p' }
// Inline use — a title, a quiz option, a key point — where a wrapping <p> would break the layout.
const INLINE = { ...BLOCK, p: ({ children }) => <>{children}</> }

export default function FormattedText({ children, inline = false }) {
  if (children === null || children === undefined || children === '') return null
  return (
    <Markdown remarkPlugins={REMARK} rehypePlugins={REHYPE} components={inline ? INLINE : BLOCK}>
      {String(children)}
    </Markdown>
  )
}
```

- [ ] **Step 3: Import the KaTeX stylesheet**

In `FrontEnd/src/main.jsx`, add this line immediately above `import './theme.css'`:

```jsx
import 'katex/dist/katex.min.css'
```

Order matters: `theme.css` comes last so the design pass in Task 12 can override KaTeX where it needs to. Vite bundles the stylesheet and copies the woff2 fonts into `dist/assets`; nothing is fetched from a CDN.

- [ ] **Step 4: Use it in Explanation**

Replace the whole of `FrontEnd/src/components/Explanation.jsx`:

```jsx
import FormattedText from './FormattedText.jsx'

export default function Explanation({ text, keyPoints }) {
  return (
    <div className="lesson-body">
      <article className="reading">
        <FormattedText>{text}</FormattedText>
      </article>
      {keyPoints?.length > 0 && (
        <aside className="keypoints">
          <h3>Punti chiave</h3>
          <ul>
            {keyPoints.map((k, i) => <li key={i}><FormattedText inline>{k}</FormattedText></li>)}
          </ul>
        </aside>
      )}
    </div>
  )
}
```

The splitter that used to live here is gone: a markdown renderer breaks paragraphs by definition, and unlike the splitter it renders a list as a list.

- [ ] **Step 5: Use it in Exercise**

Replace the whole of `FrontEnd/src/components/Exercise.jsx`:

```jsx
import { useState } from 'react'
import FormattedText from './FormattedText.jsx'

export default function Exercise({ index, exercise }) {
  const [shown, setShown] = useState(false)
  return (
    <div className="exercise">
      <h3>Esercizio {index + 1}</h3>
      <div className="reading"><FormattedText>{exercise.question}</FormattedText></div>
      {shown
        ? <div className="solution reading"><FormattedText>{exercise.solution}</FormattedText></div>
        : <button onClick={() => setShown(true)}>Mostra la soluzione</button>}
    </div>
  )
}
```

- [ ] **Step 6: Use it in Quiz**

In `FrontEnd/src/components/Quiz.jsx`, add `import FormattedText from './FormattedText.jsx'` and replace the `<legend>` and the option label's text:

```jsx
          <legend>{qi + 1}. <FormattedText inline>{q.question}</FormattedText></legend>
```

```jsx
              <FormattedText inline>{option}</FormattedText>
```

(the `<input type="radio" …>` above it is unchanged; only the bare `{option}` becomes the element above).

- [ ] **Step 7: Use it in the three pages**

`FrontEnd/src/pages/Lesson.jsx` — the title, and drop the retired prop:

```jsx
      <h1><FormattedText inline>{lesson.title}</FormattedText></h1>
```

```jsx
      {step === 0 && (
        <Explanation text={lesson.explanation} keyPoints={lesson.key_points} />
      )}
```

with `import FormattedText from '../components/FormattedText.jsx'` added to its imports.

`FrontEnd/src/pages/Today.jsx` — the day's title and goal:

```jsx
        <h1><FormattedText inline>{info.title}</FormattedText></h1>
        <p><FormattedText inline>{info.goal}</FormattedText></p>
```

`FrontEnd/src/pages/Plan.jsx` — the summary and each day title:

```jsx
      {plan.summary && <div className="reading"><FormattedText>{plan.summary}</FormattedText></div>}
```

```jsx
              <span className="daytitle"><FormattedText inline>{d.title}</FormattedText></span>
```

Both files need the `FormattedText` import.

- [ ] **Step 8: Verify the build and the screen**

```bash
cd FrontEnd && npm run build
cd ../demo && ../.venv/Scripts/python.exe demo.py web
```

Open day 1 of the Algebra Lineare plan on disk. Expected: `$\mathbb{R}^n$` renders as ℝⁿ in the title and in the body, `$\sqrt{x^2 + y^2}$` renders as a square root, and the day-2 lesson of any plan whose explanation contains a bullet list shows a real list rather than one run-on line.

- [ ] **Step 9: Commit**

```bash
git add FrontEnd/package.json FrontEnd/package-lock.json FrontEnd/src
git commit -m "Render the lesson's formulas, emphasis and code instead of printing them"
```

---

## Task 6: Retire the paragraph splitter

Now that nothing consumes `paragraphs`, delete it and the ~30 lines of hand-rolled splitting behind it.

**Files:**
- Modify: `demo/delivery/web/service.py:177-211` (the regexes and `explanation_paragraphs`), `:212-232` (`public_lesson`), and the `import re` at the top
- Test: `demo/tests/test_web_service.py:80-127`

**Interfaces:**
- Consumes: nothing.
- Produces: `GET /api/lesson/{day}` no longer carries `paragraphs`. `explanation` on disk and on the wire is untouched — the CLI reads it.

- [ ] **Step 1: Change the test first**

In `demo/tests/test_web_service.py`, delete the six tests from `test_public_lesson_adds_paragraphs_without_touching_explanation` through `test_explanation_paragraphs_never_throws_and_returns_empty_for_bad_input` (lines 80-127), together with the `@pytest.mark.parametrize` decorator that belongs to the last one. Replace them with:

```python
def test_public_lesson_does_not_add_a_paragraphs_field(storage):
    """The browser renders the markup itself now; the server hands over the text as written."""
    public = service.public_lesson(dict(LESSON))
    assert "paragraphs" not in public
    assert public["explanation"] == LESSON["explanation"]
```

- [ ] **Step 2: Run it to verify it fails**

Run: `.venv/Scripts/python.exe -m pytest demo/tests/test_web_service.py -k paragraphs -v`
Expected: FAIL — `public_lesson` still adds the field.

- [ ] **Step 3: Delete the implementation**

In `demo/delivery/web/service.py`: delete the four module constants `_BLANK_LINE`, `_ENUM_BREAK`, `_SENTENCE_BREAK`, `_SENTENCES_PER_CHUNK`, delete the whole `explanation_paragraphs` function, delete `import re` from the top of the file (nothing else in the module uses it — confirm with `grep -n "re\." demo/delivery/web/service.py`), and remove this line from the `shown_lesson` dict in `public_lesson`:

```python
        "paragraphs": explanation_paragraphs(lesson.get("explanation")),
```

- [ ] **Step 4: Run the tests to verify they pass**

Run: `.venv/Scripts/python.exe -m pytest demo/tests/test_web_service.py -v`
Expected: PASS.

- [ ] **Step 5: Run the whole suite**

Run: `.venv/Scripts/python.exe -m pytest demo/tests -q`
Expected: 444 passed (six tests removed, one added).

- [ ] **Step 6: Commit**

```bash
git add demo/delivery/web/service.py demo/tests/test_web_service.py
git commit -m "Delete the paragraph splitter the renderer made redundant"
```

---

## Task 7: Somewhere to put the extra exercises

**Files:**
- Modify: `demo/storage/json_store.py` (after `save_answers`, around line 143)
- Test: `demo/tests/test_storage.py`

**Interfaces:**
- Consumes: `JsonStorage.load_lesson`, `save_lesson`.
- Produces: `JsonStorage.append_exercises(day: int, items: list) -> dict | None` — the saved lesson, or `None` when there is no lesson file.

- [ ] **Step 1: Write the failing test**

Append to `demo/tests/test_storage.py`:

```python
def test_append_exercises_creates_the_key_then_adds_to_it(tmp_path):
    s = JsonStorage(tmp_path)
    s.save_lesson(1, {"day": 1, "exercises": [{"question": "q0", "solution": "s0"}]})
    s.append_exercises(1, [{"question": "q1", "solution": "s1"}])
    s.append_exercises(1, [{"question": "q2", "solution": "s2"}])
    lesson = s.load_lesson(1)
    assert [e["question"] for e in lesson["extra_exercises"]] == ["q1", "q2"]
    assert [e["question"] for e in lesson["exercises"]] == ["q0"]


def test_append_exercises_returns_none_when_there_is_no_lesson(tmp_path):
    assert JsonStorage(tmp_path).append_exercises(4, [{"question": "q", "solution": "s"}]) is None
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `.venv/Scripts/python.exe -m pytest demo/tests/test_storage.py -k append_exercises -v`
Expected: FAIL with `AttributeError: 'JsonStorage' object has no attribute 'append_exercises'`.

- [ ] **Step 3: Write the implementation**

In `demo/storage/json_store.py`, directly below `save_answers`:

```python
    def append_exercises(self, day: int, items: list) -> dict | None:
        """Add exercises to the lesson's extra_exercises, creating the key. None if it is not there.

        Additive, like record_progress: a lesson written before this field existed simply gains it,
        and the CLI, which never reads it, keeps working.
        """
        lesson = self.load_lesson(day)
        if lesson is None:
            return None
        lesson["extra_exercises"] = list(lesson.get("extra_exercises") or []) + list(items)
        self.save_lesson(day, lesson)
        return lesson
```

- [ ] **Step 4: Run the tests to verify they pass**

Run: `.venv/Scripts/python.exe -m pytest demo/tests/test_storage.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add demo/storage/json_store.py demo/tests/test_storage.py
git commit -m "Let a lesson carry exercises added after it was written"
```

---

## Task 8: The "more exercises" role

**Files:**
- Create: `demo/core/exercises.py`, `demo/prompts/more_exercises.txt`
- Test: `demo/tests/test_exercises.py`

**Interfaces:**
- Consumes: `call_validated`, `ArtifactError` (Task 2); `validate_exercise_list` (Task 3); `load_prompt`.
- Produces:
  - `MAX_EXERCISES_PER_DAY = 12`, `BATCH = 3`
  - `all_questions(lesson: dict) -> list[str]`
  - `remaining_slots(lesson: dict) -> int`
  - `build_more_exercises_prompt(plan: dict, day: int, lesson: dict) -> str`
  - `validate_exercises(reply, existing_questions: list, limit: int, warn) -> list[dict]`
  - `generate_more_exercises(model, plan: dict, day: int, lesson: dict, warn) -> list[dict]`

- [ ] **Step 1: Write the failing test**

Create `demo/tests/test_exercises.py`:

```python
"""Tests for core.exercises: the cap, the duplicate check, the prompt. No model, no network."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from conftest import FakeModel  # noqa: E402
from core.context import ArtifactError  # noqa: E402
from core.exercises import (  # noqa: E402
    BATCH, MAX_EXERCISES_PER_DAY, all_questions, build_more_exercises_prompt,
    generate_more_exercises, remaining_slots, validate_exercises,
)

PLAN = {
    "topic": "Algebra Lineare", "level": "beginner", "language": "Italian",
    "total_days": 2, "minutes_per_day": 60,
    "days": [{"day": 1, "title": "Vettori", "goal": "Capire i vettori", "prerequisites": "none"},
             {"day": 2, "title": "Matrici", "goal": "g"}],
}
LESSON = {
    "day": 1, "title": "Vettori", "explanation": "t",
    "exercises": [{"question": "Calcola la norma di $(3,4)$", "solution": "5"}],
    "extra_exercises": [{"question": "Somma $(1,1)$ e $(2,2)$", "solution": "$(3,3)$"}],
}


def warns():
    out = []
    return out, out.append


def test_all_questions_covers_originals_and_extras():
    assert all_questions(LESSON) == ["Calcola la norma di $(3,4)$", "Somma $(1,1)$ e $(2,2)$"]


def test_all_questions_survives_a_lesson_without_the_key():
    assert all_questions({"day": 1}) == []


def test_remaining_slots_counts_down_to_the_cap():
    assert remaining_slots(LESSON) == MAX_EXERCISES_PER_DAY - 2
    full = {"exercises": [{"question": f"q{i}", "solution": "s"} for i in range(MAX_EXERCISES_PER_DAY)]}
    assert remaining_slots(full) == 0


def test_prompt_carries_the_day_and_the_questions_to_avoid():
    p = build_more_exercises_prompt(PLAN, 1, LESSON)
    assert "Vettori" in p and "Capire i vettori" in p
    assert "Calcola la norma di $(3,4)$" in p and "Somma $(1,1)$ e $(2,2)$" in p
    assert str(BATCH) in p


def test_validate_exercises_drops_a_repeat_of_an_existing_question():
    seen, warn = warns()
    reply = {"exercises": [
        {"question": "calcola  la NORMA di $(3,4)$", "solution": "5"},
        {"question": "Nuovo esercizio", "solution": "sol"},
    ]}
    kept = validate_exercises(reply, all_questions(LESSON), 3, warn)
    assert kept == [{"question": "Nuovo esercizio", "solution": "sol"}]
    assert any("repeat" in w for w in seen)


def test_validate_exercises_drops_a_repeat_inside_the_same_reply():
    seen, warn = warns()
    reply = {"exercises": [{"question": "Nuovo", "solution": "a"}, {"question": "nuovo", "solution": "b"}]}
    assert validate_exercises(reply, [], 3, warn) == [{"question": "Nuovo", "solution": "a"}]


def test_validate_exercises_stops_at_the_limit():
    reply = {"exercises": [{"question": f"q{i}", "solution": "s"} for i in range(5)]}
    assert len(validate_exercises(reply, [], 2, warns()[1])) == 2


def test_validate_exercises_raises_when_nothing_is_new():
    reply = {"exercises": [{"question": "Calcola la norma di $(3,4)$", "solution": "5"}]}
    with pytest.raises(ArtifactError):
        validate_exercises(reply, all_questions(LESSON), 3, warns()[1])


def test_validate_exercises_raises_on_a_reply_that_is_not_an_object():
    with pytest.raises(ArtifactError):
        validate_exercises(["nope"], [], 3, warns()[1])


def test_generate_more_exercises_asks_for_what_fits_and_retries_once():
    lesson = {"exercises": [{"question": f"q{i}", "solution": "s"} for i in range(10)]}
    model = FakeModel([
        {"exercises": []},  # nothing usable -> one retry
        {"exercises": [{"question": "a", "solution": "sa"},
                       {"question": "b", "solution": "sb"},
                       {"question": "c", "solution": "sc"}]},
    ])
    kept = generate_more_exercises(model, PLAN, 1, lesson, lambda m: None)
    assert model.calls == 2
    assert [e["question"] for e in kept] == ["a", "b"]  # 12 - 10 slots left, not BATCH


def test_generate_more_exercises_refuses_a_full_day():
    full = {"exercises": [{"question": f"q{i}", "solution": "s"} for i in range(MAX_EXERCISES_PER_DAY)]}
    with pytest.raises(ArtifactError):
        generate_more_exercises(FakeModel([]), PLAN, 1, full, lambda m: None)
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `.venv/Scripts/python.exe -m pytest demo/tests/test_exercises.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'core.exercises'`.

- [ ] **Step 3: Write the prompt**

Create `demo/prompts/more_exercises.txt`. Note the doubled braces in the LaTeX example and in the JSON block:

```
You are an expert tutor writing extra practice for one day of a study plan the learner has already read and worked through.

Context:
- Topic of the whole plan: {topic}
- Learner's starting level: {level}
- Language of the exercises: {language}
- Day {day} of {total_days}: "{title}"
- Goal of the day: {goal}

Exercises the learner already has. Do NOT repeat any of them, and do not merely rephrase one:
{existing_questions}

Write {count} NEW exercises on this day's material, of increasing difficulty, each with a full worked solution. Stay strictly inside what this day teaches: never use material from a later day.

Formatting, in every question and every solution:
- write every formula, symbol and variable in LaTeX between single dollar signs, like $\sqrt{{x^2 + y^2}}$;
- write code, identifiers and literal character sequences between backticks;
- do not use headings.

Respond with ONLY a JSON object, no markdown fences, no comments, with this exact structure:
{{
  "exercises": [
    {{ "question": "string", "solution": "string" }}
  ]
}}
```

- [ ] **Step 4: Write the role**

Create `demo/core/exercises.py`:

```python
"""The 'more exercises' role: one model call that adds practice to a lesson already written.

Not part of the plan pipeline — it runs on demand, long after the plan was built — but it follows
the same shape: a pure prompt builder, a validator, and one retry.
"""

from core.context import ArtifactError, call_validated
from core.lesson import validate_exercise_list
from core.prompts import load_prompt

MAX_EXERCISES_PER_DAY = 12
BATCH = 3
STEP = "More exercises"


def all_questions(lesson: dict) -> list[str]:
    """Every question already in the day, originals and extras alike."""
    items = list(lesson.get("exercises") or []) + list(lesson.get("extra_exercises") or [])
    return [str(i.get("question", "")) for i in items if isinstance(i, dict)]


def remaining_slots(lesson: dict) -> int:
    """How many exercises this day can still take. Twelve is already more than an hour of work."""
    return max(0, MAX_EXERCISES_PER_DAY - len(all_questions(lesson)))


def _key(question) -> str:
    """A question compared for sameness: case and runs of whitespace do not count."""
    return " ".join(str(question).split()).casefold()


def build_more_exercises_prompt(plan: dict, day: int, lesson: dict) -> str:
    info = plan["days"][day - 1]
    existing = "\n".join(f"- {q}" for q in all_questions(lesson)) or "(none)"
    return load_prompt("more_exercises").format(
        topic=plan["topic"],
        level=plan["level"],
        language=plan.get("language", "English"),
        day=day,
        total_days=plan["total_days"],
        title=info["title"],
        goal=info.get("goal", ""),
        count=BATCH,
        existing_questions=existing,
    )


def validate_exercises(reply, existing_questions: list, limit: int, warn) -> list[dict]:
    """At most `limit` genuinely new exercises. ArtifactError when the reply adds nothing."""
    if not isinstance(reply, dict):
        raise ArtifactError("not an object")
    seen = {_key(q) for q in existing_questions}
    kept = []
    for item in validate_exercise_list(reply.get("exercises"), warn, label=STEP):
        key = _key(item["question"])
        if key in seen:
            warn(f"{STEP}: dropped a repeat of an exercise the day already has")
            continue
        seen.add(key)
        kept.append(item)
        if len(kept) >= limit:
            break
    if not kept:
        raise ArtifactError("no new exercise in the reply")
    return kept


def generate_more_exercises(model, plan: dict, day: int, lesson: dict, warn) -> list[dict]:
    """One validated model call. Asks for BATCH, keeps only what the cap leaves room for."""
    limit = min(BATCH, remaining_slots(lesson))
    if limit <= 0:
        raise ArtifactError(f"day {day} already has {MAX_EXERCISES_PER_DAY} exercises")
    existing = all_questions(lesson)
    return call_validated(
        model, build_more_exercises_prompt(plan, day, lesson),
        lambda reply: validate_exercises(reply, existing, limit, warn),
        warn=warn, label=STEP)
```

- [ ] **Step 5: Run the tests to verify they pass**

Run: `.venv/Scripts/python.exe -m pytest demo/tests/test_exercises.py -v`
Expected: PASS (11 tests).

- [ ] **Step 6: Run the whole suite**

Run: `.venv/Scripts/python.exe -m pytest demo/tests -q`
Expected: 458 passed — `test_every_prompt_formats_with_dummy_values` now covers `more_exercises` too.

- [ ] **Step 7: Commit**

```bash
git add demo/core/exercises.py demo/prompts/more_exercises.txt demo/tests/test_exercises.py
git commit -m "Add the role that writes more exercises for a day already studied"
```

---

## Task 9: The route behind the button

**Files:**
- Modify: `demo/delivery/web/service.py` (imports, a new job builder, `public_lesson`)
- Modify: `demo/delivery/web/app.py` (a new route after `post_lesson`, line 157)
- Test: `demo/tests/test_web_service.py`, `demo/tests/test_web_api.py`

**Interfaces:**
- Consumes: `core.exercises` (Task 8), `JsonStorage.append_exercises` (Task 7), `JobRunner._start` in `app.py`.
- Produces:
  - `service.MAX_EXERCISES_PER_DAY`, `service.remaining_slots(lesson)` — re-exported so `app.py` keeps talking only to `service`.
  - `service.build_exercises_job(cfg, storage, day) -> Callable`
  - `POST /api/lesson/{day}/exercises` → `202 {"job_id": …}` | 400 | 404 | 409
  - `public_lesson` gains `extra_exercises: list` and `exercises_full: bool`.

- [ ] **Step 1: Write the failing tests**

Append to `demo/tests/test_web_service.py`:

```python
def test_public_lesson_carries_the_extra_exercises_and_the_cap_flag():
    lesson = {**LESSON, "extra_exercises": [{"question": "q2", "solution": "s2"}]}
    public = service.public_lesson(lesson)
    assert public["extra_exercises"] == [{"question": "q2", "solution": "s2"}]
    assert public["exercises_full"] is False


def test_public_lesson_reports_a_full_day():
    full = {**LESSON, "exercises": [{"question": f"q{i}", "solution": "s"}
                                    for i in range(service.MAX_EXERCISES_PER_DAY)]}
    assert service.public_lesson(full)["exercises_full"] is True


def test_public_lesson_defaults_extra_exercises_for_an_older_lesson():
    assert service.public_lesson(dict(LESSON))["extra_exercises"] == []
```

Append to `demo/tests/test_web_api.py`:

```python
MORE = {"exercises": [{"question": "nuovo", "solution": "sol"}]}


def test_post_exercises_appends_to_the_lesson(client):
    client.storage.save_plan(PLAN)
    client.storage.save_lesson(1, dict(LESSON))
    model = FakeModel([MORE])
    with patch.object(service, "LocalModelClient", lambda cfg: model):
        r = client.post("/api/lesson/1/exercises")
        assert r.status_code == 202
        wait_for(client.runner.get(r.json()["job_id"]), "done")
    assert client.storage.load_lesson(1)["extra_exercises"] == MORE["exercises"]
    assert "nuovo" not in model.prompts[0]  # it was not in the day yet


def test_post_exercises_404s_without_a_lesson(client):
    client.storage.save_plan(PLAN)
    assert client.post("/api/lesson/1/exercises").status_code == 404


def test_post_exercises_400s_on_a_day_outside_the_plan(client):
    client.storage.save_plan(PLAN)
    assert client.post("/api/lesson/9/exercises").status_code == 400


def test_post_exercises_400s_when_the_day_is_full(client):
    client.storage.save_plan(PLAN)
    full = {**LESSON, "exercises": [{"question": f"q{i}", "solution": "s"}
                                    for i in range(service.MAX_EXERCISES_PER_DAY)]}
    client.storage.save_lesson(1, full)
    r = client.post("/api/lesson/1/exercises")
    assert r.status_code == 400 and "maximum" in r.json()["error"]


def test_post_exercises_409s_while_another_job_runs(client):
    client.storage.save_plan(PLAN)
    client.storage.save_lesson(1, dict(LESSON))
    release = threading.Event()
    client.runner.start("plan", lambda report: (release.wait(2), {})[-1])  # the file's own idiom
    try:
        assert client.post("/api/lesson/1/exercises").status_code == 409
    finally:
        release.set()
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `.venv/Scripts/python.exe -m pytest demo/tests/test_web_service.py demo/tests/test_web_api.py -k exercises -v`
Expected: FAIL — `AttributeError: module 'delivery.web.service' has no attribute 'MAX_EXERCISES_PER_DAY'`, and 404s from the missing route.

- [ ] **Step 3: Wire the service**

In `demo/delivery/web/service.py`, add to the imports:

```python
from core.exercises import MAX_EXERCISES_PER_DAY, generate_more_exercises, remaining_slots
```

`MAX_EXERCISES_PER_DAY` and `remaining_slots` are imported rather than reached for through `core` by `app.py`: the routes translate HTTP to `service` and nothing else.

Add, directly below `build_lesson_job`:

```python
def build_exercises_job(cfg: dict, storage, day: int) -> Callable:
    """Return the work function for an 'exercises' job: one model call appended to the lesson."""
    def work(report) -> dict:
        plan = usable_plan(storage)
        lesson = storage.load_lesson(day)
        if plan is None or lesson is None:
            raise ValidationError(f"day {day} has no lesson yet")
        report(f"Writing more exercises for day {day} with {cfg['model']}")
        items = generate_more_exercises(LocalModelClient(cfg), plan, day, lesson, report)
        storage.append_exercises(day, items)
        report(f"Added {len(items)} exercise(s) to day {day}")
        return {"added": len(items)}
    return work
```

In `public_lesson`, add the two fields to `shown_lesson`:

```python
    shown_lesson = {
        **lesson,
        "quiz": quiz,
        "answered": answered,
        "extra_exercises": list(lesson.get("extra_exercises") or []),
        "exercises_full": remaining_slots(lesson) <= 0,
    }
```

- [ ] **Step 4: Add the route**

In `demo/delivery/web/app.py`, directly after `post_lesson` and before `post_quiz`:

```python
    @app.post("/api/lesson/{day}/exercises", status_code=202)
    def post_exercises(day: int):
        plan, missing = plan_or_error()
        if missing:
            return missing
        if not 1 <= day <= plan["total_days"]:
            return _error(400, f"day must be between 1 and {plan['total_days']}")
        lesson = storage.load_lesson(day)
        if lesson is None:
            return _error(404, f"day {day} has no lesson yet")
        if service.remaining_slots(lesson) <= 0:
            return _error(400, f"day {day} already has the maximum of "
                               f"{service.MAX_EXERCISES_PER_DAY} exercises")
        return _start("exercises", service.build_exercises_job(cfg, storage, day))
```

- [ ] **Step 5: Run the tests to verify they pass**

Run: `.venv/Scripts/python.exe -m pytest demo/tests/test_web_service.py demo/tests/test_web_api.py -v`
Expected: PASS.

- [ ] **Step 6: Run the whole suite**

Run: `.venv/Scripts/python.exe -m pytest demo/tests -q`
Expected: 466 passed.

- [ ] **Step 7: Commit**

```bash
git add demo/delivery/web/ demo/tests/
git commit -m "Serve more exercises on request, through the same one-job runner"
```

---

## Task 10: The button

**Files:**
- Modify: `FrontEnd/src/api.js`, `FrontEnd/src/pages/Lesson.jsx`

**Interfaces:**
- Consumes: `POST /api/lesson/{day}/exercises` and the `extra_exercises` / `exercises_full` fields (Task 9); `FormattedText` via `Exercise.jsx` (Task 5); the existing `JobProgress`.
- Produces: no new module surface.

- [ ] **Step 1: Add the API call**

In `FrontEnd/src/api.js`, below `generateLesson`:

```js
export const generateExercises = (day) => post(`/lesson/${day}/exercises`)
```

- [ ] **Step 2: Carry the new fields through normalizeLesson**

In `FrontEnd/src/pages/Lesson.jsx`, add the field to `normalizeLesson` so a lesson written before this feature degrades instead of crashing:

```js
    extra_exercises: l.extra_exercises || [],
```

and add `generateExercises` to the import from `../api.js`.

- [ ] **Step 3: Add the job state**

Inside the `Lesson` component, beside the existing `useState` declarations:

```jsx
  // A second, smaller job than the lesson's own: it must not replace the whole page with a
  // progress view, only the area under the exercises.
  const [exerciseJob, setExerciseJob] = useState(null)
  const [exerciseError, setExerciseError] = useState(null)
```

Add both to the reset list in the `useEffect` keyed on `[day]`, which already reads
`setLesson(null); setStep(0); setError(null); setJob(null); setPlan(null); setQuizAttempt(null)`:

```jsx
    setExerciseJob(null); setExerciseError(null)
```

- [ ] **Step 4: Add the handler**

Beside `markComplete` and `handleQuizSubmit`:

```jsx
  async function moreExercises() {
    setExerciseError(null)
    try {
      const started = await generateExercises(day)
      if (started?.job_id) setExerciseJob(started.job_id)
    } catch (e) {
      setExerciseError(friendlyError(e))
    }
  }
```

- [ ] **Step 5: Render the step**

Above the `return`, beside `const answered = …`:

```jsx
  const allExercises = [...lesson.exercises, ...lesson.extra_exercises]
```

Replace the exercises step:

```jsx
      {step === 1 && (
        <>
          {allExercises.map((ex, i) => <Exercise key={i} index={i} exercise={ex} />)}
          {exerciseJob ? (
            <JobProgress
              key={exerciseJob}
              jobId={exerciseJob}
              kind="exercises"
              onDone={() => {
                setExerciseJob(null)
                // Re-read from the server rather than splicing the reply into state: what is on
                // screen then is what is on disk. Same day guard as the lesson's own job.
                load(() => dayRef.current === day)
              }}
              onError={(message) => { setExerciseJob(null); setExerciseError(message) }}
            />
          ) : !lesson.exercises_full && (
            <button className="primary" onClick={moreExercises}>Genera altri esercizi</button>
          )}
          {exerciseError && <p className="error">{exerciseError}</p>}
        </>
      )}
```

- [ ] **Step 6: Verify by hand**

```bash
cd FrontEnd && npm run build
cd ../demo && ../.venv/Scripts/python.exe demo.py web
```

On day 1 of the plan on disk, open Esercizi and press the button. Expected: the log appears, three new exercises are appended below the first three with continuous numbering, their formulas render, and they are still there after a reload. Press it until the day holds twelve; the button then disappears. Check `demo/data/lessons/day_01.json` holds them under `extra_exercises`.

- [ ] **Step 7: Commit**

```bash
git add FrontEnd/src
git commit -m "Ask for more exercises without leaving the day"
```

---

## Task 11: End-to-end check and documentation

**Files:**
- Modify: `CLAUDE.md`

- [ ] **Step 1: Run the whole suite**

Run: `.venv/Scripts/python.exe -m pytest demo/tests -q`
Expected: 466 passed.

- [ ] **Step 2: Run the end-to-end check from CLAUDE.md**

```bash
cd demo && ../.venv/Scripts/python.exe demo.py reset      # answer y
cd ../FrontEnd && npm run build
cd ../demo && ../.venv/Scripts/python.exe demo.py web
```

In the browser: create a 3-day, 60-minute, beginner plan on a subject with formulas in it (Algebra Lineare, Probabilità, Trigonometria). Then, for each of the three days: read the explanation, press "Genera altri esercizi" at least once, take the quiz, mark the day complete. Expected: formulas render everywhere including the day titles, the key terms are in bold, no `$`, `**` or backtick survives on screen, `plan.json → days` has exactly 3 entries, and every file under `data/` is well-formed JSON.

Then check the CLI still reads the same data: `../.venv/Scripts/python.exe demo.py status`.

- [ ] **Step 3: Update CLAUDE.md**

In the "In scope" section, extend the browser-interface bullet:

```markdown
- Browser interface: a React + Vite SPA in `FrontEnd/` over a FastAPI adapter in `demo/delivery/web/`
  (`python demo.py web`). It drives the same four inputs, shows build progress over SSE, delivers the
  daily lesson, grades the quiz, and can add up to 12 exercises to a day on request. Lesson text is
  markup — LaTeX between `$`, `**bold**`, `` `code` `` — rendered by `FormattedText.jsx`
  (react-markdown + KaTeX, raw HTML off, fonts bundled: no CDN). Design:
  `docs/superpowers/specs/2026-09-04-web-frontend-design.md` and
  `docs/superpowers/specs/2026-09-07-lesson-rendering-and-exercises-design.md`.
  The CLI keeps working unchanged and prints the markup as written.
```

In the same section, extend the daily-lesson bullet:

```markdown
- Daily lesson: one model call (`prompts/lesson.txt`), validated by `core.lesson.validate_lesson`.
  Extra exercises on demand: `prompts/more_exercises.txt`, `core/exercises.py`, 3 at a time, at most
  12 per day. All prompts return JSON only.
```

In "Conventions", after the validator bullet, add:

```markdown
- Retries live in one place: `core.context.call_validated` (model call, validate, one retry on
  `ArtifactError`). `call_role` is its wrapper for pipeline roles, which also pass the `BuildContext`.
- JSON is written through a temporary file and `os.replace`, never straight into the target.
```

And in the dependencies bullet, note that `FrontEnd/` now carries react-markdown, remark-math,
rehype-katex and katex.

- [ ] **Step 4: Commit**

```bash
git add CLAUDE.md
git commit -m "Document the rendered lesson and the exercises on demand"
```

---

## Task 12: The design pass

Last, so the designer works on finished markup rather than on markup about to change.

**Files:**
- Modify: `FrontEnd/src/theme.css` (and only `theme.css`)

- [ ] **Step 1: Dispatch the ui-designer agent**

Use the `ui-designer` agent with this brief:

> Restyle StudyPlanAI's four screens by editing `FrontEnd/src/theme.css` only. Do not touch any
> `.jsx` file: navigation, routes and component structure are fixed. Read `theme.css`, `App.jsx` and
> the four pages first to see the class names you have to work with.
>
> What it is: a personal tool the author uses for one to two hours of study a day, in Italian, on a
> desktop browser. Calm and readable, not a product page — the stylesheet's own opening comment
> already says so and still holds. Light and dark, both driven by `prefers-color-scheme`, as now.
>
> What is new since it was last styled, and what most needs your attention:
> - Lesson text is now rendered markup. `.reading` can contain `<strong>`, `<code>`, `<ul>`, `<ol>`
>   and KaTeX output (`.katex`, and `.katex-display` for a formula on its own line). None of those
>   have any rules yet. Inline maths must sit on the text baseline without disturbing the line
>   height of a paragraph; a display formula needs room around it; `<code>` needs to read as code
>   without shouting.
> - The Esercizi step now ends with a "Genera altri esercizi" button and, while it runs, a
>   `.progressview` log. Give that block a resting place instead of letting it hang under the list.
> - Screens: Oggi (`.card`, `.btn`, `ProgressBar`), Piano (`.daylist`, `.mark`, `.daynum`,
>   `.daytitle`, `.tag`, `.score`), Nuovo piano (`.stack` form, `.progressview`, `.log`,
>   `StageList`), Lezione (`.stepper`, `.lesson-body`, `.reading`, `.keypoints`, `.exercise`,
>   `.solution`, `.quiz`, `.option` with its `chosen`/`correct`/`wrong` states, `.score-line`).
>
> Keep the existing custom-property names in `:root` so nothing outside the stylesheet breaks; you
> may change their values and add new ones. Verify with `cd FrontEnd && npm run build`.

- [ ] **Step 2: Review the result**

```bash
cd FrontEnd && npm run build
cd ../demo && ../.venv/Scripts/python.exe demo.py web
```

Walk all four screens in light and dark. Expected: no `.jsx` file changed (`git status` shows only
`theme.css`), formulas sit on the baseline, a display formula has room, the exercises button reads
as an action and not as the primary action of the page, and nothing regressed on the quiz's
correct/wrong states.

- [ ] **Step 3: Commit**

```bash
git add FrontEnd/src/theme.css
git commit -m "Design pass over the four screens, now that the lesson has real markup"
```

---

## Self-Review

**Spec coverage**

| Spec section | Task |
|---|---|
| 3.1 vocabulary | 4 (prompt), 5 (renderer) |
| 3.2 the component | 5 |
| 3.3 where it is used | 5 |
| 3.4 what it replaces | 6 |
| 3.5 dependencies | 5 |
| 4.1 lesson prompt | 4 |
| 4.2 title prompts | 4 |
| 5.1 storage and cap | 7, 8 |
| 5.2 the prompt | 8 |
| 5.3 the role | 8 |
| 5.4 the route | 9 |
| 5.5 the screen | 10 |
| 6.1 validate_lesson | 2, 3 |
| 6.2 atomic writes | 1 |
| 7 design pass | 12 |
| 8 testing | in every task; end-to-end in 11 |

**Type consistency:** `validate_exercise_list(value, warn, label)` is defined in Task 3 and called
with `label=STEP` in Task 8. `remaining_slots` and `MAX_EXERCISES_PER_DAY` are defined in Task 8,
re-exported by `service` in Task 9, and read by `app.py` as `service.remaining_slots` /
`service.MAX_EXERCISES_PER_DAY`. `generate_lesson(model, plan, day, warn)` is defined in Task 3 and
called with a `LocalModelClient` by both deliveries. `extra_exercises` and `exercises_full` are named
identically in storage (7), service (9), and the frontend (10).

**Test counts:** 432 baseline → 434 (T1, +2) → 437 (T2, +3) → 446 (T3, +9) → 449 (T4, +3: one plus a
two-way parametrize) → 449 (T5, frontend only) → 444 (T6, −6 +1) → 446 (T7, +2) → 458 (T8, +11 plus
one from the prompt parametrize picking up `more_exercises.txt`) → 466 (T9, +3 +5). Treat these as a
guide, not a gate: if a number is off by one or two, check that no test was lost, then carry on.
