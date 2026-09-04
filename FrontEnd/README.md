# StudyPlanAI — Frontend

A React + Vite single-page app that is the browser interface for StudyPlanAI, the local-first AI
study tutor. It talks to the FastAPI adapter in `demo/delivery/web/` and drives the same daily loop
as the CLI (`demo/demo.py`): build a plan, study today's lesson, answer the quiz. All domain logic —
plan generation, scheduling, lesson content — stays on the Python side; this app only renders state
and forwards user actions.

## Setup

```bash
npm install
```

## Development

```bash
npm run dev
```

This starts the Vite dev server, which proxies API calls to the Python backend — so `python demo.py
web` must already be running (from the `demo/` directory) for the app to have data to show.

## Build

```bash
npm run build
```

Produces the static SPA in `dist/`, which `python demo.py web` serves directly: run the build once
(or after any frontend change) and the Python server exposes the built app at the URL it prints,
alongside the API.

## Source map (`src/`)

- `api.js` — the only module that talks to the server; every request and the SSE progress stream go
  through it.
- `state.jsx` — the app-state context: plan, lesson and job state shared across pages.
- `pages/` — the four screens: Oggi (`/`), Nuovo piano (`/new`), Piano (`/plan`) and Lezione
  (`/day/:n`).
- `components/` — the pieces the pages are built from (progress bar, quiz, exercise, explanation,
  stage list, settings panel, job progress).
- `theme.css` — the app's look, shared by every page and component.
