# Web frontend for the StudyPlanAI demo — design

Date: 2026-09-04
Status: approved, ready for an implementation plan

## 1. Purpose

Give the author a browser interface for their own daily studying, replacing the CLI as the primary
way to use the demo. The CLI keeps working unchanged.

The interface must answer "what do I study now?" in two seconds, then make the 60–120 minutes of
study itself pleasant: readable explanation, exercises whose solutions stay hidden until asked for,
and a quiz that is actually taken rather than read.

This is a personal tool, not a showcase. The multi-role pipeline is shown only as build progress,
never as a feature to admire.

## 2. Scope

**In scope**

- A React + Vite single-page app in `FrontEnd/` at the repository root.
- A FastAPI adapter in `demo/delivery/web/` that reuses `core/`, `storage/` and `backends/` as they
  are, exactly as `delivery/cli.py` does.
- A new `web` command in `demo.py` that serves the built SPA and the API from one process.
- Quiz grading and a progress record — Phase 1 of `roadmap.md`, reached through the browser instead
  of the terminal.

**Out of scope**

- Multiple plans or sessions (Phase 2), authentication or Supabase (Phase 3), notifications
  (Phase 4), adaptation of the plan from quiz results (Phase 1, separate work).
- A pipeline inspector or any "behind the scenes" showcase area.
- Changing any prompt, any role, or any file under `core/`, `backends/` or `storage/` except the two
  additive storage fields in section 5.

## 3. Architecture

```
demo/
  core/  backends/  storage/      unchanged
  delivery/
    cli.py                        unchanged
    web/
      __init__.py
      app.py         FastAPI app and routes
      jobs.py        JobRunner: one background job at a time, event log, SSE feed
      service.py     the operations the routes call (start build, grade quiz, complete day)
      models.py      request/response shapes
FrontEnd/                         React + Vite SPA
```

`delivery/` is where interfaces live, per `roadmap.md` → Architecture direction ("delivery/: cli
(now), telegram, email, desktop notify, web api"). `FrontEnd/` sits at the repository root because
it is a separate toolchain (Node) and must not be mistaken for a Python package.

**Layering rule.** `app.py` only translates HTTP to and from `service.py`. `service.py` holds no
HTTP types. `jobs.py` knows nothing about study plans. This keeps every file small enough to hold in
one head and testable without a browser.

### 3.1 Progress streaming

`BuildContext.report` is already a callback — the CLI passes `print`. The web passes a function that
appends an event to the running job. `ctx.warn` calls `ctx.report` internally, so warnings arrive on
the same channel and are tagged by their `[warn]` prefix. **No change to `core/` is required.**

`build_plan` reports one line per stage. `jobs.py` classifies each reported line into an event:

| Prefix of the reported line | Event type |
|---|---|
| `[warn] …` | `warn` |
| `[resume] …` | `stage` with `resumed: true` |
| anything else | `stage` |

The frontend does not parse the text to drive its UI: it renders the lines as a log, and drives the
stage indicators from `GET /api/jobs/{id}` (section 4.3), which reports which artifacts exist on
disk. Artifact presence is the source of truth for progress, not log text.

### 3.2 Jobs

Both plan building and lesson generation take minutes with a local model, so neither can be a
blocking HTTP request: browsers and proxies time out. Both run as a **job**.

`JobRunner` holds at most one job (single user, single machine). A job has an id, a kind
(`plan` | `lesson`), a state (`running` | `done` | `error`), an append-only list of events, a result
and an error message. Starting a job while one is running returns `409` with the running job.

The event list is kept in memory and indexed, so `GET /api/jobs/{id}/events?from=N` can replay from
any point. This makes a page reload during a ten-minute build harmless. Job state is not persisted:
if the server dies mid-build, the existing `plan_build/` resume mechanism covers it, and
`GET /api/state` reports the interrupted build on the next visit.

## 4. API

All routes are under `/api`. All bodies are JSON. Errors use
`{"error": "<message>"}` with a 4xx/5xx status.

### 4.1 State and plan

`GET /api/state`

```json
{
  "has_plan": true,
  "plan_summary": {"topic": "deep learning", "current_day": 4, "total_days": 10,
                   "completed": 3, "streak": 2},
  "interrupted_build": {"topic": "deep learning", "total_days": 10,
                        "minutes_per_day": 120, "level": "intermediate"},
  "running_job": {"id": "…", "kind": "plan"},
  "config": {"model": "gemma4:26b", "backend": "ollama",
             "language": "Italian", "search_enabled": false}
}
```

`plan_summary`, `interrupted_build` and `running_job` are `null` when absent. `search_enabled`
reflects whether `STUDYPLAN_SEARCH_API_KEY` is set; the key itself is never returned. `streak` is
counted here rather than in the browser because it is domain arithmetic over completion dates, and
the frontend holds no domain logic.

`GET /api/plan` → the contents of `plan.json`, or `404` when there is none.

`DELETE /api/plan` → deletes plan, lessons and build artifacts (same as `reset`). `204`.

`POST /api/plan` → body `{"topic": str, "total_days": int, "minutes_per_day": int, "level": str}`.
Validation mirrors the CLI: topic longer than 2 characters, `1 <= total_days <= 60`,
`10 <= minutes_per_day <= 480`, level in `beginner|intermediate|advanced`. `language` is taken from
`config.json`, never from the request. Wipes any previous build, starts a `plan` job, returns
`202 {"job_id": "…"}`. Returns `409` if a job is already running.

`POST /api/plan/resume` → resumes the interrupted build from `00_inputs.json`. `202` with a job id,
`404` if there is nothing to resume, `409` if a job is running.

When a `plan` job finishes it saves `plan.json` and clears the lessons directory, exactly as
`cmd_create` does.

### 4.2 Lessons

`GET /api/lesson/{day}` → `404` if the lesson has not been generated yet, otherwise the lesson with
**the quiz answers removed** unless the day has already been answered:

```json
{
  "day": 3, "title": "…", "explanation": "…", "key_points": ["…"],
  "exercises": [{"question": "…", "solution": "…"}],
  "quiz": [{"question": "…", "options": ["…","…","…","…"]}],
  "answered": false
}
```

When `answered` is true the response also carries `answers`, the correct index on each question,
and `result` — the same `{score, total, corrections}` the quiz submission returns, graded here so
the browser never scores anything itself. Stripping `answer` before the quiz is submitted is what makes the quiz a quiz; the
CLI currently prints the correct option next to each question.

`POST /api/lesson/{day}` → starts a `lesson` job that generates and saves the lesson. `202` with a
job id. `409` if a job is running, `400` if the day is outside the plan, `200` with
`{"already": true}` if the lesson already exists on disk.

`POST /api/lesson/{day}/quiz` → body `{"answers": [1, 0, 2, 3]}`, one entry per quiz question;
`null` is allowed for an unanswered question. Response:

```json
{"score": 3, "total": 4,
 "corrections": [{"index": 0, "chosen": 1, "correct": 1, "ok": true}]}
```

Grading is server-side so the frontend holds no domain logic. The result is persisted (section 5).
Re-submitting overwrites the previous attempt.

`POST /api/day/{day}/complete` → records the completion date and sets `current_day` to `day + 1`
when `day` is the current day. Returns the updated plan. Idempotent: completing an already
completed day changes nothing and still returns `200`.

### 4.3 Jobs

`GET /api/jobs/{job_id}`

```json
{"id": "…", "kind": "plan", "state": "running",
 "artifacts": ["00_inputs", "01_queries", "03_curriculum"],
 "events": [{"i": 0, "type": "stage", "text": "…", "resumed": false}],
 "error": null}
```

`artifacts` lists the files present in `plan_build/`, in pipeline order — this drives the stage
indicators. It is empty for `lesson` jobs.

`GET /api/jobs/{job_id}/events?from=N` → `text/event-stream`. Replays events from index `N`, then
streams new ones as they arrive, and finally sends a `done` or `error` event and closes. A heartbeat
comment every 15 seconds keeps the connection from being dropped.

### 4.4 Static files

In production mode `app.py` mounts `FrontEnd/dist` at `/` and serves `index.html` for unknown paths
so client-side routing works. If `FrontEnd/dist` does not exist, `/` returns a plain page explaining
how to build it. During development the Vite dev server proxies `/api` to `127.0.0.1:8000`; CORS is
enabled for `http://localhost:5173` only.

## 5. Storage changes

Two additive fields. Nothing existing changes shape, so the CLI keeps working and simply ignores
them.

**`plan.json`** gains `progress`, keyed by day number as a string:

```json
"progress": {
  "3": {"completed_on": "2026-09-04", "score": 3, "total": 4}
}
```

`score` and `total` are `null` when the day was completed without taking the quiz. A day appears in
`progress` only once it has been completed or its quiz submitted.

**`data/lessons/day_NN.json`** gains `answers`: the list of chosen option indices, in question
order, or `null` for a skipped question. It lives with the lesson because it is an answer to that
lesson's questions.

Streak and completion counts are derived from `progress` at read time by
`service.plan_summary`, and returned in `GET /api/state`; nothing extra is stored.

Storage access for these fields goes through two new methods on `JsonStorage`
(`record_progress`, `save_answers`) rather than the frontend or routes reaching into the JSON, so
`storage/` stays the only module that knows the file layout.

## 6. Frontend

### 6.1 Structure

```
FrontEnd/
  package.json  vite.config.js  index.html
  src/
    main.jsx  App.jsx  state.jsx  api.js  theme.css
    pages/     Today.jsx  NewPlan.jsx  Lesson.jsx  Plan.jsx
    components/  ProgressBar.jsx  StageList.jsx  Quiz.jsx  Exercise.jsx
                 KeyPoints.jsx  SettingsPanel.jsx
```

Plain React with `react-router-dom`, no state-management library, no UI kit, no CSS framework: a
single hand-written stylesheet with CSS custom properties. `api.js` is the only module that talks to
the server. The frontend contains no domain logic — grading, progress and validation are all
server-side — so it needs no JavaScript test framework.

### 6.2 Pages

**Today** (`/`) — the default screen. With no plan, redirects to `/new`. Otherwise one card: day N
of M, the day's title and goal, the minutes budget, and a large **Start** button. Below it a
progress bar and the current streak. A past day that was completed shows a "review it" link instead
of Start; a finished plan shows a completion state and a link to start a new plan.

**New plan** (`/new`) — the four inputs in one form, with the same limits the API enforces, and the
configured model and language shown so it is clear what will run. On submit it switches to the build
view: the pipeline stages light up one at a time driven by `artifacts`, the reported lines scroll in
a log below, warnings in grey, and errors show the stage that failed with a **Resume** button. On
arrival, if `state.interrupted_build` is set, the page offers to resume before showing the form.

**Lesson** (`/day/:n`) — three sequential sections, one visible at a time, with a small stepper:

1. *Explanation* — a single column capped at about 70 characters, paragraphs split on blank lines,
   key points in a side panel that stays visible.
2. *Exercises* — one at a time; the solution is behind a "show solution" control.
3. *Quiz* — options are selectable, nothing is revealed until **Submit**; then each question shows
   the chosen and correct option and the score appears.

At the end, **Mark as completed** advances the plan. If the lesson has not been generated the page
starts a `lesson` job and shows the same progress treatment as the build.

**Plan** (`/plan`) — every day in a list with its state (done, today, upcoming), review days marked,
and the quiz score where there is one. Clicking a completed day opens its lesson read-only.

**Settings** — a panel, not a page, reachable from the header: model, backend, language, whether web
research is enabled, and a reset that calls `DELETE /api/plan` behind a confirmation.

### 6.3 Look

Comfortable reading is the whole point: system font stack, generous line height, light and dark
themes following the OS setting, and no animation beyond the stage indicators. The palette is
neutral with one accent colour used for the primary action on each screen.

## 7. Errors

- A failed model call ends the job in state `error` with the message from `PipelineError`, which
  already names the stage and how to resume. The UI shows it verbatim plus a Resume button.
- A missing or unreachable Ollama/LM Studio server surfaces the same way; `GET /api/state` does not
  probe the model, so the app always loads.
- Malformed JSON on disk: `_read_json` already returns `None`; the route answers `404` rather than
  crashing.
- The frontend shows a persistent banner when the API is unreachable and retries `GET /api/state`.

## 8. Testing

Python tests live in `demo/tests/` and follow the existing style: the model and the search client
are mocked through `conftest.py`'s `FakeModel` and `FakeSearch`, and no test reaches the network.

- `test_web_jobs.py` — JobRunner: one job at a time, event indexing and replay, terminal states.
- `test_web_service.py` — quiz grading (including skipped answers and re-submission), progress
  recording, day completion idempotence, answer stripping before submission.
- `test_web_api.py` — every route through FastAPI's `TestClient` against a temporary data directory:
  status codes, validation limits mirroring the CLI, `409` when a job is running, SSE replay.
- `test_storage.py` — extended for `record_progress` and `save_answers`.

The frontend is verified by hand against a 3-day plan, per `CLAUDE.md` → "How to test a change".

Dependencies added to `requirements.txt`: `fastapi`, `uvicorn`, and `httpx` (needed by
FastAPI's `TestClient`).

## 9. Running it

```
cd FrontEnd && npm install && npm run build     # once, and after UI changes
cd demo && python demo.py web                   # serves API + SPA, opens the browser
```

For UI work, `python demo.py web` in one terminal and `npm run dev` in another; Vite proxies `/api`.

## 10. How this gets built

Implementation is delegated to Claude Code subagents running Sonnet, supervised by Opus:

- **api-implementer** — `demo/delivery/web/`, the storage additions, the `web` command and all Python
  tests. Works test-first.
- **ui-designer** — the stylesheet, the component inventory and the page layouts, against the frozen
  API contract in section 4.
- **frontend-implementer** — the React pages and `api.js`.

The API contract is written before any code and does not change without the supervisor's approval;
this is what lets the API and the UI be built in parallel. The supervisor reviews every hand-off,
runs the test suite, and is the only one who commits.
