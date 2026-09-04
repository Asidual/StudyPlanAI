"""Request bodies. Field-level checks stay in service.validate_inputs so the CLI and the API
reject exactly the same things."""

from pydantic import BaseModel


class PlanRequest(BaseModel):
    topic: str = ""
    total_days: int | None = None
    minutes_per_day: int | None = None
    level: str = ""


class QuizRequest(BaseModel):
    answers: list[int | None] = []
