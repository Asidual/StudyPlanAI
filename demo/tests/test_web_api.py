"""Tests for delivery.web.app: every route, against a tmp data dir, with the model patched."""

import sys
import threading
import time
from pathlib import Path
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import delivery.web.service as service  # noqa: E402
from delivery.web.app import create_app  # noqa: E402
from delivery.web.jobs import JobRunner  # noqa: E402
from storage.json_store import JsonStorage  # noqa: E402

CFG = {"backend": "ollama", "model": "test-model", "language": "Italian", "num_ctx": 8192}
PLAN = {
    "topic": "Algebra", "total_days": 2, "minutes_per_day": 30, "level": "beginner",
    "language": "Italian", "model": "test-model", "created": "2026-09-01", "current_day": 1,
    "summary": "s", "days": [{"day": 1, "title": "T1", "goal": "g", "prerequisites": "none"},
                             {"day": 2, "title": "T2", "goal": "g", "prerequisites": "Day 1"}],
}
LESSON = {"day": 1, "title": "T1", "explanation": "Testo", "key_points": [],
          "exercises": [], "quiz": [{"question": "Q", "options": ["a", "b"], "answer": 1}]}
GOOD_BODY = {"topic": "Algebra", "total_days": 2, "minutes_per_day": 30, "level": "beginner"}


@pytest.fixture
def client(tmp_path):
    storage = JsonStorage(tmp_path)
    app = create_app(CFG, storage, environ={}, runner=JobRunner())
    with TestClient(app) as c:
        c.storage = storage
        c.runner = app.state.runner
        yield c


def wait_for(job, state, timeout=3.0):
    limit = threading.Event()
    timer = threading.Timer(timeout, limit.set)
    timer.start()
    try:
        while job.state != state:
            if limit.is_set():
                raise AssertionError(f"job stayed in {job.state}")
            time.sleep(0.005)
    finally:
        timer.cancel()


def test_state_without_a_plan(client):
    body = client.get("/api/state").json()
    assert body["has_plan"] is False and body["config"]["model"] == "test-model"


def test_plan_is_404_until_there_is_one(client):
    assert client.get("/api/plan").status_code == 404
    client.storage.save_plan(PLAN)
    assert client.get("/api/plan").json()["topic"] == "Algebra"


def test_delete_plan_clears_everything(client):
    client.storage.save_plan(PLAN)
    client.storage.save_lesson(1, LESSON)
    client.storage.build_store().save("00_inputs", {"status": "in_progress"})
    assert client.delete("/api/plan").status_code == 204
    assert client.storage.load_plan() is None
    assert client.storage.load_lesson(1) is None
    assert client.storage.build_store().status() is None


@pytest.mark.parametrize("bad", [
    {**GOOD_BODY, "topic": "x"}, {**GOOD_BODY, "total_days": 0},
    {**GOOD_BODY, "minutes_per_day": 1}, {**GOOD_BODY, "level": "expert"}])
def test_post_plan_rejects_bad_input(client, bad):
    r = client.post("/api/plan", json=bad)
    assert r.status_code == 400 and "error" in r.json()


def test_post_plan_starts_a_job_that_saves_the_plan(client):
    with patch.object(service, "build_plan", return_value=PLAN) as bp:
        r = client.post("/api/plan", json=GOOD_BODY)
        assert r.status_code == 202
        job = client.runner.get(r.json()["job_id"])
        wait_for(job, "done")
    bp.assert_called_once()
    assert client.storage.load_plan()["topic"] == "Algebra"


def test_post_plan_while_a_job_runs_is_409(client):
    release = threading.Event()
    client.runner.start("plan", lambda report: (release.wait(2), {})[-1])
    assert client.post("/api/plan", json=GOOD_BODY).status_code == 409
    release.set()


def test_resume_needs_an_interrupted_build(client):
    assert client.post("/api/plan/resume").status_code == 404
    client.storage.build_store().save("00_inputs", {
        "topic": "Algebra", "total_days": 2, "minutes_per_day": 30,
        "level": "beginner", "language": "Italian", "status": "in_progress"})
    with patch.object(service, "build_plan", return_value=PLAN):
        r = client.post("/api/plan/resume")
        assert r.status_code == 202
        wait_for(client.runner.get(r.json()["job_id"]), "done")


def test_get_lesson_hides_the_answer_then_shows_it(client):
    client.storage.save_plan(PLAN)
    assert client.get("/api/lesson/1").status_code == 404
    client.storage.save_lesson(1, LESSON)
    body = client.get("/api/lesson/1").json()
    assert body["answered"] is False and "answer" not in body["quiz"][0]
    client.post("/api/lesson/1/quiz", json={"answers": [1]})
    body = client.get("/api/lesson/1").json()
    assert body["answered"] is True and body["quiz"][0]["answer"] == 1
    assert body["result"]["score"] == 1


def test_post_lesson_generates_and_saves_it(client):
    client.storage.save_plan(PLAN)
    with patch.object(service, "call_model", return_value=LESSON) as cm:
        r = client.post("/api/lesson/1")
        assert r.status_code == 202
        wait_for(client.runner.get(r.json()["job_id"]), "done")
    assert "Today is DAY 1 of 2" in cm.call_args.args[1]
    assert client.storage.load_lesson(1)["title"] == "T1"


def test_post_lesson_says_when_it_already_exists(client):
    client.storage.save_plan(PLAN)
    client.storage.save_lesson(1, LESSON)
    r = client.post("/api/lesson/1")
    assert r.status_code == 200 and r.json() == {"already": True}


def test_post_lesson_rejects_a_day_outside_the_plan(client):
    client.storage.save_plan(PLAN)
    assert client.post("/api/lesson/9").status_code == 400


def test_quiz_scores_and_persists(client):
    client.storage.save_plan(PLAN)
    client.storage.save_lesson(1, LESSON)
    body = client.post("/api/lesson/1/quiz", json={"answers": [1]}).json()
    assert body["score"] == 1 and body["total"] == 1
    assert client.storage.load_plan()["progress"]["1"]["score"] == 1


def test_complete_advances_the_day(client):
    client.storage.save_plan(PLAN)
    plan = client.post("/api/day/1/complete").json()
    assert plan["current_day"] == 2
    assert client.post("/api/day/9/complete").status_code == 400


def test_job_snapshot_lists_the_artifacts_on_disk(client):
    client.storage.build_store().save("00_inputs", {"status": "in_progress"})
    client.storage.build_store().save("03_curriculum", {"modules": []})
    release = threading.Event()
    job = client.runner.start("plan", lambda report: (report("hello"), release.wait(2), {})[-1])
    deadline = time.monotonic() + 3
    while not job.events and time.monotonic() < deadline:
        time.sleep(0.005)
    body = client.get(f"/api/jobs/{job.id}").json()
    assert body["state"] == "running" and body["kind"] == "plan"
    assert body["artifacts"] == ["00_inputs", "03_curriculum"]
    assert body["events"][0]["text"] == "hello"
    release.set()
    wait_for(job, "done")
    assert client.get("/api/jobs/nope").status_code == 404


def test_job_events_stream_replays_and_ends(client):
    job = client.runner.start("plan", lambda report: (report("a"), report("b"), {})[-1])
    wait_for(job, "done")
    with client.stream("GET", f"/api/jobs/{job.id}/events?from=1") as r:
        assert r.status_code == 200
        text = "".join(r.iter_text())
    assert '"text":"b"' in text.replace(" ", "")
    assert '"type":"done"' in text.replace(" ", "")
    assert '"text":"a"' not in text.replace(" ", "")
