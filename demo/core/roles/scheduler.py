"""Scheduler role. Python does the arithmetic (exactly N days, review days, effort distribution);
the model only writes titles for the skeleton Python built (schedule_days, added in a later task)."""

import math

from core.context import ArtifactError, BuildContext, PlanInputs, call_role
from core.prompts import load_prompt, render_days_block, render_modules_block

KINDS = ("study", "practice", "review")
TITLE_MAX = 120


# ---------------------------------------------------------------------------
# Arithmetic (spec 6)
# ---------------------------------------------------------------------------

def review_days(total_days: int) -> list[int]:
    """Last day is a review day (N >= 2); for N >= 10 also every 7th day up to N-2."""
    if total_days < 2:
        return []
    intermediate = list(range(7, total_days - 1, 7)) if total_days >= 10 else []
    return intermediate + [total_days]


def study_days(total_days: int) -> int:
    return total_days - len(review_days(total_days))


def module_bounds(total_days: int) -> tuple[int, int]:
    """(min_modules, max_modules) to ask the curriculum architect for."""
    max_modules = max(1, min(6, study_days(total_days)))
    return min(3, max_modules), max_modules


def days_per_module(estimates: list[int], study: int) -> list[int]:
    """Each module gets 1 day, the rest proportionally to effort with largest-remainder rounding."""
    n = len(estimates)
    if n == 0 or study < n:
        raise ValueError(f"cannot fit {n} modules into {study} study days")
    counts = [1] * n
    remaining = study - n
    if remaining == 0:
        return counts
    total = sum(estimates)
    shares = [remaining * e / total for e in estimates] if total > 0 else [remaining / n] * n
    floors = [math.floor(s) for s in shares]
    leftover = remaining - sum(floors)
    by_fraction = sorted(range(n), key=lambda i: (-(shares[i] - floors[i]), i))
    for i in by_fraction[:leftover]:
        floors[i] += 1
    return [c + f for c, f in zip(counts, floors)]


def split_outcomes(outcomes: list[str], k: int) -> list[tuple[str, list[str]]]:
    """Distribute a module's outcomes over its k days: consecutive chunks, or one each + practice days."""
    total = len(outcomes)
    if total >= k:
        return [("study", outcomes[(j * total) // k:((j + 1) * total) // k]) for j in range(k)]
    return [("study", [o]) for o in outcomes] + [("practice", [])] * (k - total)


def build_skeleton(inputs: PlanInputs, curriculum: dict) -> dict:
    """The day-by-day structure with exactly inputs.total_days entries and no titles yet."""
    n = inputs.total_days
    reviews = review_days(n)
    modules = curriculum["modules"]
    counts = days_per_module([m["estimated_minutes"] for m in modules], n - len(reviews))

    entries = []  # (kind, module_id, outcomes) in module order
    for m, k in zip(modules, counts):
        for kind, outs in split_outcomes(m["outcomes"], k):
            entries.append((kind, m["id"], outs))

    days, seen, it = [], [], iter(entries)
    for d in range(1, n + 1):
        if d in reviews:
            days.append({"day": d, "kind": "review", "module_ids": list(seen), "outcomes": []})
        else:
            kind, mid, outs = next(it)
            if mid not in seen:
                seen.append(mid)
            days.append({"day": d, "kind": kind, "module_ids": [mid], "outcomes": list(outs)})
    return {"total_days": n, "minutes_per_day": inputs.minutes_per_day, "review_days": reviews, "days": days}


def fallback_day(day: dict, curriculum: dict) -> dict:
    """Title/goal/prerequisites for a day the model did not write (spec 6.5)."""
    titles = {m["id"]: m["title"] for m in curriculum["modules"]}
    names = [titles.get(i, i) for i in day["module_ids"]]
    if day["kind"] == "review":
        title = "Review: " + ", ".join(names)
        goal = "Integrate and review what was learned so far"
    elif day["kind"] == "practice":
        title = f"{names[0]}: practice"
        goal = f"Consolidate {names[0]} with exercises"
    else:
        title = f"{names[0]}: {day['outcomes'][0]}"
        goal = "; ".join(day["outcomes"])
    prerequisites = "none" if day["day"] == 1 else f"Days 1-{day['day'] - 1}"
    return {"title": title[:TITLE_MAX], "goal": goal, "prerequisites": prerequisites}


# ---------------------------------------------------------------------------
# Titles (one model call, spec 5.5)
# ---------------------------------------------------------------------------

STEP = "[3/5] Scheduler"

# One reply carries every day of the plan, so the window has to grow with N: a 60-day plan puts
# ~60 skeleton lines in the prompt and asks for ~60 title/goal/prerequisites entries back, which
# does not fit in the default 8192 and would come back truncated.
TITLES_NUM_CTX_MIN = 8192
TITLES_NUM_CTX_MAX = 16384
TITLES_TOKENS_PER_DAY = 220


def titles_num_ctx(total_days: int) -> int:
    """Context window for the titles call, scaled to the number of days and capped at 16384."""
    return min(TITLES_NUM_CTX_MAX, max(TITLES_NUM_CTX_MIN, 2048 + TITLES_TOKENS_PER_DAY * total_days))


def parse_title_entries(reply: dict, total_days: int) -> dict[int, dict]:
    """{day: {"title", "goal", "prerequisites"}} for every usable entry of a titles/repair reply."""
    if not isinstance(reply, dict) or not isinstance(reply.get("days"), list):
        raise ArtifactError("reply has no 'days' list")
    by_day: dict[int, dict] = {}
    for e in reply["days"]:
        if not isinstance(e, dict):
            continue
        d = e.get("day")
        if isinstance(d, bool) or not isinstance(d, int) or not 1 <= d <= total_days or d in by_day:
            continue
        title = e.get("title")
        if not isinstance(title, str) or not title.strip():
            continue
        by_day[d] = {
            "title": title.strip()[:TITLE_MAX],
            "goal": str(e.get("goal", "") or "").strip(),
            "prerequisites": str(e.get("prerequisites", "") or "").strip() or "none",
        }
    return by_day


def apply_titles(skeleton: dict, reply: dict, curriculum: dict, ctx: BuildContext) -> dict:
    """Merge the model's titles into the skeleton; days the model skipped get a fallback."""
    by_day = parse_title_entries(reply, skeleton["total_days"])
    days = []
    for sk in skeleton["days"]:
        written = by_day.get(sk["day"])
        if written is None:
            ctx.warn(f"Scheduler: no title for day {sk['day']} in the reply, using a fallback")
            days.append({**sk, **fallback_day(sk, curriculum), "title_source": "fallback"})
        else:
            days.append({**sk, **written, "title_source": "model"})
    return {**skeleton, "days": days}


def validate_schedule(obj: dict, ctx: BuildContext) -> dict:
    """Validator for 04_schedule.json on resume: exactly N well-formed, numbered days."""
    n = ctx.inputs.total_days
    if not isinstance(obj, dict) or not isinstance(obj.get("days"), list):
        raise ArtifactError("no 'days' list")
    days = obj["days"]
    if len(days) != n:
        raise ArtifactError(f"{len(days)} days instead of {n}")
    for i, d in enumerate(days, start=1):
        ok = (isinstance(d, dict) and d.get("day") == i and d.get("kind") in KINDS
              and isinstance(d.get("module_ids"), list) and isinstance(d.get("outcomes"), list)
              and isinstance(d.get("title"), str) and d["title"].strip())
        if not ok:
            raise ArtifactError(f"day {i} is malformed")
    return {"total_days": n, "minutes_per_day": ctx.inputs.minutes_per_day, "review_days": review_days(n), "days": days}


def schedule_days(ctx: BuildContext, curriculum: dict) -> dict:
    """Stage 04: build the skeleton (pure), then one model call for titles; N days guaranteed."""
    inputs = ctx.inputs
    skeleton = build_skeleton(inputs, curriculum)
    budget = study_days(inputs.total_days) * inputs.minutes_per_day
    estimate = sum(m["estimated_minutes"] for m in curriculum["modules"])
    if estimate > budget:
        ctx.warn(f"Scheduler: curriculum estimates {estimate} min but the budget is {budget} min; the plan is compressed")
    ctx.report(f"{STEP}: {inputs.total_days} days laid out ({len(skeleton['review_days'])} review); writing titles...")
    t0 = ctx.clock()
    prompt = load_prompt("schedule_titles").format(
        topic=inputs.topic,
        level=inputs.level,
        language=inputs.language,
        total_days=inputs.total_days,
        minutes_per_day=inputs.minutes_per_day,
        modules_block=render_modules_block(curriculum["modules"]),
        days_block=render_days_block(skeleton["days"]),
    )
    schedule = call_role(ctx, "scheduler", prompt, lambda reply, c: apply_titles(skeleton, reply, curriculum, c),
                         num_ctx=titles_num_ctx(inputs.total_days))
    fallbacks = sum(1 for d in schedule["days"] if d["title_source"] == "fallback")
    suffix = f" ({fallbacks} fallback titles)" if fallbacks else ""
    ctx.report(f"{STEP}: done in {ctx.clock() - t0:.0f} s{suffix}")
    return schedule
