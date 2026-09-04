# StudyPlanAI

An AI tutor that builds a day-by-day study plan for any topic and, every day, delivers the lesson, exercises and a short quiz — so you can learn a subject in a fixed amount of time.

Runs fully **locally** with an open-weight model (Ollama or LM Studio). No cloud, no API keys.

> Status: **demo** — CLI only, single user, local JSON storage.
> See [`docs/project_description.md`](docs/project_description.md) for the full vision.

## How it works

1. **Plan** — you answer 4 questions (topic, total days, minutes per day, starting level). The AI generates an ordered plan: one focused lesson per day.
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
python demo.py create     # answer the 4 questions → generates the plan
python demo.py today      # generates and shows today's lesson
python demo.py status     # shows plan progress
python demo.py reset      # deletes the current plan
```

`today` asks at the end whether you completed the lesson; if yes, the plan advances to the next day.

## Configuration (`demo/config.json`)

| Key | Description |
|---|---|
| `backend` | `"ollama"` or `"lmstudio"` |
| `model` | model name (`gemma4:26b` for Ollama, the loaded model id for LM Studio) |
| `ollama_url` / `lmstudio_url` | base URLs of the servers |
| `num_ctx` | context window (8192 is enough for the demo) |
| `think` | `false` disables the model's hidden reasoning (Ollama only): faster, and keeps the context free for the lesson |
| `temperature` | keep it low (0.3–0.5) for reliable JSON |
| `language` | language of the generated lessons |

## Roadmap

- [x] Phase 1 flow diagram (`docs/phase1_profile_setup.drawio`)
- [x] CLI demo with local model
- [ ] Automatic quiz grading and progress tracking
- [ ] Multiple concurrent sessions (topics)
- [ ] User profile + persistence on Supabase
- [ ] Daily notifications (desktop / email / Telegram)
- [ ] Web or desktop UI

## License

TBD
