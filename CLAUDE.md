# CLAUDE.md — StudyPlanAI

Guidance for Claude Code (and any AI assistant) working in this repository.

## What this project is

StudyPlanAI is an AI tutor that builds a day-by-day study plan for a topic and delivers a daily lesson (explanation + exercises + short quiz), so a person can learn a subject within a fixed time budget. Full vision: `docs/project_description.md` and `roadmap.md`.

## Current stage: DEMO

We are validating the core loop with the smallest possible surface. Do not build beyond it unless asked.

**In scope**
- CLI in `demo/demo.py` (entry point) with five commands: `create`, `today`, `status`, `reset`, `web`. The code lives in `demo/core/` (pipeline, roles, prompts — pure logic), `demo/backends/` (Ollama/LM Studio model client, Tavily search client), `demo/storage/` (JSON files) and `demo/delivery/cli.py`.
- Browser interface: a React + Vite SPA in `FrontEnd/` over a FastAPI adapter in `demo/delivery/web/`
  (`python demo.py web`). It drives the same four inputs, shows build progress over SSE, delivers the
  daily lesson, grades the quiz, and can add up to 12 exercises to a day on request. Lesson text is
  markup — LaTeX between `$`, `**bold**`, `` `code` `` — rendered by `FormattedText.jsx`
  (react-markdown + KaTeX, raw HTML off, fonts bundled: no CDN). Design:
  `docs/superpowers/specs/2026-09-04-web-frontend-design.md` and
  `docs/superpowers/specs/2026-09-07-lesson-rendering-and-exercises-design.md`.
  The CLI keeps working unchanged and prints the markup as written.
- Quiz grading and per-day progress: `plan.json → progress` and `day_NN.json → answers`.
- Exactly 4 setup inputs: topic, total days, minutes per day, starting level (`beginner` / `intermediate` / `advanced`). No other inputs, no CLI flags.
- Plan creation is a deterministic Python pipeline of four roles (design: `docs/superpowers/specs/2026-09-04-multi-agent-plan-generation-design.md`): optional researcher (`prompts/research_queries.txt`, `prompts/research_distil.txt`), curriculum architect (`prompts/curriculum.txt`), scheduler (Python arithmetic + `prompts/schedule_titles.txt`), reviewer (`prompts/review.txt`, one repair round via `prompts/repair_titles.txt`). Every intermediate artifact is saved in `demo/data/plan_build/` and an interrupted `create` resumes from the last valid one.
- Daily lesson: one model call (`prompts/lesson.txt`), validated by `core.lesson.validate_lesson`.
  Extra exercises on demand: `prompts/more_exercises.txt`, `core/exercises.py`, 3 at a time, at most
  12 per day. All prompts return JSON only.
- Local storage as JSON in `demo/data/` (`plan.json`, `lessons/day_NN.json`, `plan_build/*.json`).
- Local inference only: Ollama (default, `gemma4:26b`) or LM Studio, selected in `demo/config.json`. The only network access is the optional web search, enabled solely by the `STUDYPLAN_SEARCH_API_KEY` environment variable — never put the key in `config.json`.

**Out of scope for now** (see roadmap): login, Supabase, multiple sessions, notifications, desktop UI, cloud APIs.

## Conventions

- Language: **English** for code, comments, commit messages and docs. Generated lesson content follows `config.json → language` (currently Italian).
- Python 3.10+, standard library plus `requests`, `fastapi`, `uvicorn` and (test-only) `httpx`. Do not add dependencies without a clear reason; if you do, update `requirements.txt`. `FrontEnd/` is the only Node toolchain in the repository; it now also carries `react-markdown`, `remark-math`, `rehype-katex` and `katex` for lesson rendering.
- Layout follows `roadmap.md` → "Architecture direction": `core/` has no I/O side effects (roles receive a `BuildContext` and never print or touch files directly), `backends/` talk to servers, `storage/` owns file paths, `delivery/` owns the interfaces (`cli.py` for the terminal, `web/` for the browser). Add a role's logic to `core/roles/`, its prompt to `prompts/`, its tests to `tests/`.
- Every model reply goes through a validator (`validate_<artifact>`) that normalises minor deviations with a warning and raises `ArtifactError` only on unrecoverable shape problems; `call_role` retries once on `ArtifactError`.
- Retries live in one place: `core.context.call_validated` (model call, validate, one retry on
  `ArtifactError`). `call_role` is its wrapper for pipeline roles, which also pass the `BuildContext`.
- JSON is written through a temporary file and `os.replace`, never straight into the target.
- Prompts live in `demo/prompts/*.txt` as `str.format` templates. Literal braces must be doubled (`{{ }}`). Never inline prompts in Python.
- Model output is untrusted: always parse through `extract_json()` and validate the shape (day count, required keys) before saving. Warn, don't crash, on minor deviations.
- `demo/config.json` and `demo/data/*` are git-ignored user data. Never commit them; edit `config.example.json` instead.
- Runtime data must survive a re-run: `today` reuses a saved lesson rather than regenerating it.

## Local model notes

- Target machine: AMD Ryzen AI (Strix Halo), Radeon 8050S iGPU, 48 GB unified memory, Windows.
- On this hardware Ollama must run with `OLLAMA_VULKAN=1`, otherwise it silently falls back to CPU. Verify with `ollama ps` → `GPU`.
- Prefer MoE models (`gemma4:26b`, `qwen3.5:35b-a3b`): dense 27–32B models are 5–10× slower on this iGPU.
- Keep `num_ctx` at 8192–16384; large contexts eat unified memory.
- The NPU is not usable by Ollama/LM Studio. Ignore it.

## How to test a change

1. `cd demo && python demo.py reset` (if a plan exists)
2. `python demo.py create` with a short plan (3 days, 30 min, beginner) to keep generation fast. Without `STUDYPLAN_SEARCH_API_KEY` the researcher is skipped, which is the default to test against.
3. `python demo.py today`, answer `y`, run `today` again → should move to day 2.
4. Check `data/plan.json`, `data/plan_build/*.json` and `data/lessons/` are well-formed JSON; `plan.json → days` has exactly the requested number of days.
5. Unit tests: `.venv/Scripts/python.exe -m pytest demo/tests -q` from the repo root. They mock the model and the search API; keep it that way.
6. Browser: `cd FrontEnd && npm run build`, then `cd demo && python demo.py web` and repeat steps 2–4
   from the interface. Frontend changes only need `npm run dev` with the Python server running.
   Check that the lesson renders its markup — formulas, bold key terms and lists — rather than
   showing `$`, `**` or backticks. On the exercises step, click "Genera altri esercizi" and check
   the three new exercises are still there after a reload.

Tests live under `demo/tests/` (`conftest.py` provides `FakeModel`, `FakeSearch` and `make_ctx`). Any logic that does not need a model — validators, scheduler arithmetic, prompt rendering, storage, CLI flow — must have a test.

## When asked to extend the demo

Before writing code, state which roadmap phase the change belongs to and keep it minimal. Prefer adding a field to `plan.json` over introducing a new storage layer; prefer a new prompt file over a longer prompt.
