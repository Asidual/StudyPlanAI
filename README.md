# StudyPlanAI

An AI tutor that builds a day-by-day study plan for any topic and, every day, delivers the lesson, exercises and a short quiz — so you can learn a subject in a fixed amount of time.

Runs fully **locally** with an open-weight model (Ollama or LM Studio). No cloud is required; an optional web-search key lets the plan builder ground the curriculum in current sources.

> Status: **demo** — CLI and browser interface, single user, local JSON storage.
> See [`docs/project_description.md`](docs/project_description.md) for the full vision.

## How it works

1. **Plan** — you answer 4 questions (topic, total days, minutes per day, starting level). A pipeline of four roles builds the plan: an optional *researcher* (web search, only if `STUDYPLAN_SEARCH_API_KEY` is set), a *curriculum architect* (modules and learning outcomes), a *scheduler* (Python distributes the modules over exactly N days and adds review days; the model only writes the titles) and a *reviewer* (checks for forward references and duplicates; one repair round). Every intermediate result is saved in `demo/data/plan_build/`, so an interrupted build resumes instead of starting over.
2. **Daily lesson** — each day the AI writes the explanation, a few exercises and a mini quiz for that day's topic, based on the plan and your level.

Everything is stored in `demo/data/` as JSON.

## Requirements

- Python 3.10+
- One local inference engine, running on the GPU:
  - **Ollama** (default) — on AMD iGPUs (Ryzen AI / Strix Halo) set the Vulkan backend:
    ```powershell
    [Environment]::SetEnvironmentVariable("OLLAMA_VULKAN", "1", "User")
    ollama pull gemma4:26b
    ```
    Check with `ollama ps` that the model runs on **GPU**, not CPU.
  - **LM Studio** (fallback) — load a model, start the local server (default `http://localhost:1234`), select the *Vulkan* runtime on AMD.

## Setup

```bash
git clone https://github.com/<you>/StudyPlanAI.git
cd StudyPlanAI
python -m venv .venv
# Windows: .venv\Scripts\activate   |   Linux/macOS: source .venv/bin/activate
pip install -r requirements.txt
cp demo/config.example.json demo/config.json   # edit if needed
```

## Usage

```bash
cd demo
python demo.py create     # answer the 4 questions → builds the plan (resumable)
python demo.py today      # generates and shows today's lesson
python demo.py status     # shows plan progress
python demo.py reset      # deletes the current plan
```

`today` asks at the end whether you completed the lesson; if yes, the plan advances to the next day.

## Browser interface

The same loop is also available in the browser: a React + Vite single-page app in `FrontEnd/` talking
to a FastAPI adapter in `demo/delivery/web/`. It drives the same four setup inputs, streams build and
lesson progress live, and grades the quiz — the CLI and the browser read and write the same files in
`demo/data/`, so you can freely switch between them.

```bash
cd FrontEnd && npm run build   # build the SPA once (or `npm run dev` while iterating on it)
cd demo && python demo.py web  # serve the SPA and the API, then open the printed URL
```

## Configuration (`demo/config.json`)

| Key | Description |
|---|---|
| `backend` | `"ollama"` or `"lmstudio"` |
| `model` | model name (`gemma4:26b` for Ollama, the loaded model id for LM Studio) |
| `ollama_url` / `lmstudio_url` | base URLs of the servers |
| `num_ctx` | context window (8192 is enough for the demo) |
| `num_ctx_curriculum` | context window for the curriculum step (16384: the web notes compete with the output for context) |
| `search` | `provider` (`tavily`), `max_results_per_query`, `timeout_seconds`. The API key is **not** here: set the environment variable `STUDYPLAN_SEARCH_API_KEY`; without it the researcher step is skipped and the plan is built fully locally. |
| `think` | `false` disables the model's hidden reasoning (Ollama only): faster, and keeps the context free for the lesson |
| `temperature` | keep it low (0.3–0.5) for reliable JSON |
| `language` | language of the generated lessons |

## Optional web research

Set `STUDYPLAN_SEARCH_API_KEY` to a [Tavily](https://tavily.com) API key to let the plan builder search the web for sub-topics, terminology and resources before designing the curriculum. Fetched text is treated as untrusted data (capped, sanitised and framed as notes, never as instructions). Without the variable nothing contacts the network.

```powershell
$env:STUDYPLAN_SEARCH_API_KEY = "tvly-..."   # current shell only
```

## Roadmap

- [x] Phase 1 flow diagram (`docs/phase1_profile_setup.drawio`)
- [x] CLI demo with local model
- [x] Automatic quiz grading and progress tracking (browser interface)
- [x] First web UI (`FrontEnd/` + `demo/delivery/web/`)
- [ ] Multiple concurrent sessions (topics)
- [ ] User profile + persistence on Supabase
- [ ] Daily notifications (desktop / email / Telegram)
- [ ] Desktop UI

## License

TBD
