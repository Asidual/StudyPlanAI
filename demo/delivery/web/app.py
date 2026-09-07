"""FastAPI routes. They translate HTTP to service.py and back, and nothing else."""

import json
import os
from dataclasses import asdict
from pathlib import Path
from typing import Mapping

from fastapi import FastAPI, Query
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles

from delivery.web import service
from delivery.web.jobs import JobBusy, JobRunner
from delivery.web.models import PlanRequest, QuizRequest
from storage.json_store import ARTIFACT_NAMES

DIST_DIR = Path(__file__).resolve().parents[3] / "FrontEnd" / "dist"
DEV_ORIGIN = "http://localhost:5173"
NO_UI = ("The API is running. The interface has not been built yet:\n"
         "  cd FrontEnd && npm install && npm run build\n"
         "For UI development run  npm run dev  and open http://localhost:5173\n")


def _error(status: int, message: str) -> JSONResponse:
    return JSONResponse({"error": message}, status_code=status)


def _validation_message(exc: RequestValidationError) -> str:
    """Turn FastAPI's `{"detail": [...]}` shape into the one readable line every other error uses."""
    parts = []
    for err in exc.errors():
        loc = ".".join(str(p) for p in err.get("loc", ()) if p not in ("body", "query", "path"))
        msg = err.get("msg", "invalid value")
        parts.append(f"{loc}: {msg}" if loc else msg)
    return "; ".join(parts) or "invalid request"


def _safe_static(dist_root: Path, full_path: str) -> Path | None:
    """Resolve `full_path` under `dist_root`, or None if it would escape it.

    Never trust the client, Starlette or the OS path separator to have normalised the path
    already: a rooted or drive-qualified `full_path` makes `dist_root / full_path` discard
    `dist_root` entirely (that is how pathlib joins paths), and a `..` segment climbs back out
    after the join. Both are checked before the join, and the resolved result is re-checked
    against the resolved root before it is ever handed to FileResponse.
    """
    if not full_path:
        return None
    candidate_path = Path(full_path)
    if candidate_path.is_absolute() or ".." in candidate_path.parts:
        return None
    candidate = (dist_root / full_path).resolve()
    if not candidate.is_relative_to(dist_root):
        return None
    return candidate if candidate.is_file() else None


def create_app(cfg: dict, storage, environ: Mapping | None = None,
               runner: JobRunner | None = None, dist_dir: Path | None = None) -> FastAPI:
    environ = os.environ if environ is None else environ
    dist_dir = DIST_DIR if dist_dir is None else dist_dir
    has_ui = (dist_dir / "index.html").exists()
    app = FastAPI(title="StudyPlanAI")
    app.state.runner = runner or JobRunner()

    @app.exception_handler(RequestValidationError)
    async def on_validation_error(request, exc: RequestValidationError):
        return _error(400, _validation_message(exc))

    if not has_ui:
        # The dev-mode Vite server is the only cross-origin client there is: once a build is
        # served from here, the browser talks to this same origin and needs no CORS allowance.
        app.add_middleware(CORSMiddleware, allow_origins=[DEV_ORIGIN], allow_methods=["*"],
                           allow_headers=["*"])

    def plan_or_error():
        plan = service.usable_plan(storage)
        return plan, (None if plan is not None else _error(404, "no plan yet"))

    # --- state and plan ---

    @app.get("/api/state")
    def get_state():
        return service.app_state(cfg, storage, environ, app.state.runner)

    @app.get("/api/plan")
    def get_plan():
        plan, missing = plan_or_error()
        return missing or plan

    @app.delete("/api/plan", status_code=204)
    def delete_plan():
        # Same guard as POST /api/plan's `_start`: a running job owns the build store, and
        # wiping it out from under one destroys the resume artifacts the whole design depends
        # on. It would also let a still-running job's later `storage.save_plan(plan)` silently
        # recreate the very plan this call just deleted.
        job = app.state.runner.current()
        if job is not None:
            return _error(409, f"a {job.kind} job is already running")
        storage.delete_plan()
        storage.clear_lessons()
        storage.build_store().wipe()
        return Response(status_code=204)

    @app.post("/api/plan", status_code=202)
    def post_plan(body: PlanRequest):
        try:
            inputs = service.validate_inputs(body.model_dump(), cfg)
        except service.ValidationError as e:
            return _error(400, str(e))

        def work(report):
            # Wipe only from inside the job: start() below claims ownership of "current" before
            # this runs, so a concurrent POST that loses the race to JobBusy never reaches here
            # and the running build's artifacts are never touched.
            storage.build_store().wipe()
            return service.build_plan_job(cfg, storage, environ, inputs)(report)

        return _start("plan", work)

    @app.post("/api/plan/resume", status_code=202)
    def resume_plan():
        store = storage.build_store()
        if store.status() != "in_progress":
            return _error(404, "there is no interrupted build to resume")
        saved = store.load("00_inputs") or {}
        try:
            inputs = service.validate_inputs(saved, cfg)
        except service.ValidationError as e:
            return _error(400, f"the interrupted build cannot be resumed: {e}")
        return _start("plan", service.build_plan_job(cfg, storage, environ, inputs))

    # --- lessons ---

    @app.get("/api/lesson/{day}")
    def get_lesson(day: int):
        if day < 1:
            return _error(400, "day must be at least 1")
        lesson = storage.load_lesson(day)
        if lesson is None:
            return _error(404, f"day {day} has no lesson yet")
        return service.public_lesson(lesson)

    @app.post("/api/lesson/{day}", status_code=202)
    def post_lesson(day: int):
        plan, missing = plan_or_error()
        if missing:
            return missing
        if not 1 <= day <= plan["total_days"]:
            return _error(400, f"day must be between 1 and {plan['total_days']}")
        if storage.load_lesson(day) is not None:
            return JSONResponse({"already": True}, status_code=200)
        return _start("lesson", service.build_lesson_job(cfg, storage, day))

    @app.post("/api/lesson/{day}/exercises", status_code=202)
    def post_exercises(day: int):
        plan, missing = plan_or_error()
        if missing:
            return missing
        if not 1 <= day <= plan["total_days"]:
            return _error(400, f"day must be between 1 and {plan['total_days']}")
        lesson = storage.load_lesson(day)
        if lesson is None:
            return _error(404, f"day {day} has no lesson yet")
        if service.remaining_slots(lesson) <= 0:
            return _error(400, f"day {day} already has the maximum of "
                               f"{service.MAX_EXERCISES_PER_DAY} exercises")
        return _start("exercises", service.build_exercises_job(cfg, storage, day))

    @app.post("/api/lesson/{day}/quiz")
    def post_quiz(day: int, body: QuizRequest):
        if day < 1:
            return _error(400, "day must be at least 1")
        try:
            return service.submit_quiz(storage, day, body.answers)
        except service.ValidationError as e:
            return _error(400, str(e))

    @app.post("/api/day/{day}/complete")
    def post_complete(day: int):
        try:
            return service.complete_day(storage, day)
        except service.ValidationError as e:
            return _error(400, str(e))

    # --- jobs ---

    def _start(kind: str, work):
        try:
            job = app.state.runner.start(kind, work)
        except JobBusy as e:
            return _error(409, str(e))
        return JSONResponse({"job_id": job.id}, status_code=202)

    def _artifacts() -> list[str]:
        store = storage.build_store()
        return [name for name in ARTIFACT_NAMES if store.path(name).exists()]

    @app.get("/api/jobs/{job_id}")
    def get_job(job_id: str):
        job = app.state.runner.get(job_id)
        if job is None:
            return _error(404, "unknown job")
        return {"id": job.id, "kind": job.kind, "state": job.state, "error": job.error,
                "artifacts": _artifacts() if job.kind == "plan" else [],
                "events": [asdict(e) for e in job.events]}

    @app.get("/api/jobs/{job_id}/events")
    def get_job_events(job_id: str, from_: int = Query(0, alias="from")):
        job = app.state.runner.get(job_id)
        if job is None:
            return _error(404, "unknown job")
        start = from_

        def stream():
            for event in app.state.runner.events_from(job, start):
                if event is None:
                    yield ": ping\n\n"
                else:
                    yield f"data: {json.dumps(asdict(event))}\n\n"

        return StreamingResponse(stream(), media_type="text/event-stream",
                                 headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})

    # --- the built UI ---

    if has_ui:
        dist_root = dist_dir.resolve()
        if (dist_dir / "assets").is_dir():
            app.mount("/assets", StaticFiles(directory=dist_dir / "assets"), name="assets")

        @app.get("/{full_path:path}")
        def spa(full_path: str):
            candidate = _safe_static(dist_root, full_path)
            if candidate is not None:
                return FileResponse(candidate)
            if full_path.startswith("api/"):
                # A mistyped or removed API route must fail loudly: silently handing the
                # browser an HTML document instead of JSON turns "404" into a confusing "{}"
                # after response.json() fails inside the frontend's error handling.
                return _error(404, f"no such route: /{full_path}")
            return FileResponse(dist_dir / "index.html")
    else:
        @app.get("/")
        def no_ui():
            return PlainTextResponse(NO_UI)

    return app
