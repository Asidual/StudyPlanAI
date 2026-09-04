#!/usr/bin/env python3
"""
StudyPlanAI - demo CLI.

Commands:
  create   Ask the 4 setup questions and generate the study plan.
  today    Generate (or show) today's lesson; optionally mark it as done.
  status   Show plan progress.
  reset    Delete the current plan and lessons.

Backends: Ollama (default) or LM Studio, both local. See config.json.
"""

import argparse
import json
import re
import shutil
import sys
import textwrap
from datetime import date
from pathlib import Path

import requests

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
LESSONS_DIR = DATA_DIR / "lessons"
PLAN_FILE = DATA_DIR / "plan.json"
CONFIG_FILE = BASE_DIR / "config.json"
CONFIG_EXAMPLE = BASE_DIR / "config.example.json"
PROMPTS_DIR = BASE_DIR / "prompts"

LEVELS = ("beginner", "intermediate", "advanced")


# ---------------------------------------------------------------------------
# Config & helpers
# ---------------------------------------------------------------------------

def load_config() -> dict:
    if not CONFIG_FILE.exists():
        shutil.copy(CONFIG_EXAMPLE, CONFIG_FILE)
        print(f"[info] Created {CONFIG_FILE.name} from example. Edit it if needed.")
    with CONFIG_FILE.open(encoding="utf-8") as f:
        return json.load(f)


def load_prompt(name: str) -> str:
    return (PROMPTS_DIR / f"{name}.txt").read_text(encoding="utf-8")


def load_plan() -> dict:
    if not PLAN_FILE.exists():
        sys.exit("No plan found. Run:  python demo.py create")
    with PLAN_FILE.open(encoding="utf-8") as f:
        return json.load(f)


def save_plan(plan: dict) -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    with PLAN_FILE.open("w", encoding="utf-8") as f:
        json.dump(plan, f, indent=2, ensure_ascii=False)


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


# ---------------------------------------------------------------------------
# Model call (Ollama / LM Studio)
# ---------------------------------------------------------------------------

class ModelOutputError(ValueError):
    """The model reply could not be parsed as JSON (missing, malformed or truncated)."""


TRUNCATED_HINT = (
    "Model output looks truncated: the JSON object was never closed. "
    "Raise num_ctx in config.json or use fewer minutes per day."
)


def extract_json(text: str) -> dict:
    """Parse JSON from the model output, tolerating markdown fences or prose around it."""
    text = text.strip()
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text, flags=re.IGNORECASE)
    start = text.find("{")
    if start == -1:
        raise ModelOutputError(f"No JSON object found in model output:\n{text[:500]}")
    try:
        obj, _ = json.JSONDecoder().raw_decode(text, start)
    except json.JSONDecodeError as e:
        if text.count("{") > text.count("}"):
            raise ModelOutputError(f"{TRUNCATED_HINT}\nOutput ends with: ...{text[-200:]}") from e
        raise ModelOutputError(f"Model output is not valid JSON ({e}):\n{text[:500]}") from e
    return obj


def call_model(cfg: dict, prompt: str) -> dict:
    """Send a prompt to the configured backend and return the parsed JSON reply.

    Retries the same prompt once if the reply cannot be parsed (e.g. truncated output).
    """
    for attempt in (1, 2):
        content = request_model(cfg, prompt)
        try:
            return extract_json(content)
        except ModelOutputError as e:
            if attempt == 2:
                raise
            print(f"[warn] {str(e).splitlines()[0]} Retrying once...")


def request_model(cfg: dict, prompt: str) -> str:
    """Send a prompt to the configured local backend and return the raw text reply."""
    backend = cfg.get("backend", "ollama").lower()
    timeout = cfg.get("timeout_seconds", 600)
    system = "You are a precise assistant. You always answer with valid JSON only."

    if backend == "ollama":
        url = f"{cfg['ollama_url'].rstrip('/')}/api/chat"
        payload = {
            "model": cfg["model"],
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": prompt},
            ],
            "format": "json",
            "stream": False,
            # Thinking is on by default for gemma4 and can eat most of num_ctx,
            # truncating the JSON reply. Keep it off unless the user opts in.
            "think": cfg.get("think", False),
            "options": {
                "temperature": cfg.get("temperature", 0.4),
                "num_ctx": cfg.get("num_ctx", 8192),
            },
        }
        r = requests.post(url, json=payload, timeout=timeout)
        r.raise_for_status()
        content = r.json()["message"]["content"]

    elif backend == "lmstudio":
        url = f"{cfg['lmstudio_url'].rstrip('/')}/v1/chat/completions"
        payload = {
            "model": cfg["model"],
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": prompt},
            ],
            "temperature": cfg.get("temperature", 0.4),
            "response_format": {"type": "json_object"},
            "stream": False,
        }
        r = requests.post(url, json=payload, timeout=timeout)
        r.raise_for_status()
        content = r.json()["choices"][0]["message"]["content"]

    else:
        sys.exit(f"Unknown backend '{backend}'. Use 'ollama' or 'lmstudio'.")

    return content


# ---------------------------------------------------------------------------
# Commands
# ---------------------------------------------------------------------------

def cmd_create(cfg: dict) -> None:
    if PLAN_FILE.exists():
        answer = ask("A plan already exists. Overwrite it? (y/N)", default="n").lower()
        if answer != "y":
            return

    print("\n=== StudyPlanAI - new study plan ===\n")
    topic = ask("1) Topic to study (e.g. Machine Learning algorithms)", validator=lambda s: len(s) > 2)
    total_days = ask("2) Total days", default=10, cast=int, validator=lambda n: 1 <= n <= 60)
    minutes = ask("3) Minutes per day", default=60, cast=int, validator=lambda n: 10 <= n <= 480)
    level = ask("4) Starting level (beginner / intermediate / advanced)", default="beginner",
                cast=str.lower, validator=lambda s: s in LEVELS)

    prompt = load_prompt("plan").format(
        topic=topic,
        total_days=total_days,
        minutes_per_day=minutes,
        level=level,
        language=cfg.get("language", "English"),
    )

    print(f"\nGenerating the plan with {cfg['model']} ({cfg['backend']})... this may take a minute.\n")
    result = call_model(cfg, prompt)

    days = result.get("days", [])
    if len(days) != total_days:
        print(f"[warn] Model returned {len(days)} days instead of {total_days}. Keeping them as-is.")
    for i, d in enumerate(days, start=1):  # normalise numbering
        d["day"] = i

    plan = {
        "topic": topic,
        "total_days": len(days),
        "minutes_per_day": minutes,
        "level": level,
        "language": cfg.get("language", "English"),
        "model": cfg["model"],
        "created": date.today().isoformat(),
        "current_day": 1,
        "summary": result.get("summary", ""),
        "days": days,
    }
    save_plan(plan)
    if LESSONS_DIR.exists():
        shutil.rmtree(LESSONS_DIR)

    print(f"Plan saved to {PLAN_FILE}\n")
    print_plan(plan)
    print("\nRun  python demo.py today  to get the first lesson.")


def print_plan(plan: dict) -> None:
    print(f"Topic: {plan['topic']}  |  {plan['total_days']} days x {plan['minutes_per_day']} min  |  level: {plan['level']}")
    if plan.get("summary"):
        print(wrap(plan["summary"]))
    print()
    for d in plan["days"]:
        mark = "x" if d["day"] < plan["current_day"] else (">" if d["day"] == plan["current_day"] else " ")
        print(f" [{mark}] Day {d['day']:>2}: {d['title']}")


def cmd_status(cfg: dict) -> None:
    plan = load_plan()
    done = plan["current_day"] - 1
    print(f"\nProgress: {done}/{plan['total_days']} days completed\n")
    print_plan(plan)


def cmd_today(cfg: dict) -> None:
    plan = load_plan()
    day = plan["current_day"]
    if day > plan["total_days"]:
        print("Plan completed. Congratulations! Run  python demo.py create  to start a new topic.")
        return

    LESSONS_DIR.mkdir(parents=True, exist_ok=True)
    lesson_file = LESSONS_DIR / f"day_{day:02d}.json"

    if lesson_file.exists():
        with lesson_file.open(encoding="utf-8") as f:
            lesson = json.load(f)
        print(f"[info] Lesson for day {day} already generated, showing the saved one.\n")
    else:
        info = plan["days"][day - 1]
        outline = "\n".join(f"  Day {d['day']}: {d['title']}" for d in plan["days"])
        prompt = load_prompt("lesson").format(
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
        print(f"Generating lesson for day {day} with {cfg['model']}...\n")
        lesson = call_model(cfg, prompt)
        with lesson_file.open("w", encoding="utf-8") as f:
            json.dump(lesson, f, indent=2, ensure_ascii=False)

    print_lesson(lesson, day, plan["total_days"])

    answer = ask("\nDid you complete this lesson? (y/N)", default="n").lower()
    if answer == "y":
        plan["current_day"] = day + 1
        save_plan(plan)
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


def cmd_reset(cfg: dict) -> None:
    answer = ask("Delete the current plan and all lessons? (y/N)", default="n").lower()
    if answer != "y":
        return
    if PLAN_FILE.exists():
        PLAN_FILE.unlink()
    if LESSONS_DIR.exists():
        shutil.rmtree(LESSONS_DIR)
    print("Done.")


# ---------------------------------------------------------------------------

def utf8_stdio() -> None:
    """Force UTF-8 output: redirected stdout on Windows defaults to cp1252, which
    cannot encode the Greek letters and math symbols that lessons contain."""
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")


def main() -> None:
    utf8_stdio()
    parser = argparse.ArgumentParser(description="StudyPlanAI demo")
    parser.add_argument("command", choices=["create", "today", "status", "reset"])
    args = parser.parse_args()

    cfg = load_config()
    {
        "create": cmd_create,
        "today": cmd_today,
        "status": cmd_status,
        "reset": cmd_reset,
    }[args.command](cfg)


if __name__ == "__main__":
    try:
        main()
    except requests.exceptions.ConnectionError:
        sys.exit("Cannot reach the model server. Is Ollama / LM Studio running?")
    except ModelOutputError as e:
        sys.exit(f"Model error: {e}")
    except KeyboardInterrupt:
        print("\nInterrupted.")
