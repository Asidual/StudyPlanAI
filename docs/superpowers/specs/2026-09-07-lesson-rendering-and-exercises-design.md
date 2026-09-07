# Lesson rendering, extra exercises and a design pass — design

Date: 2026-09-07
Status: approved, ready for an implementation plan

## 1. Purpose

A lesson is the thing the author reads for an hour a day. Three of its problems are now visible in
real use, on a real plan:

1. **Formulas are printed as source.** The model writes LaTeX on its own initiative — the Algebra
   Lineare plan on disk has `$\mathbb{R}^n$` in the day 1 title and `$\sqrt{x^2 + y^2}$` in the
   explanation — and the interface prints the dollars and the backslashes verbatim.
2. **Nothing is emphasised.** A wall of even-weight prose gives the reader no anchor on the terms
   that matter.
3. **Three exercises are all there is.** When they are not enough, the only way to get more is to
   delete the plan.

A fourth problem is aesthetic: the interface was styled once, quickly, and has never been looked at
by a designer.

This design fixes all four, and folds in the two robustness gaps from the 2026-09-07 review that
this work touches anyway (section 6).

## 2. Scope

**In scope**

- Rendering the model's markup in the browser: LaTeX maths, bold, inline code, lists.
- Teaching the lesson prompt to produce that markup deliberately instead of by accident, and
  teaching the title prompts *not* to.
- A "generate more exercises" button, its prompt, its job, its route and its storage.
- A validator for the lesson and for the extra exercises, on the same pattern the plan roles use.
- Atomic JSON writes.
- A design pass over the four screens and `theme.css`, run by the `ui-designer` agent.

**Out of scope**

- The CLI's own output. It keeps printing the raw text, including `$...$`, and stays read-only for
  quizzes. It does pick up the lesson validator of section 6.1, because that belongs to generating a
  lesson rather than to displaying one, and leaving it out would recreate the very split this
  project already has one of (`cmd_today` writing progress the web service owns).
- The four setup inputs, the plan pipeline, the roles, the shape of `plan.json`.
- Navigation, routes and component structure: the design pass restyles the screens, it does not
  rearrange them.
- Any test infrastructure for the frontend. There is none today and this work does not add one.
- Everything the roadmap defers: sessions, login, Supabase, notifications, plan adaptation.

## 3. Rendering

### 3.1 The vocabulary

One small markup vocabulary, produced by the prompt and understood by the browser:

| Markup | Meaning | Rendered as |
|---|---|---|
| `$...$` | inline maths | KaTeX, inline |
| `$$...$$` | display maths | KaTeX, own line |
| `**...**` | a key term, at first occurrence | `<strong>` |
| `` `...` `` | code, identifiers, literal symbols | `<code>` |
| `- ` / `1. ` at line start | list item | `<ul>` / `<ol>` |
| blank line | paragraph break | `<p>` |

Headings stay forbidden. The lesson has one title and the screen supplies it.

### 3.2 The component

`FrontEnd/src/components/FormattedText.jsx` is the only place that knows about markup:

```jsx
<FormattedText>{lesson.explanation}</FormattedText>   // block: paragraphs, lists
<FormattedText inline>{q.question}</FormattedText>     // inline: no wrapping <p>
```

It wraps `react-markdown` with `remark-math` and `rehype-katex`. Raw HTML stays off — that is
`react-markdown`'s default and the reason it is safe to point at an untrusted model's output; no
`rehype-raw`, ever. `rehype-katex` runs with `throwOnError: false`, so a malformed formula renders
in red where it stands instead of taking the page down with it. Heading nodes are mapped to
paragraphs, so a stray `#` cannot inject a level into the document outline.

`inline` maps the `p` node to a fragment, for the places where a paragraph would break the layout:
titles, quiz options, legends.

### 3.3 Where it is used

Every place a model-written string reaches the screen:

- `pages/Lesson.jsx` — the `<h1>` title (inline).
- `components/Explanation.jsx` — the explanation (block) and each key point (inline).
- `components/Exercise.jsx` — question and solution (block).
- `components/Quiz.jsx` — each question (inline) and each option (inline).
- `pages/Plan.jsx` — the plan summary (block) and each day title (inline).
- `pages/Today.jsx` — the day title and its goal (inline).

### 3.4 What it replaces

`service.explanation_paragraphs` and the `paragraphs` field it puts in `GET /api/lesson/{day}` are
deleted, together with the duplicate splitter inside `Explanation.jsx`. A markdown renderer splits
paragraphs by definition, and it renders a list as a list — which is what the current splitter
cannot do: a bullet list separated by single newlines inside one blank-line-delimited block is
passed through untouched and then collapsed into a run-on line by HTML.

`explanation` on disk is not rewritten. Lessons already saved keep their exact text and simply start
rendering; a lesson saved before `extra_exercises` existed reads as having none.

The KaTeX stylesheet is imported in `main.jsx` and its fonts are bundled by Vite. Nothing is fetched
from a CDN: the app stays usable with no network, which is the whole point of a local-first tool.

### 3.5 Dependencies

Four, all in `FrontEnd/package.json`, none in `demo/`:

```
react-markdown ^9    remark-math ^6    rehype-katex ^7    katex ^0.16
```

`requirements.txt` is untouched.

## 4. Prompts

### 4.1 `prompts/lesson.txt`

The current rule — "Use plain text; you may use simple numbered or bulleted lists and inline code,
but no markdown headers" — becomes the explicit vocabulary of section 3.1:

- maths, every symbol and formula, in LaTeX between `$...$`, or `$$...$$` when it deserves its own
  line;
- `**bold**` on the three to six key terms of the day, at their first occurrence only;
- backticks for code, identifiers and literal character sequences;
- lists with one item per line;
- no headings.

The same rules apply to the exercises, their solutions, and the quiz questions and options, because
all of them now go through the renderer.

### 4.2 `prompts/schedule_titles.txt` and `prompts/repair_titles.txt`

The opposite instruction: day titles are plain text. A title reaches the terminal through
`demo.py status`, and a title is not a place for a formula. Unicode symbols (`ℝⁿ`, `√`, `≤`) are
allowed where the subject genuinely needs one.

This does not repair the plan already on disk, which has `$\mathbb{R}^n$` in day 1's title. That one
is covered by rendering titles through `FormattedText`; the prompt rule stops it happening again.

## 5. Extra exercises

### 5.1 Storage

`day_NN.json` gains one additive key:

```json
{
  "day": 1,
  "title": "...",
  "explanation": "...",
  "exercises":       [ { "question": "...", "solution": "..." } ],
  "extra_exercises": [ { "question": "...", "solution": "..." } ],
  "answers": [1, 2, 2, 0]
}
```

`JsonStorage.append_exercises(day, items) -> dict | None` appends to `extra_exercises`, creating it
when absent, and returns the saved lesson (`None` when the file is gone, matching `save_answers`).

`MAX_EXERCISES_PER_DAY = 12` counts originals and extras together. Twelve exercises is more than an
hour of work; past that the button has stopped being a study aid.

### 5.2 The prompt

`prompts/more_exercises.txt` receives the topic, level, language, the day's title and goal, and the
questions already present — originals and extras both — under a heading that tells the model not to
repeat them. It asks for exactly three exercises of increasing difficulty and returns JSON only:

```json
{ "exercises": [ { "question": "string", "solution": "string" } ] }
```

### 5.3 The role

`core/exercises.py`, pure, no I/O:

- `build_more_exercises_prompt(plan, day, lesson) -> str`
- `validate_exercises(reply, existing_questions, limit, warn) -> list[dict]`

`validate_exercises` keeps items with a non-empty question and a non-empty solution, drops anything
else with a warning, drops a question that repeats an existing one (compared casefolded with
whitespace collapsed), and raises `ArtifactError` when nothing usable is left — which buys the one
retry. It returns at most `limit` items. The caller passes `min(3, MAX_EXERCISES_PER_DAY - current)`,
so a day already holding ten exercises gets two rather than three: the cap is enforced in one place,
by the same call that does the validating.

### 5.4 The route

```
POST /api/lesson/{day}/exercises
  202 { "job_id": "..." }
  400 day out of range | day N already has the maximum of 12 exercises
  404 day N has no lesson yet
  409 a <kind> job is already running
```

It goes through the same `JobRunner` as everything else, so it cannot run beside a plan build or a
lesson generation. `service.build_exercises_job(cfg, storage, day)` reads the lesson, builds the
prompt, calls the model, validates, appends, and returns the appended items.

`service.public_lesson` gains `extra_exercises` (a list, empty when absent) and
`exercises_full` (a boolean, true when the cap is reached), and loses `paragraphs`.

### 5.5 The screen

The Esercizi step numbers originals and extras in one continuous sequence, with no visual
distinction — an exercise is an exercise. Under them, a button; while the job runs, the same
`JobProgress` the rest of the app uses; when `exercises_full` is true, no button. On success the
page re-fetches the lesson rather than splicing the response into local state, so what is on screen
is what is on disk.

## 6. Two fixes this work pulls in

Both come from the 2026-09-07 review, and both are included because this work touches exactly the
code they concern — not to widen the scope.

### 6.1 A validator for the lesson

The lesson is the only model reply in the project that reaches disk unvalidated, against the
project's own convention. `core/lesson.py` gains:

- `validate_lesson(reply, expected_day, warn) -> dict`

Unrecoverable (raises `ArtifactError`, which buys one retry): no explanation, or neither exercises
nor quiz.

Normalised with a warning: a wrong or missing `day`; a missing title; malformed exercises, dropped
individually; a quiz question whose `answer` is not an integer in range, dropped; a quiz question
with fewer than two distinct options after stripping, dropped — the case observed on 2026-09-07,
where two options differed only by a trailing space and were identical on screen.

The retry lives in a new `core/context.call_validated(model, prompt, validator, warn, num_ctx=None)`,
which is the body of today's `call_role` with the `BuildContext` taken out; `call_role` becomes a
thin wrapper over it. One retry implementation, two callers, no behaviour change for the plan
pipeline. `validate_exercises` uses the same helper.

Validation applies wherever a lesson is generated, which means both `service.build_lesson_job` and
the CLI's `cmd_today`. Lessons already on disk are never re-validated, and `public_lesson` keeps
tolerating missing keys.

### 6.2 Atomic JSON writes

`storage.json_store._write_json` writes into a temporary file in the destination directory and
`os.replace`s it over the target. Today it truncates the real file and writes into it, so an
interrupt at that moment leaves a half-written `plan.json` that `usable_plan()` correctly reads as
"no plan at all" — the interface then offers to create a new one and the history is gone. A button
that rewrites `day_NN.json` repeatedly makes that window something a user will actually hit.

One function, every caller benefits.

## 7. The design pass

Run by the `ui-designer` agent over `FrontEnd/src/theme.css` and the four screens, **after** the
rendering work has landed, so it designs against the real markup: `<strong>`, `<code>`, `<ul>`,
KaTeX spans, the exercise list and its button.

Brief: the stylesheet's stated intent stands — calm and readable, a tool for one to two hours of
daily study, not a product page. Typography, hierarchy, spacing and states across Oggi, Piano, Nuovo
piano and Lezione. Light and dark both, as now. Navigation, routes and component structure are
fixed points.

## 8. Testing

Python, model mocked, as the other 432:

- `validate_lesson`: each unrecoverable case raises; each normalised case warns and yields the
  expected shape; the duplicate-option question is dropped; an out-of-range answer is dropped.
- `validate_exercises`: duplicates rejected, malformed dropped, empty raises, cap respected.
- `call_validated`: retries once, then propagates.
- `append_exercises`: creates the key, appends to it, returns `None` when the lesson is gone.
- `_write_json`: the target is intact and parseable after a write, and an existing file is not
  destroyed when the write fails partway.
- The route: 202 and a job id; 404 without a lesson; 400 at the cap and out of range; 409 while a
  job runs; `public_lesson` carries `extra_exercises` and `exercises_full` and no longer carries
  `paragraphs`.
- The removed `explanation_paragraphs` tests go with it.

Frontend: `npm run build`, then by hand against the Algebra Lineare plan on disk — formulas render,
key terms are bold, lists are lists, the button adds three exercises that survive a reload, and the
cap turns it off. This is the procedure `CLAUDE.md` prescribes.

## 9. How this gets built

Three pieces, each verifiable on screen on its own:

1. **Rendering and prompts** — section 3 and section 4, plus 6.2, which is one function and unblocks
   nothing else but is cheap to do first.
2. **Extra exercises** — section 5 and 6.1, which section 5 needs.
3. **The design pass** — section 7, last, on finished markup.
