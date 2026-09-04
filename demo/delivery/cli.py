"""StudyPlanAI demo - command-line delivery.

Commands:
  create   Ask the 4 setup questions and generate the study plan.
  today    Generate (or show) today's lesson; optionally mark it as done.
  status   Show plan progress.
  reset    Delete the current plan and lessons.
  web      Serve the browser interface on http://127.0.0.1:8000.
"""

import argparse
import os
import sys
import textwrap

from backends.model import LocalModelClient, call_model
from backends.search import ENV_KEY, make_search_client
from core.context import BuildContext, PlanInputs
from core.lesson import build_lesson_prompt
from core.pipeline import build_plan
from storage.config import load_config
from storage.json_store import JsonStorage

LEVELS = ("beginner", "intermediate", "advanced")
BACKENDS = ("ollama", "lmstudio")
EXPECTED_MINUTES = 10


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def ask(prompt: str, default=None, cast=str, validator=None):
    """Prompt the user until a valid value is given."""
    while True:
        suffix = f" [{default}]" if default is not None else ""
        raw = input(f"{prompt}{suffix}: ").strip()
        if not raw and default is not None:
            raw = str(default)
        try:
            value = cast(raw)
        except ValueError:
            print("  Invalid value, try again.")
            continue
        if validator and not validator(value):
            print("  Invalid value, try again.")
            continue
        return value


def wrap(text: str, indent: str = "  ") -> str:
    return "\n".join(
        textwrap.fill(line, width=90, initial_indent=indent, subsequent_indent=indent)
        if line.strip() else ""
        for line in text.splitlines()
    )


def require_plan(storage: JsonStorage) -> dict:
    plan = storage.load_plan()
    if plan is None:
        sys.exit("No plan found. Run:  python demo.py create")
    return plan


# ---------------------------------------------------------------------------
# Commands
# ---------------------------------------------------------------------------

def ask_inputs(cfg: dict) -> PlanInputs:
    """The four setup questions. They are the only user inputs; the whole pipeline runs behind them."""
    print("\n=== StudyPlanAI - new study plan ===\n")
    topic = ask("1) Topic to study (e.g. Machine Learning algorithms)", validator=lambda s: len(s) > 2)
    total_days = ask("2) Total days", default=10, cast=int, validator=lambda n: 1 <= n <= 60)
    minutes = ask("3) Minutes per day", default=60, cast=int, validator=lambda n: 10 <= n <= 480)
    level = ask("4) Starting level (beginner / intermediate / advanced)", default="beginner",
                cast=str.lower, validator=lambda s: s in LEVELS)
    return PlanInputs(topic=topic, total_days=total_days, minutes_per_day=minutes, level=level,
                      language=cfg.get("language", "English"))


def cmd_create(cfg: dict, storage: JsonStorage, environ=None) -> None:
    environ = os.environ if environ is None else environ
    if storage.plan_exists():
        answer = ask("A plan already exists. Overwrite it? (y/N)", default="n").lower()
        if answer != "y":
            return

    store = storage.build_store()
    inputs = None
    if store.status() == "in_progress":
        saved = store.load("00_inputs")
        print(f'\nAn interrupted plan build was found: "{saved["topic"]}" - {saved["total_days"]} days x '
              f'{saved["minutes_per_day"]} min, level {saved["level"]}.')
        if ask("Resume it? (Y/n)", default="y").lower() == "y":
            inputs = PlanInputs(topic=saved["topic"], total_days=saved["total_days"],
                                minutes_per_day=saved["minutes_per_day"], level=saved["level"],
                                language=saved.get("language", cfg.get("language", "English")))
    if inputs is None:
        store.wipe()
        inputs = ask_inputs(cfg)

    search = make_search_client(cfg, environ)
    search_cfg = cfg.get("search") or {}
    ctx = BuildContext(
        inputs=inputs,
        model=LocalModelClient(cfg),
        search=search,
        store=store,
        report=print,
        model_name=cfg["model"],
        search_provider=search.name if search is not None else "none",
        num_ctx_curriculum=cfg.get("num_ctx_curriculum", 16384),
        max_results_per_query=search_cfg.get("max_results_per_query", 5),
    )
    web = "on" if search is not None else f"off (set {ENV_KEY} to enable)"
    print(f"\nBuilding the plan with {cfg['model']} ({cfg['backend']}), web research {web}.")
    print(f"This runs 5 to 7 model calls and takes about {EXPECTED_MINUTES} minutes. "
          "If interrupted, run create again to resume.\n")

    plan = build_plan(ctx)

    storage.save_plan(plan)
    storage.clear_lessons()
    print(f"\nPlan saved to {storage.plan_file}\n")
    print_plan(plan)
    build = plan.get("build", {})
    if build.get("warnings"):
        print("\nWarnings:")
        for w in build["warnings"]:
            print(f"  - {w}")
    if build.get("remaining_issues"):
        print("\nUnresolved review issues:")
        for issue in build["remaining_issues"]:
            where = f"day {issue['day']}" if issue.get("day") is not None else "plan-wide"
            print(wrap(f"- {where} ({issue['type']}): {issue['description']}"))
    print("\nRun  python demo.py today  to get the first lesson.")


def print_plan(plan: dict) -> None:
    print(f"Topic: {plan['topic']}  |  {plan['total_days']} days x {plan['minutes_per_day']} min  |  level: {plan['level']}")
    if plan.get("summary"):
        print(wrap(plan["summary"]))
    print()
    for d in plan["days"]:
        mark = "x" if d["day"] < plan["current_day"] else (">" if d["day"] == plan["current_day"] else " ")
        print(f" [{mark}] Day {d['day']:>2}: {d['title']}")


def cmd_status(cfg: dict, storage: JsonStorage) -> None:
    plan = require_plan(storage)
    done = plan["current_day"] - 1
    print(f"\nProgress: {done}/{plan['total_days']} days completed\n")
    print_plan(plan)


def cmd_today(cfg: dict, storage: JsonStorage) -> None:
    plan = require_plan(storage)
    day = plan["current_day"]
    if day > plan["total_days"]:
        print("Plan completed. Congratulations! Run  python demo.py create  to start a new topic.")
        return

    lesson = storage.load_lesson(day)
    if lesson is not None:
        print(f"[info] Lesson for day {day} already generated, showing the saved one.\n")
    else:
        prompt = build_lesson_prompt(plan, day)
        print(f"Generating lesson for day {day} with {cfg['model']}...\n")
        lesson = call_model(cfg, prompt)
        storage.save_lesson(day, lesson)

    print_lesson(lesson, day, plan["total_days"])

    answer = ask("\nDid you complete this lesson? (y/N)", default="n").lower()
    if answer == "y":
        plan["current_day"] = day + 1
        storage.save_plan(plan)
        if plan["current_day"] > plan["total_days"]:
            print("That was the last day. Plan completed!")
        else:
            print(f"Great. Tomorrow: Day {plan['current_day']} - {plan['days'][day]['title']}")


def print_lesson(lesson: dict, day: int, total: int) -> None:
    line = "=" * 90
    print(line)
    print(f"DAY {day}/{total} - {lesson.get('title', '')}")
    print(line)
    print("\nEXPLANATION\n")
    print(wrap(lesson.get("explanation", "")))

    if lesson.get("key_points"):
        print("\nKEY POINTS")
        for p in lesson["key_points"]:
            print(wrap(f"- {p}"))

    print("\nEXERCISES")
    for i, ex in enumerate(lesson.get("exercises", []), start=1):
        print(f"\n  {i}. {ex.get('question', '')}")
        print(wrap(f"Solution: {ex.get('solution', '')}", indent="     "))

    print("\nQUIZ")
    for i, q in enumerate(lesson.get("quiz", []), start=1):
        print(f"\n  Q{i}. {q.get('question', '')}")
        for j, opt in enumerate(q.get("options", [])):
            print(f"     {chr(65 + j)}) {opt}")
        ans = q.get("answer")
        if isinstance(ans, int) and 0 <= ans < len(q.get("options", [])):
            print(f"     -> correct: {chr(65 + ans)}")
    print()


def cmd_reset(cfg: dict, storage: JsonStorage) -> None:
    answer = ask("Delete the current plan and all lessons? (y/N)", default="n").lower()
    if answer != "y":
        return
    storage.delete_plan()
    storage.clear_lessons()
    storage.build_store().wipe()
    print("Done.")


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


# ---------------------------------------------------------------------------

COMMANDS = {
    "create": cmd_create,
    "today": cmd_today,
    "status": cmd_status,
    "reset": cmd_reset,
    "web": cmd_web,
}


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="StudyPlanAI demo")
    parser.add_argument("command", choices=sorted(COMMANDS))
    args = parser.parse_args(argv)

    cfg = load_config()
    if cfg.get("backend", "ollama").lower() not in BACKENDS:
        sys.exit(f"Unknown backend '{cfg.get('backend')}'. Use 'ollama' or 'lmstudio'.")
    COMMANDS[args.command](cfg, JsonStorage())
