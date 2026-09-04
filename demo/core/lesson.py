"""Daily lesson prompt (pure: plan dict + day number -> prompt text). Behaviour identical to the
inline code that used to live in cmd_today."""

from core.prompts import load_prompt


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
