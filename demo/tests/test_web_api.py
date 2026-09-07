"""Tests for delivery.web.app: every route, against a tmp data dir, with the model patched."""

import sys
import threading
import time
from pathlib import Path
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from conftest import FakeModel  # noqa: E402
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
    storage = JsonStorage(tmp_path / "data")
    # dist_dir isolated from the real repository: without it the tests would bind to
    # FrontEnd/dist and change behaviour the moment the frontend build lands there.
    app = create_app(CFG, storage, environ={}, runner=JobRunner(), dist_dir=tmp_path / "dist")
    with TestClient(app) as c:
        c.storage = storage
        c.runner = app.state.runner
        yield c


def _built_ui(tmp_path) -> Path:
    """A fake `npm run build` output: index.html plus one hashed asset."""
    dist = tmp_path / "dist"
    dist.mkdir()
    (dist / "index.html").write_text("<html>ui shell</html>", encoding="utf-8")
    assets = dist / "assets"
    assets.mkdir()
    (assets / "app.js").write_text("console.log('hi')", encoding="utf-8")
    return dist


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


def test_an_unusable_plan_file_reads_as_no_plan_everywhere(client):
    # A truncated or hand-edited plan.json: a dict, but not shaped like a plan. All three
    # routes that load the plan must agree it means "no plan yet", not a 200, a 500, or a
    # has_plan: true with a null summary.
    client.storage.save_plan({})
    assert client.get("/api/plan").status_code == 404
    assert client.post("/api/lesson/1").status_code == 404
    assert client.get("/api/state").json()["has_plan"] is False


def test_delete_plan_clears_everything(client):
    client.storage.save_plan(PLAN)
    client.storage.save_lesson(1, LESSON)
    client.storage.build_store().save("00_inputs", {"status": "in_progress"})
    assert client.delete("/api/plan").status_code == 204
    assert client.storage.load_plan() is None
    assert client.storage.load_lesson(1) is None
    assert client.storage.build_store().status() is None


def test_delete_plan_while_a_job_runs_is_409(client):
    client.storage.save_plan(PLAN)
    client.storage.save_lesson(1, LESSON)
    client.storage.build_store().save("00_inputs", {"status": "in_progress"})
    client.storage.build_store().save("03_curriculum", {"modules": []})
    release = threading.Event()
    client.runner.start("plan", lambda report: (release.wait(2), {})[-1])
    r = client.delete("/api/plan")
    assert r.status_code == 409
    assert "error" in r.json()
    # The plan and the running build's artifacts must survive a refused delete.
    assert client.storage.load_plan()["topic"] == "Algebra"
    assert client.storage.load_lesson(1) is not None
    assert client.storage.build_store().status() == "in_progress"
    assert client.storage.build_store().load("03_curriculum") == {"modules": []}
    release.set()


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
    client.storage.build_store().save("00_inputs", {"status": "in_progress"})
    client.storage.build_store().save("03_curriculum", {"modules": []})
    release = threading.Event()
    client.runner.start("plan", lambda report: (release.wait(2), {})[-1])
    r = client.post("/api/plan", json=GOOD_BODY)
    assert r.status_code == 409
    assert "error" in r.json()
    # The busy response must not have touched the running build's artifacts.
    assert client.storage.build_store().status() == "in_progress"
    assert client.storage.build_store().load("03_curriculum") == {"modules": []}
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
    model = FakeModel([LESSON])
    with patch.object(service, "LocalModelClient", lambda cfg: model):
        r = client.post("/api/lesson/1")
        assert r.status_code == 202
        wait_for(client.runner.get(r.json()["job_id"]), "done")
    assert "Today is DAY 1 of 2" in model.prompts[0]
    assert client.storage.load_lesson(1)["title"] == "T1"


def test_post_lesson_reports_a_validation_warning_as_a_warn_event(client):
    """A retried lesson must warn as a warn event, not an unlabelled stage line (jobs.classify)."""
    client.storage.save_plan(PLAN)
    model = FakeModel([{}, LESSON])  # first reply has no explanation: fails validation, retries
    with patch.object(service, "LocalModelClient", lambda cfg: model):
        r = client.post("/api/lesson/1")
        assert r.status_code == 202
        job = client.runner.get(r.json()["job_id"])
        wait_for(job, "done")
    assert any(e.type == "warn" for e in job.events), [e.text for e in job.events]


def test_post_lesson_says_when_it_already_exists(client):
    client.storage.save_plan(PLAN)
    client.storage.save_lesson(1, LESSON)
    r = client.post("/api/lesson/1")
    assert r.status_code == 200 and r.json() == {"already": True}


def test_post_lesson_rejects_a_day_outside_the_plan(client):
    client.storage.save_plan(PLAN)
    assert client.post("/api/lesson/9").status_code == 400


def test_get_lesson_rejects_a_day_below_one(client):
    r = client.get("/api/lesson/-1")
    assert r.status_code == 400 and "error" in r.json()


def test_quiz_rejects_a_day_below_one(client):
    # Assert the range message specifically: submit_quiz's own "no lesson yet" message would
    # also produce a 400 here, so this pins the range check itself, not just any 400.
    r = client.post("/api/lesson/-1/quiz", json={"answers": [1]})
    assert r.status_code == 400 and r.json() == {"error": "day must be at least 1"}


def test_quiz_scores_and_persists(client):
    client.storage.save_plan(PLAN)
    client.storage.save_lesson(1, LESSON)
    body = client.post("/api/lesson/1/quiz", json={"answers": [1]}).json()
    assert body["score"] == 1 and body["total"] == 1
    assert client.storage.load_plan()["progress"]["1"]["score"] == 1


@pytest.mark.parametrize("answers", [[], [1, 0]])
def test_quiz_rejects_an_answers_list_of_the_wrong_length(client, answers):
    client.storage.save_plan(PLAN)
    client.storage.save_lesson(1, LESSON)  # LESSON has exactly one question
    r = client.post("/api/lesson/1/quiz", json={"answers": answers})
    assert r.status_code == 400 and "error" in r.json()
    # Nothing was graded or recorded: the lesson stays unanswered.
    assert client.get("/api/lesson/1").json()["answered"] is False
    assert client.storage.load_plan().get("progress") in (None, {})


def test_complete_advances_the_day(client):
    client.storage.save_plan(PLAN)
    plan = client.post("/api/day/1/complete").json()
    assert plan["current_day"] == 2
    assert client.post("/api/day/9/complete").status_code == 400


def test_complete_rejects_an_unusable_plan_file(client):
    # {} is a dict but not shaped like a plan (see test_an_unusable_plan_file_reads_as_no_plan_everywhere).
    client.storage.save_plan({})
    r = client.post("/api/day/1/complete")
    assert r.status_code == 400 and "error" in r.json()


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


def test_job_events_rejects_a_malformed_from(client):
    job = client.runner.start("plan", lambda report: {})
    wait_for(job, "done")
    r = client.get(f"/api/jobs/{job.id}/events?from=abc")
    assert r.status_code == 400 and "error" in r.json()


def test_validation_errors_use_the_same_error_shape(client):
    r = client.post("/api/plan", json={**GOOD_BODY, "total_days": "two"})
    assert r.status_code == 400
    assert "error" in r.json() and isinstance(r.json()["error"], str)


def test_bad_day_path_param_uses_the_same_error_shape(client):
    r = client.get("/api/lesson/abc")
    assert r.status_code == 400 and "error" in r.json()


# --- the built UI ---------------------------------------------------------

def test_no_ui_page_when_dist_is_missing(client):
    r = client.get("/")
    assert r.status_code == 200 and "has not been built yet" in r.text


def test_ui_serves_index_and_assets_and_falls_back_for_client_routes(tmp_path):
    dist = _built_ui(tmp_path)
    storage = JsonStorage(tmp_path / "data")
    app = create_app(CFG, storage, environ={}, runner=JobRunner(), dist_dir=dist)
    with TestClient(app) as c:
        root = c.get("/")
        assert root.status_code == 200 and "ui shell" in root.text

        asset = c.get("/assets/app.js")
        assert asset.status_code == 200 and "console.log" in asset.text

        route = c.get("/plan/day/3")
        assert route.status_code == 200 and "ui shell" in route.text


def test_ui_returns_a_clean_404_for_an_unknown_api_route(tmp_path):
    # Without this, the SPA catch-all hands an unmatched /api/* path index.html with a 200,
    # which the frontend's response.ok check would treat as success.
    dist = _built_ui(tmp_path)
    storage = JsonStorage(tmp_path / "data")
    app = create_app(CFG, storage, environ={}, runner=JobRunner(), dist_dir=dist)
    with TestClient(app) as c:
        r = c.get("/api/nonexistent")
        assert r.status_code == 404
        assert r.json() == {"error": "no such route: /api/nonexistent"}
        assert "ui shell" not in r.text


def test_ui_blocks_path_traversal_out_of_dist(tmp_path):
    dist = _built_ui(tmp_path)
    secret = tmp_path / "secret.txt"
    secret.write_text("classified", encoding="utf-8")
    storage = JsonStorage(tmp_path / "data")
    app = create_app(CFG, storage, environ={}, runner=JobRunner(), dist_dir=dist)
    with TestClient(app) as c:
        # Dotted traversal, plain and percent-encoded (mirrors curl --path-as-is).
        for target in ("/../secret.txt", "/%2e%2e/secret.txt", "/assets/../../secret.txt"):
            r = c.get(target)
            assert "classified" not in r.text, target

        # A drive-qualified / absolute path must not be able to name a file outside dist either.
        absolute = str(secret).replace("\\", "/")
        r = c.get("/" + absolute)
        assert "classified" not in r.text


# --- more exercises --------------------------------------------------------

MORE = {"exercises": [{"question": "nuovo", "solution": "sol"}]}


def test_post_exercises_appends_to_the_lesson(client):
    client.storage.save_plan(PLAN)
    client.storage.save_lesson(1, dict(LESSON))
    model = FakeModel([MORE])
    with patch.object(service, "LocalModelClient", lambda cfg: model):
        r = client.post("/api/lesson/1/exercises")
        assert r.status_code == 202
        wait_for(client.runner.get(r.json()["job_id"]), "done")
    assert client.storage.load_lesson(1)["extra_exercises"] == MORE["exercises"]
    assert "nuovo" not in model.prompts[0]  # it was not in the day yet


def test_post_exercises_404s_without_a_lesson(client):
    client.storage.save_plan(PLAN)
    assert client.post("/api/lesson/1/exercises").status_code == 404


def test_post_exercises_400s_on_a_day_outside_the_plan(client):
    client.storage.save_plan(PLAN)
    assert client.post("/api/lesson/9/exercises").status_code == 400


def test_post_exercises_400s_when_the_day_is_full(client):
    client.storage.save_plan(PLAN)
    full = {**LESSON, "exercises": [{"question": f"q{i}", "solution": "s"}
                                    for i in range(service.MAX_EXERCISES_PER_DAY)]}
    client.storage.save_lesson(1, full)
    r = client.post("/api/lesson/1/exercises")
    assert r.status_code == 400 and "maximum" in r.json()["error"]


def test_post_exercises_409s_while_another_job_runs(client):
    client.storage.save_plan(PLAN)
    client.storage.save_lesson(1, dict(LESSON))
    release = threading.Event()
    client.runner.start("plan", lambda report: (release.wait(2), {})[-1])  # the file's own idiom
    try:
        assert client.post("/api/lesson/1/exercises").status_code == 409
    finally:
        release.set()
