"""Shared pipeline types: the four inputs, the build context every role receives, the two error
classes, and call_role (model call + validation + one retry). Lives apart from pipeline.py so the
roles can import it without a circular import."""

import time
from dataclasses import asdict, dataclass, field
from typing import Any, Callable


@dataclass
class PlanInputs:
    topic: str
    total_days: int
    minutes_per_day: int
    level: str
    language: str

    def as_dict(self) -> dict:
        return asdict(self)


class ArtifactError(ValueError):
    """A model reply or a saved artifact does not have the required shape."""


class PipelineError(RuntimeError):
    """A required stage failed. The message names the stage and says how to resume."""


@dataclass
class BuildContext:
    inputs: PlanInputs
    model: Any                      # .complete_json(prompt, *, num_ctx=None) -> dict
    search: Any                     # SearchClient or None (None -> researcher skipped)
    store: Any                      # storage.json_store.BuildStore
    report: Callable[[str], None] = print
    model_name: str = ""
    search_provider: str = "none"
    num_ctx_curriculum: int = 16384
    max_results_per_query: int = 5
    warnings: list = field(default_factory=list)
    clock: Callable[[], float] = time.monotonic

    def warn(self, msg: str) -> None:
        self.warnings.append(msg)
        self.report(f"[warn] {msg}")


def call_validated(model, prompt: str, validator: Callable, *, warn: Callable[[str], None],
                   label: str = "reply", num_ctx: int | None = None):
    """Ask the model, validate the reply; on ArtifactError retry the same prompt once.

    ModelOutputError (unparseable reply after call_model's own HTTP retry) propagates unchanged.
    `validator` receives the raw reply; a caller that needs more context binds it in a closure.
    """
    for attempt in (1, 2):
        reply = model.complete_json(prompt, num_ctx=num_ctx)
        try:
            return validator(reply)
        except ArtifactError as e:
            if attempt == 2:
                raise
            warn(f"{label}: reply failed validation ({e}); retrying once")


def call_role(ctx: BuildContext, stage_name: str, prompt: str, validator: Callable, *, num_ctx: int | None = None) -> dict:
    """call_validated for a pipeline role: the validator also sees the BuildContext."""
    return call_validated(ctx.model, prompt, lambda reply: validator(reply, ctx),
                          warn=ctx.warn, label=stage_name, num_ctx=num_ctx)
