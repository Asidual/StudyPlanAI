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
