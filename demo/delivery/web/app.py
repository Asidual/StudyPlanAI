"""FastAPI routes. They translate HTTP to service.py and back, and nothing else."""

import json
import os
from dataclasses import asdict
from pathlib import Path
from typing import Mapping

from fastapi import FastAPI, Request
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


def create_app(cfg: dict, storage, environ: Mapping | None = None,
               runner: JobRunner | None = None, dist_dir: Path | None = None) -> FastAPI:
    environ = os.environ if environ is None else environ
    dist_dir = DIST_DIR if dist_dir is None else dist_dir
    app = FastAPI(title="StudyPlanAI")
    app.state.runner = runner or JobRunner()
    app.add_middleware(CORSMiddleware, allow_origins=[DEV_ORIGIN], allow_methods=["*"],
                       allow_headers=["*"])

    def plan_or_error():
        plan = storage.load_plan()
        return plan, (None if plan else _error(404, "no plan yet"))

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
        storage.build_store().wipe()
        return _start("plan", service.build_plan_job(cfg, storage, environ, inputs))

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

    @app.post("/api/lesson/{day}/quiz")
    def post_quiz(day: int, body: QuizRequest):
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
    def get_job_events(job_id: str, request: Request):
        job = app.state.runner.get(job_id)
        if job is None:
            return _error(404, "unknown job")
        start = int(request.query_params.get("from", 0))

        def stream():
            for event in app.state.runner.events_from(job, start):
                if event is None:
                    yield ": ping\n\n"
                else:
                    yield f"data: {json.dumps(asdict(event))}\n\n"

        return StreamingResponse(stream(), media_type="text/event-stream",
                                 headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})

    # --- the built UI ---

    if (dist_dir / "index.html").exists():
        if (dist_dir / "assets").is_dir():
            app.mount("/assets", StaticFiles(directory=dist_dir / "assets"), name="assets")

        @app.get("/{full_path:path}")
        def spa(full_path: str):
            candidate = dist_dir / full_path
            if full_path and candidate.is_file():
                return FileResponse(candidate)
            return FileResponse(dist_dir / "index.html")
    else:
        @app.get("/")
        def no_ui():
            return PlainTextResponse(NO_UI)

    return app
