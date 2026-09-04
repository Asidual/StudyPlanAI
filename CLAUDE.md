# CLAUDE.md — StudyPlanAI

Guidance for Claude Code (and any AI assistant) working in this repository.

## What this project is

StudyPlanAI is an AI tutor that builds a day-by-day study plan for a topic and delivers a daily lesson (explanation + exercises + short quiz), so a person can learn a subject within a fixed time budget. Full vision: `docs/project_description.md` and `docs/roadmap.md`.

## Current stage: DEMO

We are validating the core loop with the smallest possible surface. Do not build beyond it unless asked.

**In scope**
- CLI in `demo/demo.py` with four commands: `create`, `today`, `status`, `reset`.
- Exactly 4 setup inputs: topic, total days, minutes per day, starting level (`beginner` / `intermediate` / `advanced`).
- Two model calls: plan generation (`prompts/plan.txt`) and daily lesson (`prompts/lesson.txt`). Both return JSON only.
- Local storage as JSON in `demo/data/` (`plan.json`, `lessons/day_NN.json`).
- Local inference only: Ollama (default, `gemma4:26b`) or LM Studio, selected in `demo/config.json`.

**Out of scope for now** (see roadmap): login, Supabase, multiple sessions, notifications, web/desktop UI, quiz grading, cloud APIs.

## Conventions

- Language: **English** for code, comments, commit messages and docs. Generated lesson content follows `config.json → language` (currently Italian).
- Python 3.10+, standard library plus `requests` only. Do not add dependencies without a clear reason; if you do, update `requirements.txt`.
- Keep `demo.py` a single file until it exceeds ~400 lines; then split into `backend.py`, `storage.py`, `cli.py`.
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
2. `python demo.py create` with a short plan (3 days, 30 min, beginner) to keep generation fast.
3. `python demo.py today`, answer `y`, run `today` again → should move to day 2.
4. Check `data/plan.json` and `data/lessons/` are well-formed JSON.

There are no automated tests yet. If you add logic that is testable without a model (JSON parsing, prompt formatting, storage), add `pytest` tests under `demo/tests/` and mock `call_model`.

## When asked to extend the demo

Before writing code, state which roadmap phase the change belongs to and keep it minimal. Prefer adding a field to `plan.json` over introducing a new storage layer; prefer a new prompt file over a longer prompt.
