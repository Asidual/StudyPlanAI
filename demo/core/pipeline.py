"""The coordinator: plain Python calls the roles in a fixed order and persists every artifact.
No model decides what happens next."""

from datetime import date, datetime
from typing import Callable

from core.context import ArtifactError, BuildContext, PipelineError
from core.parsing import ModelOutputError
from core.roles import curriculum as curriculum_role
from core.roles import researcher, reviewer, scheduler

RESUME_HINT = "Run  python demo.py create  again to resume from this step."


def stage(ctx: BuildContext, name: str, validator: Callable, producer: Callable[[], dict]) -> dict:
    """Return the artifact `name`: reuse it if a valid copy is on disk, otherwise produce and save it.

    Reusing is what makes an interrupted build resume. When the saved copy is invalid, it and every
    later artifact are deleted before regenerating, because later artifacts depend on this one.
    """
    existing = ctx.store.load(name)
    if existing is not None:
        try:
            artifact = validator(existing, ctx)
            ctx.report(f"[resume] {name}.json reused")
            return artifact
        except ArtifactError as e:
            ctx.warn(f"{name}.json is invalid ({e}); regenerating")
    ctx.store.delete_from(name)
    try:
        artifact = producer()
    except (ModelOutputError, ArtifactError) as e:
        first_line = str(e).splitlines()[0] if str(e) else e.__class__.__name__
        raise PipelineError(f"Stage {name} failed: {first_line} {RESUME_HINT}") from e
    ctx.store.save(name, artifact)
    return artifact


PIPELINE_VERSION = 1


def build_plan(ctx: BuildContext) -> dict:
    """Run the four roles in order, persisting every artifact; return the plan.json content.

    Researcher (optional) -> Curriculum architect -> Scheduler -> Reviewer (+ at most one repair).
    Every stage goes through stage(), so an interrupted build resumes from the last valid artifact.
    """
    store = ctx.store
    t0 = ctx.clock()
    if store.load("00_inputs") is None:
        store.save("00_inputs", {
            **ctx.inputs.as_dict(),
            "model": ctx.model_name,
            "search_provider": ctx.search_provider,
            "started": datetime.now().isoformat(timespec="seconds"),
            "status": "in_progress",
        })

    queries = stage(ctx, "01_queries", researcher.validate_queries, lambda: researcher.research_queries(ctx))
    allowed_urls = {r["url"] for r in queries["results"]}
    sources = stage(ctx, "02_sources", lambda obj, c: researcher.validate_sources(obj, c, allowed_urls),
                    lambda: researcher.research_distil(ctx, queries))
    curriculum = stage(ctx, "03_curriculum", curriculum_role.validate_curriculum,
                       lambda: curriculum_role.design_curriculum(ctx, sources))
    schedule = stage(ctx, "04_schedule", scheduler.validate_schedule, lambda: scheduler.schedule_days(ctx, curriculum))
    review = stage(ctx, "05_review", reviewer.validate_review, lambda: reviewer.review_schedule(ctx, curriculum, schedule))
    repair = None
    if review["flagged_days"]:
        repair = stage(ctx, "06_repair", reviewer.validate_repair,
                       lambda: reviewer.repair_schedule(ctx, curriculum, schedule, review))
    else:
        ctx.report(f"{reviewer.STEP_REPAIR}: not needed")

    plan = assemble_plan(ctx, curriculum, schedule, sources, review, repair, duration=ctx.clock() - t0)
    store.mark_complete()
    ctx.report(f"Plan built in {plan['build']['duration_seconds']} s")
    return plan


def assemble_plan(ctx: BuildContext, curriculum: dict, schedule: dict, sources: dict, review: dict,
                  repair: dict | None, duration: float) -> dict:
    """plan.json (spec 5.8): the keys today/status already read keep their names; new keys are additive."""
    days = schedule["days"] if repair is None else reviewer.merge_repair(schedule["days"], repair["regenerated"])
    final_review = repair["review_after"] if repair is not None else review
    inputs = ctx.inputs
    return {
        "topic": inputs.topic,
        "total_days": inputs.total_days,
        "minutes_per_day": inputs.minutes_per_day,
        "level": inputs.level,
        "language": inputs.language,
        "model": ctx.model_name,
        "created": date.today().isoformat(),
        "current_day": 1,
        "summary": curriculum["overview"],
        "days": [
            {"day": d["day"], "title": d["title"], "goal": d["goal"], "prerequisites": d["prerequisites"],
             "kind": d["kind"], "module_ids": d["module_ids"]}
            for d in days
        ],
        "modules": curriculum["modules"],
        "resources": sources.get("resources", []),
        "build": {
            "pipeline_version": PIPELINE_VERSION,
            "web_research": not sources.get("skipped", True),
            "search_provider": ctx.search_provider,
            "repaired_days": list(review["flagged_days"]),
            "remaining_issues": final_review["issues"],
            "warnings": list(ctx.warnings),
            "duration_seconds": int(round(duration)),
        },
    }
