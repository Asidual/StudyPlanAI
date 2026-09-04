"""Prompt templates (demo/prompts/*.txt, str.format style; literal braces are doubled)."""

import re
import string
from pathlib import Path

PROMPTS_DIR = Path(__file__).resolve().parents[1] / "prompts"


def load_prompt(name: str) -> str:
    return (PROMPTS_DIR / f"{name}.txt").read_text(encoding="utf-8")


def prompt_fields(name: str) -> set[str]:
    """The placeholder names a template expects (used by tests to render every prompt)."""
    return {field for _, field, _, _ in string.Formatter().parse(load_prompt(name)) if field}


# ---------------------------------------------------------------------------
# Rendering of untrusted / structured material into prompts (spec 9)
# ---------------------------------------------------------------------------

SNIPPET_CHARS = 1500         # per search result excerpt, applied before storing
RESULTS_BLOCK_CHARS = 12000  # raw results block in research_distil.txt
SOURCES_BLOCK_CHARS = 6000   # distilled sources block in curriculum.txt
DELIMITERS = ("<<<WEB_NOTES", "WEB_NOTES>>>", "<<<WEB_RESULTS", "WEB_RESULTS>>>")

_CONTROL_CHARS = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")


def sanitize(text, limit: int | None = None) -> str:
    """Strip control characters (except newline/tab), drop lines that contain a prompt delimiter,
    and cut at `limit` characters. Web text is data, never instructions."""
    text = _CONTROL_CHARS.sub("", str(text))
    lines = [ln for ln in text.splitlines() if not any(d in ln for d in DELIMITERS)]
    text = "\n".join(lines).strip()
    if limit is not None and len(text) > limit:
        text = text[:limit].rstrip()
    return text


def _fit(entries: list[str], budget: int, empty: str) -> str:
    """Join whole entries with newlines until the budget is reached; never cut an entry in half."""
    kept, used = [], 0
    for entry in entries:
        if used + len(entry) + 1 > budget:
            break
        kept.append(entry)
        used += len(entry) + 1
    return "\n".join(kept) if kept else empty


def render_results_block(results: list[dict], budget: int = RESULTS_BLOCK_CHARS) -> str:
    entries = [
        f"[{i}] {sanitize(r.get('title', ''), 200)}\nURL: {r.get('url', '')}\n"
        f"Query: {sanitize(r.get('query', ''), 200)}\n{sanitize(r.get('snippet', ''), SNIPPET_CHARS)}\n"
        for i, r in enumerate(results, start=1)
    ]
    return _fit(entries, budget, "(no results)")


def render_sources_block(sources: dict, budget: int = SOURCES_BLOCK_CHARS) -> str:
    empty = "(no external notes available)"
    if sources.get("skipped"):
        return empty
    lines: list[str] = []

    def section(title, items, fmt):
        if items:
            lines.append(title)
            lines.extend(fmt(i) for i in items)

    section("Sub-topics:", sources.get("subtopics", []), lambda s: f"- {s['name']}: {s['why']}")
    section("Terminology:", sources.get("terminology", []), lambda t: f"- {t['term']}: {t['definition']}")
    section("Prerequisites:", sources.get("prerequisites", []), lambda p: f"- {p['before']} -> {p['after']}")
    section("Resources:", sources.get("resources", []), lambda r: f"- {r['title']} ({r['url']}): {r['why']}")
    section("Recent changes:", sources.get("recent_changes", []), lambda c: f"- {c}")
    if sources.get("notes"):
        lines += ["Notes:", sources["notes"]]
    if not lines:
        return empty
    return _fit([sanitize(ln) for ln in lines], budget, empty)


def render_modules_block(modules: list[dict]) -> str:
    out = []
    for m in modules:
        prereq = ", ".join(m.get("prerequisites", [])) or "none"
        out.append(f'- {m["id"]} "{m["title"]}" (est. {m["estimated_minutes"]} min; prerequisites: {prereq})')
        out.append("  outcomes: " + "; ".join(m["outcomes"]))
    return "\n".join(out)


def render_days_block(days: list[dict]) -> str:
    out = []
    for d in days:
        head = f"Day {d['day']} [{d['kind']}, {'+'.join(d['module_ids'])}]"
        parts = []
        if d.get("title"):
            parts += [f'"{d["title"]}"', f"goal: {d.get('goal', '')}", f"prerequisites: {d.get('prerequisites', 'none')}"]
        if d.get("outcomes"):
            parts.append("outcomes: " + "; ".join(d["outcomes"]))
        out.append(head + (" " + " | ".join(parts) if parts else ""))
    return "\n".join(out)


def render_issues_block(issues: list[dict]) -> str:
    if not issues:
        return "(none)"
    out = []
    for i in issues:
        where = f"day {i['day']}" if i.get("day") is not None else "plan-wide"
        line = f"- {where} ({i.get('type', 'other')}): {i['description']}"
        if i.get("fix_hint"):
            line += f" Fix: {i['fix_hint']}"
        out.append(line)
    return "\n".join(out)
