# StudyPlanAI — Project description

## Purpose

StudyPlanAI helps a person learn a specific topic (e.g. *Machine Learning algorithms*) within a fixed time budget, through daily study programs generated and delivered by an AI. It can be an app or a website — the platform is not decided yet.

## Two phases

### Phase 1 — Plan preparation (profile + session setup)

The user answers a set of questions. These answers define the AI's initial knowledge about the learner and are stored in Supabase.

**Profile data** (asked once):
- First and last name
- Education level

**Session data** (asked for every new topic):
- Topic to study
- Hours to dedicate per day
- Total number of days
- Current knowledge of the topic (self-assessment)

From these inputs the AI generates a complete study plan (one lesson per day) and stores it.

A user can have **multiple sessions** on different topics at the same time.

Flow diagram: [`phase1_profile_setup.drawio`](phase1_profile_setup.drawio).

### Phase 2 — Daily program

Every day, for each active session, the app:
1. tells the user what today's topic is,
2. provides explanations,
3. provides exercises,
4. ends with a small test.

The user receives a **daily notification** on PC, e-mail or Telegram.

## Data model (draft)

| Table | Main fields |
|---|---|
| `profiles` | id, user_id, first_name, last_name, education_level |
| `sessions` | id, user_id, topic, hours_per_day, total_days, initial_knowledge, notification_channel, status |
| `plans` | id, session_id, generated_by_ai, start_date, end_date |
| `daily_lessons` | id, plan_id, day_number, topic, explanation, exercises, test, completed |

## Demo scope (current)

To validate the idea with minimal effort, the demo strips the setup down to the four inputs that actually change the AI output:

1. Topic (free text)
2. Total days (integer)
3. Minutes per day (integer)
4. Starting level (`beginner` / `intermediate` / `advanced`)

No login, no Supabase, no notifications: a Python CLI with a local model and JSON files. Name, surname and education level are deferred to the full version.

## AI

The AI runs **locally** (Ollama or LM Studio) with an open-weight model. Two calls:

- **Plan generation** (once): inputs → JSON list of days (`day`, `title`, `goal`, `prerequisites`).
- **Daily lesson** (every day): plan + day number → JSON with `explanation`, `exercises[]`, `quiz[]`.

Reference hardware: AMD Ryzen AI (Strix Halo) with Radeon 8050S iGPU and 48 GB unified memory. Recommended model: `gemma4:26b` (MoE, fast on this GPU). Alternative for higher-quality plan generation: `qwen3.6:27b` (dense, slower).
