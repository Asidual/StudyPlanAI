"""What the HTTP routes actually do. No HTTP types here: the same calls the CLI makes, plus
grading and progress. Everything that touches disk goes through JsonStorage.
"""

import re
from datetime import date, datetime, timedelta
from typing import Callable

from backends.model import LocalModelClient
from backends.search import ENV_KEY, make_search_client
from core.context import BuildContext, PlanInputs
from core.lesson import generate_lesson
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
    level = level.strip().lower() if isinstance(level, str) else level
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

def usable_plan(storage) -> dict | None:
    """The saved plan, or None if there is none, or the file is not shaped like one.

    `JsonStorage.load_plan()` only guarantees a dict came back, not that it has the fields a
    plan is expected to have: a truncated or hand-edited `plan.json` (`{}` is the simplest case)
    reads as a dict. Every caller that reaches into a plan's fields must go through this, so a
    file that is not a usable plan means "no plan yet" everywhere, not 200 in one route,
    `has_plan: true` in another, and a 500 in a third.
    """
    plan = storage.load_plan()
    if plan is None or not isinstance(plan.get("total_days"), int) or not isinstance(plan.get("days"), list):
        return None
    if len(plan["days"]) < plan["total_days"]:
        return None
    return plan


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
    plan = usable_plan(storage)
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


# --- lessons and quiz -------------------------------------------------------

_BLANK_LINE = re.compile(r"\n\s*\n")
_ENUM_BREAK = re.compile(r"(?<=[.!?])\s+(?=\d+\.\s|[-*•]\s)")
_SENTENCE_BREAK = re.compile(r"(?<=[.!?])\s+")
_SENTENCES_PER_CHUNK = 3


def explanation_paragraphs(text) -> list:
    """Break a lesson explanation into paragraphs for the reading column.

    Text that already has blank-line breaks is split on those and left otherwise untouched: that
    is the well-formed case. Text with single newlines but no blank line splits on those. Text
    with no newlines at all is split right before an inline enumerator ("1. ", "- ", "* ", "• ")
    that follows the end of a sentence, since a local model sometimes runs a numbered list into
    the prose instead of breaking it out; if there is no such enumerator, whole sentences are
    grouped into chunks of about three so the reader still gets some breathing room. Anything
    that is not a non-empty string yields no paragraphs, never an error.
    """
    if not isinstance(text, str) or not text.strip():
        return []
    if _BLANK_LINE.search(text):
        return [p for p in _BLANK_LINE.split(text) if p.strip()]
    if "\n" in text:
        return [p.strip() for p in text.split("\n") if p.strip()]
    parts = [p.strip() for p in _ENUM_BREAK.split(text) if p.strip()]
    if len(parts) > 1:
        return parts
    sentences = [s.strip() for s in _SENTENCE_BREAK.split(text) if s.strip()]
    if len(sentences) <= 1:
        return [text.strip()]
    return [
        " ".join(sentences[i:i + _SENTENCES_PER_CHUNK])
        for i in range(0, len(sentences), _SENTENCES_PER_CHUNK)
    ]


def public_lesson(lesson: dict) -> dict:
    """The lesson as the browser may see it: correct options removed until the quiz is submitted."""
    answered = isinstance(lesson.get("answers"), list)
    quiz = []
    for question in lesson.get("quiz", []):
        shown = {"question": question.get("question", ""), "options": question.get("options", [])}
        if answered:
            shown["answer"] = question.get("answer")
        quiz.append(shown)
    shown_lesson = {
        **lesson,
        "quiz": quiz,
        "answered": answered,
        "paragraphs": explanation_paragraphs(lesson.get("explanation")),
    }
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
    expected = len(lesson.get("quiz", []))
    if len(answers) != expected:
        # Stripping the correct options out of GET /api/lesson is what makes the quiz a quiz: a
        # short or padded answers list must not be accepted as a real attempt, or one curl call
        # (an empty body defaults to `answers: []`) grades every question wrong, marks the day
        # answered, and the next GET hands back every correct index for free.
        raise ValidationError(f"answers must have exactly {expected} entries, got {len(answers)}")
    result = grade_quiz(lesson, answers)
    storage.save_answers(day, list(answers))
    storage.record_progress(day, {"score": result["score"], "total": result["total"]})
    return result


def complete_day(storage, day: int, today: date | None = None) -> dict:
    """Record the completion date and, if this is the current day, move to the next one.

    Recording is unconditional: any day in range gets a completed_on stamp, even one ahead of
    current_day. Only current_day itself advances, since only that call can be a real "I finished
    today's lesson" signal; the browser never has a way to trigger the day-ahead case.
    """
    today = today or date.today()
    plan = usable_plan(storage)
    if plan is None:
        raise ValidationError("no plan")
    if not 1 <= day <= plan["total_days"]:
        raise ValidationError(f"day must be between 1 and {plan['total_days']}")
    already = (plan.get("progress") or {}).get(str(day), {}).get("completed_on")
    plan = storage.record_progress(day, {"completed_on": already or today.isoformat()})
    if plan is None:
        # The plan file vanished between the usable_plan() read above and record_progress()'s
        # own read (e.g. deleted from another tab mid-call). Same "no plan" outcome as if it had
        # never loaded in the first place, not a crash.
        raise ValidationError("no plan")
    if plan.get("current_day", 1) == day:
        plan["current_day"] = day + 1
        storage.save_plan(plan)
    return plan
