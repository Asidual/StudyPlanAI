"""The coordinator: plain Python calls the roles in a fixed order and persists every artifact.
No model decides what happens next."""

from typing import Callable

from core.context import ArtifactError, BuildContext, PipelineError
from core.parsing import ModelOutputError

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
