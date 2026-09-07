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
        title=info.get("title", ""),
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
