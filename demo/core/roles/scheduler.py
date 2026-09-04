"""Scheduler role. Python does the arithmetic (exactly N days, review days, effort distribution);
the model only writes titles for the skeleton Python built (schedule_days, added in a later task)."""

import math

from core.context import PlanInputs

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
