# StudyPlanAI — Roadmap and global vision

This document describes where the project is going, phase by phase. Each phase has a clear exit criterion so we know when to move on. Phases are sequential by default; later ones can be reordered once the demo has been used for real.

## Vision

A personal AI tutor that turns "I want to learn X in N days, M minutes a day" into a concrete daily program, keeps the learner accountable with a daily notification, adapts to how they actually perform, and lets them run several topics in parallel. Local-first: the AI runs on the user's own hardware whenever possible; the cloud is used only for sync and notifications.

## Guiding principles

1. **The daily loop is the product.** Plan → lesson → quiz → next day. Everything else (UI, sync, notifications) exists to make that loop happen every day.
2. **Minimum inputs, maximum adaptation.** Ask little at setup; learn from quiz results and completion behaviour instead.
3. **Local AI first.** Open-weight models on the user's machine. Cloud models only as an optional fallback.
4. **Ship small.** Each phase must be usable on its own.

## Phases

### Phase 0 — Demo (current)

Validate the core loop with a CLI and a local model.

- 4 inputs, plan generation, daily lesson with exercises and quiz, JSON storage.
- **Exit criterion:** one full plan (≥ 7 days) completed for real by the author, prompts tuned so that plan length and JSON shape are reliable with `gemma4:26b`.

### Phase 1 — Solid single-user core

Make the loop trustworthy before adding surface area.

- Interactive quiz: user answers, score is computed and saved per day. **Done**, delivered through the
  browser interface (`demo/delivery/web/`) rather than the CLI, which stays read-only for quizzes.
- Progress model: completion dates, quiz scores, streak. **Done** (`plan.json → progress`,
  `day_NN.json → answers`), also via the browser.
- Prompt schema validation (hand-written validators per artifact; pydantic deferred) and a retry when the model returns malformed JSON. **Done** for plan generation (multi-role pipeline, see `docs/superpowers/specs/2026-09-04-multi-agent-plan-generation-design.md`).
- Basic **adaptation**: if a quiz score is low, the next lesson starts with a short recap of the weak points; if consistently high, the plan can be compressed.
- Unit tests for parsing, storage and prompt formatting (model mocked). **Done**.
- **Exit criterion:** the CLI can be used daily for a month without manual JSON edits.

### Phase 2 — Multiple sessions and full setup

Move from "one plan" to "a learner with several plans".

- Sessions: one directory/record per topic, `create` asks which session, `today` runs for each active session.
- Re-introduce the full setup from the original design: first name, last name, education level (profile, asked once) alongside topic, hours/day, days, self-assessed knowledge (per session).
- Session states: active, paused, completed.
- **Exit criterion:** two topics studied in parallel for two weeks.

### Phase 3 — Persistence and identity (Supabase)

Prepare for multi-device and for a UI.

- Supabase Auth (email / OAuth).
- Tables: `profiles`, `sessions`, `plans`, `daily_lessons`, `quiz_results`. Local JSON becomes a cache; Supabase is the source of truth.
- Row-level security so each user sees only their data.
- Optional: run generation on a home server and sync results; the client only reads.
- **Exit criterion:** same account, same progress from two machines.

### Phase 4 — Daily notifications

Close the accountability loop.

- Channels: desktop notification (Windows), e-mail, Telegram bot. User picks one or more per session and a preferred time.
- Scheduler: a small worker (cron / Supabase Edge Function / Windows Task Scheduler) that, at the chosen time, pre-generates the lesson and sends "Day N: <title> is ready".
- Telegram bot can also deliver the lesson and collect quiz answers directly in chat.
- **Exit criterion:** lessons arrive every day without the user opening the app.

### Phase 5 — User interface

Decide app vs website only now, with real usage data.

- A first web UI already exists as part of the demo: a React + Vite SPA in `FrontEnd/` over a FastAPI
  adapter in `demo/delivery/web/` (`python demo.py web`), covering the daily loop for a single local
  session (Oggi, Nuovo piano, Piano, Lezione). This is not the phase's exit criterion — sessions,
  onboarding for a non-technical user, and the app-vs-website decision below are still open.
- Screens: onboarding (Phase 1 flow diagram), dashboard of sessions, today's lesson with inline quiz, progress/history.
- **Exit criterion:** a non-technical user can complete onboarding and a first lesson unaided.

### Phase 6 — Smarter tutoring

Once the loop runs daily for real users.

- Retrieval over the user's own material (PDFs, notes) to ground lessons.
- Spaced-repetition review days generated from past quiz mistakes.
- Model routing: fast MoE model for daily lessons, stronger/slower model (or cloud, opt-in) for plan generation and re-planning.
- Grounding of plan generation on web sources: an opt-in researcher role exists since Phase 1 (`STUDYPLAN_SEARCH_API_KEY`); extend it with page fetching and the user's own material.
- Analytics: time to completion, drop-off day, topics with lowest scores.
- **Exit criterion:** measurable improvement in quiz scores vs. Phase 1 baseline.

## Architecture direction

```
core/            plan & lesson generation, storage abstraction, adaptation logic (pure Python, no I/O side effects)
backends/        ollama, lmstudio, (later) openai-compatible cloud
storage/         json (demo)  →  supabase (Phase 3)
delivery/        cli (now), telegram, email, desktop notify, web api
ui/              web / desktop (Phase 5)
```

The demo was split along these lines (under `demo/`) at the start of Phase 1; moving the packages to the repo root is a mechanical follow-up. The prompts stay as versioned text files; every prompt change should be tested against the same 3–day sample plan.

## Open decisions

| Decision | When | Notes |
|---|---|---|
| App vs website | Phase 5 | Depends on whether generation stays on the user's PC (favours desktop) or moves to a server (favours web). |
| Where the model runs for notifications | Phase 4 | Pre-generation needs a machine that is on at the scheduled time. |
| Cloud model fallback | Phase 6 | Opt-in only; local remains the default. |
| License | Before going public | TBD. |
