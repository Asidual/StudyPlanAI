"""Reviewer role: a structured critique of the assembled plan, plus the single repair round.

The reviewer never blocks a build: if it fails twice the plan is accepted with a warning. The
coordinator applies at most one repair (regenerate the flagged days, re-review once) and then
accepts the plan, reporting what is left in review_after.
"""

from core.context import ArtifactError, BuildContext, call_role
from core.parsing import ModelOutputError
from core.prompts import load_prompt, render_days_block, render_issues_block, render_modules_block
from core.roles.scheduler import parse_title_entries

STEP_REVIEW = "[4/5] Reviewer"
STEP_REPAIR = "[5/5] Repair"
ISSUE_TYPES = ("forward_reference", "duplicate", "level_mismatch", "missing_review", "generic_title", "other")


def _first_line(e: Exception) -> str:
    return (str(e).splitlines() or [e.__class__.__name__])[0][:200]


def skipped_review() -> dict:
    return {"skipped": True, "summary": "", "issues": [], "flagged_days": []}


def validate_review(obj: dict, ctx: BuildContext) -> dict:
    """Normalise a review reply / 05_review.json. flagged_days is derived by Python (spec 5.6)."""
    if not isinstance(obj, dict):
        raise ArtifactError("not an object")
    if obj.get("skipped"):
        return skipped_review()
    raw = obj.get("issues", [])
    if not isinstance(raw, list):
        raise ArtifactError("'issues' is not a list")
    n = ctx.inputs.total_days
    issues = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        description = str(item.get("description", "") or "").strip()
        if not description:
            ctx.warn("Reviewer: dropped an issue without description")
            continue
        day = item.get("day")
        if day is not None and (isinstance(day, bool) or not isinstance(day, int) or not 1 <= day <= n):
            ctx.warn(f"Reviewer: issue refers to day {day!r} outside 1..{n}; kept as plan-wide")
            day = None
        kind = item.get("type") if item.get("type") in ISSUE_TYPES else "other"
        issues.append({"day": day, "type": kind, "description": description,
                       "fix_hint": str(item.get("fix_hint", "") or "").strip()})
    flagged = sorted({i["day"] for i in issues if i["day"] is not None})
    return {"skipped": False, "summary": str(obj.get("summary", "") or "").strip(), "issues": issues, "flagged_days": flagged}


def review_schedule(ctx: BuildContext, curriculum: dict, schedule: dict, label: str = STEP_REVIEW) -> dict:
    """Stage 05 (and the re-review inside stage 06)."""
    ctx.report(f"{label}: checking the plan...")
    t0 = ctx.clock()
    prompt = load_prompt("review").format(
        topic=ctx.inputs.topic,
        level=ctx.inputs.level,
        total_days=ctx.inputs.total_days,
        modules_block=render_modules_block(curriculum["modules"]),
        days_block=render_days_block(schedule["days"]),
    )
    try:
        review = call_role(ctx, "reviewer", prompt, validate_review)
    except (ModelOutputError, ArtifactError) as e:
        ctx.warn(f"Reviewer failed ({_first_line(e)}); plan accepted without review")
        return skipped_review()
    ctx.report(f"{label}: done in {ctx.clock() - t0:.0f} s "
               f"({len(review['issues'])} issue(s), {len(review['flagged_days'])} day(s) to repair)")
    return review


def apply_repair(schedule: dict, reply: dict, flagged: list[int], ctx: BuildContext) -> list[dict]:
    """The flagged days rewritten by the model; a flagged day the model skipped keeps its original."""
    entries = parse_title_entries(reply, schedule["total_days"])
    regenerated = []
    for d in schedule["days"]:
        if d["day"] not in flagged:
            continue
        written = entries.get(d["day"])
        if written is None:
            ctx.warn(f"Repair: no rewrite for day {d['day']}; keeping the original")
            continue
        regenerated.append({**d, **written, "title_source": "model"})
    return regenerated


def merge_repair(days: list[dict], regenerated: list[dict]) -> list[dict]:
    by_day = {d["day"]: d for d in regenerated}
    return [by_day.get(d["day"], d) for d in days]


def repair_schedule(ctx: BuildContext, curriculum: dict, schedule: dict, review: dict) -> dict:
    """Stage 06: one rewrite call for the flagged days, then one re-review. Never a second round."""
    flagged = list(review["flagged_days"])
    ctx.report(f"{STEP_REPAIR}: rewriting day(s) {', '.join(map(str, flagged))}...")
    prompt = load_prompt("repair_titles").format(
        topic=ctx.inputs.topic,
        level=ctx.inputs.level,
        language=ctx.inputs.language,
        total_days=ctx.inputs.total_days,
        minutes_per_day=ctx.inputs.minutes_per_day,
        modules_block=render_modules_block(curriculum["modules"]),
        days_block=render_days_block(schedule["days"]),
        issues_block=render_issues_block(review["issues"]),
        flagged_days=", ".join(map(str, flagged)),
    )
    try:
        regenerated = call_role(ctx, "repair", prompt, lambda reply, c: apply_repair(schedule, reply, flagged, c))
    except (ModelOutputError, ArtifactError) as e:
        ctx.warn(f"Repair failed ({_first_line(e)}); keeping the original days")
        regenerated = []
    repaired = {**schedule, "days": merge_repair(schedule["days"], regenerated)}
    review_after = review_schedule(ctx, curriculum, repaired, label=f"{STEP_REPAIR}: re-review")
    return {"flagged_days": flagged, "regenerated": regenerated, "review_after": review_after}


def validate_repair(obj: dict, ctx: BuildContext) -> dict:
    """Validator for 06_repair.json on resume."""
    if (not isinstance(obj, dict) or not isinstance(obj.get("flagged_days"), list)
            or not isinstance(obj.get("regenerated"), list) or not isinstance(obj.get("review_after"), dict)):
        raise ArtifactError("malformed repair artifact")
    n = ctx.inputs.total_days
    for d in obj["regenerated"]:
        ok = (isinstance(d, dict) and isinstance(d.get("day"), int) and 1 <= d["day"] <= n
              and isinstance(d.get("title"), str) and d["title"].strip())
        if not ok:
            raise ArtifactError("malformed regenerated day")
    return {
        "flagged_days": [d for d in obj["flagged_days"] if isinstance(d, int)],
        "regenerated": obj["regenerated"],
        "review_after": validate_review(obj["review_after"], ctx),
    }
