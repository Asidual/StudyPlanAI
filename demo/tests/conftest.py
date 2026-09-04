"""Shared fakes and fixtures. No test in this directory contacts a model or the network."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from core.context import BuildContext, PlanInputs  # noqa: E402
from storage.json_store import BuildStore  # noqa: E402


class FakeModel:
    """Returns scripted replies in order and records every prompt. A reply may be an exception to raise."""

    def __init__(self, replies=()):
        self.replies = list(replies)
        self.prompts: list[str] = []
        self.num_ctx: list = []

    def complete_json(self, prompt: str, *, num_ctx=None) -> dict:
        self.prompts.append(prompt)
        self.num_ctx.append(num_ctx)
        if not self.replies:
            raise AssertionError(f"FakeModel: no scripted reply left for prompt #{len(self.prompts)}")
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply

    @property
    def calls(self) -> int:
        return len(self.prompts)


class FakeSearch:
    name = "fake"

    def __init__(self, results=None, error=None):
        self.results = results or []
        self.error = error
        self.queries: list[str] = []

    def search(self, query: str, max_results: int) -> list[dict]:
        self.queries.append(query)
        if self.error is not None:
            raise self.error
        return list(self.results)[:max_results]


INPUTS = PlanInputs(topic="Machine Learning algorithms", total_days=10, minutes_per_day=60,
                    level="beginner", language="Italian")

# 4 modules, 480 min total. With 10 days (review days 7 and 10 -> 8 study days) the scheduler gives 2 days each.
CURRICULUM_REPLY = {
    "overview": "From linear models to decision trees.",
    "modules": [
        {"id": "a", "title": "Linear regression", "prerequisites": [], "estimated_minutes": 120, "key_terms": ["MSE"],
         "outcomes": ["Fit a line by least squares", "Interpret coefficients", "Evaluate with MSE"]},
        {"id": "b", "title": "Logistic regression", "prerequisites": ["a"], "estimated_minutes": 100,
         "outcomes": ["Sigmoid and decision boundary", "Cross-entropy loss"]},
        {"id": "c", "title": "Gradient descent", "prerequisites": ["a"], "estimated_minutes": 100,
         "outcomes": ["The update rule", "Learning rate effects"]},
        {"id": "d", "title": "Decision trees", "prerequisites": [], "estimated_minutes": 160,
         "outcomes": ["Splitting criteria", "Overfitting and pruning"]},
    ],
}

CLEAN_REVIEW = {"summary": "Looks consistent.", "issues": []}


def titles_reply(n: int, prefix: str = "Title") -> dict:
    return {"days": [
        {"day": d, "title": f"{prefix} {d}", "goal": f"Goal {d}", "prerequisites": "none" if d == 1 else f"Day {d - 1}"}
        for d in range(1, n + 1)
    ]}


@pytest.fixture
def make_ctx(tmp_path):
    def _make(replies=(), search=None, inputs=INPUTS, **overrides):
        reports: list[str] = []
        ctx = BuildContext(
            inputs=inputs,
            model=FakeModel(replies),
            search=search,
            store=BuildStore(tmp_path / "plan_build"),
            report=reports.append,
            model_name="fake-model",
            search_provider=search.name if search is not None else "none",
            **overrides,
        )
        ctx.reports = reports
        return ctx
    return _make
