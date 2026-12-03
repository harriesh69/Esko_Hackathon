# Artwork change request to revision brief

Esko AIForge, NIT Rourkela, Problem 1. A hackathon prototype.

## Problem

A packaging change arrives as a casual email. The designer needs every change on the pack, including the ones the email implies but does not say, with conflicts and missing information raised before artwork work starts.

## What it does

Inputs: the change request, the print-ready dieline PDF and the approved content sheet (xlsx). The request can be
typed email text, a saved email (.eml from Gmail or Outlook, whose attached artwork and sheet are used), or the
artwork itself marked up with PDF comments (strike-outs, highlights, notes).

- Reads the artwork by layer and panel, and marks hidden content.
- Produces a revision brief: element, current value, new value, location, reason, source, confidence.
- Asks for what it cannot derive, and lists elements not to change.
- Audits the current artwork for issues unrelated to the email.
- Lets the user accept, reject or defer each row, then exports an annotated PDF and an XLSX.
- Draws the brief onto the artwork as a before/after mock-up, in the pack's own embedded font where possible,
  with a copy-fit check: whether the new text fits the old space, and never below the legibility floor.
- Verify mode: when the designer sends version 2, checks it against the approved brief (new values present,
  old ones gone, do-not-change elements untouched, barcode, any other text changed). No model is used.

![Review screen with the sample email: numbered boxes on the carton, questions and brief table](docs/ui.png)

## On the sample

The sample email on the sample artwork and content sheet produces:

- 19 brief rows.
- 14 questions, 5 of them must-answer.
- 28 pre-existing issues on the current artwork, of which 3 are errors:
  - The pack says "Suitable for Vegans", but the ingredients include honey and the nutrition panel declares 45 mg cholesterol.
  - The pack says "NO ADDED SUGAR", but the ingredients include honey, coconut sugar and cane sugar (the cited rule, 21 CFR 101.60(c)(2), is unverified).
  - The panel declares 166 kcal, but fat, carbohydrate and protein give about 535 kcal by the 9/4/4 estimate.
- 0 untraceable numbers.

## Architecture

![Architecture](docs/architecture.png)

```mermaid
flowchart LR
  subgraph IN[Inputs]
    E["Change request<br/>email text, .eml, or<br/>comments on the PDF"]
    A[Artwork PDF]
    S[Content sheet]
  end
  E --> PE["Read the request<br/>Gemini for free text,<br/>rules for PDF comments"]
  A --> P["Pack model<br/>layers, text, panels,<br/>barcode, visibility"]
  S --> R[Sheet reader]
  P --> C["Classify elements<br/>rules first, Gemini only<br/>as AI_SUGGESTED"]
  R --> C
  C --> AU["Auditor<br/>issues already on the pack"]
  PE --> IM["Impact engine<br/>rules + Python calculators,<br/>questions for missing facts"]
  C --> IM
  IM --> B["Revision brief<br/>rows, questions, do-not-change"]
  AU --> B
  B --> UI["Web app<br/>FastAPI + React"]
  UI -- answers, decisions --> IM
  UI --> PV["Before/after preview<br/>copy-fit at legal minimum size,<br/>3D carton from the dieline"]
  UI --> X["Exports<br/>annotated PDF, XLSX"]
  UI --> V["Verify version 2<br/>no model: checks every row"]
  Q[("LLM cache<br/>OFFLINE=1")] -.-> PE
  Q -.-> C
```

## AI models and tech

- **Gemini** (`gemini-3.8-flash`) is used for three things: parsing the email, classifying artwork elements the rules cannot, and one pass asking what else a change could affect. The results of the last two are tagged `AI_SUGGESTED`.
- **Numbers** are copied from the inputs or user answers, or computed in Python (`pipeline/calculators.py`). The evaluation counts numbers that cannot be traced this way.
- **Confidence** on each row: `CERTAIN` (arithmetic or deterministic rule), `AI_SUGGESTED` (model inferred, user must confirm), `NEEDS_ANSWER` (blocked on user input).
- Model answers are cached in `cache/llm/`; `OFFLINE=1` reads only the cache.
- **No model** in the copy-fit check, the before/after mock-up or verify mode: these are geometry and text comparisons in Python.
- Backend: Python 3.11+, FastAPI, PyMuPDF, pikepdf, shapely, openpyxl, zxing-cpp, pydantic, pytest. A Streamlit version of the UI is kept as a fallback (`streamlit_app.py`).
- Frontend: React 18 + Vite, Three.js for the 3D carton.

The client also has Anthropic and OpenAI adapters. They have not been run against the live services.

## How to run

### The web app (recommended)

```sh
python -m esko_brief.api          # macOS / Linux, inside the venv
.venv\Scripts\python -m esko_brief.api   # Windows
```

Open http://localhost:8000. Pick the sample email, the sample .eml or the demo marked-up PDF, or bring your own. Questions come three at a time; the Before/after preview opens once every question is answered, with each change highlighted on both proofs and numbered instructions for the designer (click one to zoom both proofs to it). The 3D carton view folds the dieline into a box, printed with the before or after proof, with the instruction numbers on it. Verify checks a version 2 against the brief. The React build is committed in `web/dist`, so this needs no Node; `make web` rebuilds it after editing `web/src`.

### The Streamlit app and the command line

Needs Python 3.11 or newer as `python3` (or `make setup PYTHON=python3.12`).

```sh
make setup
make demo    # offline: sample exports to data/out/, then the UI on http://localhost:8501
make test
```

`make demo` needs no API key for the sample email, the sample .eml or the demo marked-up PDF. For a new or edited email, copy `.env.example` to `.env`, set `LLM_PROVIDER=gemini` and `GEMINI_API_KEY`, and run `make dev`. Artwork text and mark crops are then sent to Google.

Other demos, offline: `make markup-demo` (the sample changes as PDF comments) and `make verify-demo` (a
synthetic version 2 with three planted mistakes, checked against the brief). Hosted copy for judges: see
[docs/deploy.md](docs/deploy.md).

The UI runs on the sample artwork and content sheet unless a saved email attaches its own. Other files can be passed on the command line (`make brief ARTWORK=... SPEC=... EMAIL=...`), which has not been tried on a second real artwork.

## Evaluation

One artwork, few emails. This is a smoke test, not accuracy evidence. Full tables: [eval/eval.md](eval/eval.md).

| Set | Row recall | Forbidden rows | Untraceable numbers |
|---|---|---|---|
| Development, 4 emails (pipeline fixed against them) | 28/28 (first run 21/28) | 0 | 0 |
| Unseen holdout h1, h2, original run | 1/4 | 0 | 0 |
| Unseen holdout h3, h4, before fixes | 4/10 (h3 3/6, h4 1/4) | 0 | 0 |

3 more gold rows appeared only as generic AI suggestions with no proposed value; one of them (the US nutrition panel) under a different element name.

All unseen emails, before fixes: 5/14.

h1 and h2 reached 4/4 after fixes; they are no longer a holdout. Nothing in the pipeline has been fixed for h3 or h4. Expected rows for the development set are drafts. Row recall does not count AI-suggested rows. The h3/h4 forbidden count was corrected from 1 to 0 after the first run: the scorer matched "Vegetable Oil" inside the whole ingredient list; the pipeline output is unchanged.

What h3 and h4 missed:

- Front-panel net weight ("the net weight has to be on the front") was parsed as "other": the tool asks what should change and adds no front-panel statement.
- Almond percentage ("we'll bump the almonds") was not asked.
- "Berries go up by a third ... no other changes" produced nothing, so there is no 30% versus one third conflict and no "30% more than what?" question.

Marked-up PDFs (3 cases, read by rules, no model): 9/9 gold rows, 0 forbidden rows, 0 untraceable numbers,
8 of 9 comments read by rules (the ninth is a question, correctly not guessed).

Verify mode: 3/3 planted mistakes caught in a synthetic version 2, 0 false alarms; a correct version 2 gives no
false alarms. Both version 2 files are made from the sample: they show the checks work, not how real revisions vary.

Unseen holdout 3 (h5 to h12, written before any run) needs one live run: `make eval-live` with a Gemini key.
The first complete run is frozen in `eval/holdout3_first_run.json` and is the number to quote.

Reproduce from cache: `make eval` (offline by default; `make eval DEMO_ENV=` uses `.env` and may call the model) (the h3/h4 figures are the stored first run).

## Limitations

See [docs/limitations.md](docs/limitations.md).

**No regulatory rule is verified.** These citations were written from model knowledge and have not been checked against the official text:

| Citation | Used for |
|---|---|
| 21 CFR 101.5 | manufacturer statement |
| 21 CFR 101.7 | net quantity placement and format |
| 21 CFR 101.9(c), (c)(8)(iv), (c)(9) | nutrient names, %DV, daily values |
| 21 CFR 101.9(d) | nutrition panel format |
| 21 CFR 101.60(c)(2) | "no added sugar" claim |
| 21 USC 343(w), 321(qq) | major food allergens |
| Regulation (EU) No 1169/2011, Annex XV | EU nutrient names |

## Repo layout

| Path | Content |
|---|---|
| `esko_brief/extract/`, `spec/`, `model/` | PDF and content-sheet reading, classification |
| `esko_brief/pipeline/` | email parsing, impacts, calculators, auditor, brief |
| `esko_brief/llm/` | model client and prompts |
| `esko_brief/ui/`, `export/` | Streamlit app, annotated PDF and XLSX |
| `rules/` | YAML rules and citations |
| `data/` | sample inputs |
| `cache/llm/` | cached model answers |
| `tests/`, `eval/` | tests, fixture emails, evaluation |
| `docs/` | architecture, limitations, plan |
