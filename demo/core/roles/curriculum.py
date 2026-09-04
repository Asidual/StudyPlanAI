"""Curriculum architect role: topic + level + sources -> ordered modules (WHAT to teach), not days."""

from core.context import ArtifactError, BuildContext, call_role
from core.prompts import load_prompt, render_sources_block
from core.roles.scheduler import module_bounds, study_days

STEP = "[2/5] Curriculum architect"
MAX_OUTCOMES = 8
MAX_KEY_TERMS = 10


def merge_smallest_modules(modules: list[dict], max_modules: int) -> list[dict]:
    """Merge the module with the smallest estimate into its predecessor until the count fits.
    If the smallest is the first module, the second is merged into it instead."""
    mods = [dict(m) for m in modules]
    while len(mods) > max_modules:
        i = min(range(len(mods)), key=lambda j: (mods[j]["estimated_minutes"], j))
        if i == 0:
            i = 1
        src, dst = mods.pop(i), mods[i - 1]
        dst["outcomes"] = dst["outcomes"] + src["outcomes"]
        dst["estimated_minutes"] = dst["estimated_minutes"] + src["estimated_minutes"]
        dst["key_terms"] = dst["key_terms"] + src["key_terms"]
        dst["prerequisites"] = [p for p in dst["prerequisites"] + src["prerequisites"] if p not in (dst["id"], src["id"])]
        for m in mods:  # later modules that built on src now build on dst
            m["prerequisites"] = [dst["id"] if p == src["id"] else p for p in m["prerequisites"]]
    return mods


def validate_curriculum(obj: dict, ctx: BuildContext) -> dict:
    """Normalise the curriculum reply (spec 5.4). Raises ArtifactError on unrecoverable shape."""
    if not isinstance(obj, dict) or not isinstance(obj.get("modules"), list) or not obj["modules"]:
        raise ArtifactError("no 'modules' list")
    n = ctx.inputs.total_days
    min_modules, max_modules = module_bounds(n)
    budget = study_days(n) * ctx.inputs.minutes_per_day
    default_minutes = max(1, budget // len(obj["modules"]))

    parsed = []
    for i, m in enumerate(obj["modules"], start=1):
        if not isinstance(m, dict):
            raise ArtifactError(f"module #{i} is not an object")
        title = str(m.get("title", "")).strip()
        raw_outcomes = m.get("outcomes") if isinstance(m.get("outcomes"), list) else []
        outcomes = [str(o).strip() for o in raw_outcomes if str(o).strip()]
        if not title or not outcomes:
            raise ArtifactError(f"module #{i} has no title or no outcomes")
        if len(outcomes) > MAX_OUTCOMES:
            ctx.warn(f"Curriculum: module '{title}' has {len(outcomes)} outcomes, keeping {MAX_OUTCOMES}")
            outcomes = outcomes[:MAX_OUTCOMES]
        minutes = m.get("estimated_minutes")
        if isinstance(minutes, bool) or not isinstance(minutes, (int, float)) or minutes <= 0:
            ctx.warn(f"Curriculum: module '{title}' has invalid estimated_minutes {minutes!r}; using {default_minutes}")
            minutes = default_minutes
        raw_terms = m.get("key_terms") if isinstance(m.get("key_terms"), list) else []
        key_terms = [str(k).strip() for k in raw_terms if str(k).strip()][:MAX_KEY_TERMS]
        raw_prereqs = m.get("prerequisites") if isinstance(m.get("prerequisites"), list) else []
        parsed.append({
            "id": str(m.get("id") or f"module-{i}"),
            "title": title,
            "outcomes": outcomes,
            "prerequisites": [str(p) for p in raw_prereqs],
            "estimated_minutes": int(minutes),
            "key_terms": key_terms,
        })

    if len(parsed) > max_modules:
        ctx.warn(f"Curriculum: {len(parsed)} modules but at most {max_modules} fit in {n} days; merging the smallest")
        parsed = merge_smallest_modules(parsed, max_modules)
    if len(parsed) < min_modules:
        ctx.warn(f"Curriculum: only {len(parsed)} module(s), expected at least {min_modules}")

    mapping: dict[str, str] = {}
    for i, m in enumerate(parsed, start=1):
        mapping.setdefault(m["id"], f"m{i}")
    modules = []
    for i, m in enumerate(parsed, start=1):
        new_id = f"m{i}"
        prereqs: list[str] = []
        for p in m["prerequisites"]:
            target = mapping.get(p)
            if target is None or int(target[1:]) >= i:
                ctx.warn(f"Curriculum: module {new_id} prerequisite '{p}' dropped (unknown or not an earlier module)")
                continue
            if target not in prereqs:
                prereqs.append(target)
        modules.append({**m, "id": new_id, "prerequisites": prereqs})

    return {"overview": str(obj.get("overview", "")).strip(), "modules": modules}


def design_curriculum(ctx: BuildContext, sources: dict) -> dict:
    """Stage 03: one model call with the (possibly empty) web notes; num_ctx raised for this call."""
    inputs = ctx.inputs
    min_modules, max_modules = module_bounds(inputs.total_days)
    study = study_days(inputs.total_days)
    ctx.report(f"{STEP}: designing modules...")
    t0 = ctx.clock()
    prompt = load_prompt("curriculum").format(
        topic=inputs.topic,
        level=inputs.level,
        language=inputs.language,
        total_days=inputs.total_days,
        minutes_per_day=inputs.minutes_per_day,
        study_days=study,
        budget_minutes=study * inputs.minutes_per_day,
        min_modules=min_modules,
        max_modules=max_modules,
        sources_block=render_sources_block(sources),
    )
    curriculum = call_role(ctx, "curriculum", prompt, validate_curriculum, num_ctx=ctx.num_ctx_curriculum)
    ctx.report(f"{STEP}: done in {ctx.clock() - t0:.0f} s ({len(curriculum['modules'])} modules)")
    return curriculum
