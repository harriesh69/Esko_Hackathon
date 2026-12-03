# Change request to revision brief

Esko AIForge, NIT Rourkela, Problem 1.

A brand manager writes one casual email asking for a pack change. This tool reads it together with the artwork PDF and the content sheet, and gives the designer a complete revision brief: every element that has to change, including the knock-on changes nobody mentioned, the questions only a person can answer, and what must not be touched. It then shows the changes on the artwork, checks they fit, and checks the designer's revision against the brief.

![Before and after preview: every change highlighted on both proofs, with numbered instructions for the designer](docs/screenshot_preview.png)

## What it does

- **Takes the request in three forms:** typed email text, a saved email (.eml from Gmail or Outlook, whose attached artwork and sheet are used), or comments drawn on the artwork PDF itself (strike-outs, highlights, notes).
- **Reads the artwork as data:** layers, text with positions, dieline panels, the barcode, and what is actually visible when printed.
- **Builds the brief:** one row per change, with element, current value, new value, location, reason, source and confidence.
- **Asks instead of guessing:** questions come three at a time, and answers that cannot be right are rejected.
- **Finds problems already on the pack,** separately from the requested changes.
- **Lets the reviewer accept, edit or reject each row** against an overlay of the artwork.
- **Before/after preview:** draws the brief onto the artwork in the pack's own font, with a copy-fit check: does the new text fit the old space at or above the legal minimum size? Each highlight is a numbered instruction for the designer, and clicking one zooms both proofs to it.
- **3D carton:** the same brief on a carton folded from the dieline's real panel sizes, printed with the before or after artwork.
- **Exports** an annotated PDF (real PDF comments plus the after mock-up) and an Excel brief.
- **Verify mode:** when the designer sends version 2, it is checked against the brief with no AI: new values present, old ones gone, do-not-change elements untouched, barcode, and no other text changed.

![The brief on a 3D carton folded from the dieline](docs/screenshot_3d.png)

## On the sample

The sample email on the sample artwork and content sheet gives:

- 20 brief rows.
- 14 questions, 5 of them facts only a person can give.
- 0 numbers without a source.
- 28 issues already on the artwork, including 3 errors:
  - The pack says "Suitable for Vegans", but the ingredients include honey and the nutrition panel declares 45 mg cholesterol.
  - The pack says "NO ADDED SUGAR", but the ingredients include honey, coconut sugar and cane sugar.
  - The panel declares 166 kcal, but fat, carbohydrate and protein give about 535 kcal by the 9/4/4 estimate.

## How to run

Needs Python 3.11 or newer.

**Windows**
```
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
.venv\Scripts\pip install -e .
.venv\Scripts\python -m esko_brief.api
```

**macOS / Linux**
```
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/pip install -e .
.venv/bin/python -m esko_brief.api
```

Then open http://localhost:8000 and pick the sample email, the sample .eml or the demo marked-up PDF.

- **No API key needed for the samples:** model answers for them are cached in `cache/llm/`, so the app runs offline.
- **For a new email:** copy `.env.example` to `.env` and set `GEMINI_API_KEY`. Artwork text and mark crops are then sent to Google.
- **The React build is committed** in `web/dist`, so running needs no Node. To change the frontend: `cd web`, `npm install`, `npm run build`.
- **Tests:** `pip install -r requirements-dev.txt`, then `pytest`.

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

More detail: [docs/architecture.md](docs/architecture.md).

## AI models and tech

- **Gemini** (`gemini-3.8-flash`) does three things: reads the email into structured changes, classifies artwork elements the rules cannot, and suggests what else a change might affect. The last two come back marked `AI_SUGGESTED` for a person to confirm.
- **The model never writes a number.** Every value is copied from the inputs or the user's answers, or calculated in Python (`pipeline/calculators.py`). The evaluation counts any number that cannot be traced; that count is 0.
- **Confidence on each row:** `CERTAIN` (arithmetic or a fixed rule), `AI_SUGGESTED` (inferred by the model, to confirm), `NEEDS_ANSWER` (only a person knows).
- **No AI** in the copy-fit check, the before/after mock-up, verify mode or reading PDF comments.
- **Backend:** Python, FastAPI, PyMuPDF, pikepdf, shapely, openpyxl, zxing-cpp, pydantic.
- **Frontend:** React 18 with Vite, Three.js for the 3D carton.
- **Testing:** pytest (297 tests), Puppeteer browser tests, and the evaluation below.

## Evaluation

One artwork and a small set of emails, so this is a smoke test rather than proof of accuracy. Full tables: [eval/eval.md](eval/eval.md).

| Test | Result |
|---|---|
| Development emails (4; the pipeline was fixed against these) | 28/28 expected rows (21/28 on the first run) |
| Unseen emails, first run before any fixes | 5/14 rows |
| Numbers without a source | 0 in every brief |
| Marked-up PDFs (3 cases, no model) | 9/9 rows; 8 of 9 comments read by rules, the ninth is a question and is correctly not guessed |
| Verify mode | 3/3 planted mistakes caught, 0 false alarms |

What the unseen emails missed:
- "The net weight has to be on the front" was not turned into a front-panel net weight row.
- "We'll bump the almonds" did not produce a question about the almond percentage.
- "Berries go up by a third" produced nothing.

Eight more unseen emails (h5 to h12) are written but need one live run with a Gemini key: `python eval/run_eval.py`.

## Limitations

- **The regulatory citations are unverified.** The 21 CFR references (net quantity, nutrition panel, "no added sugar", allergens) were written from model knowledge and have not been checked against the official text.
- **Tested on one artwork.** Other files work from the command line (`python -m esko_brief.brief`), but the web app uses the sample artwork and sheet unless a saved .eml attaches its own.
- **Outlined text** (converted to shapes) is not read; there is no OCR.
- **Sessions live in memory,** so restarting the server clears them.

Full list: [docs/limitations.md](docs/limitations.md). Future ideas: [docs/submission/3_future_ideas.md](docs/submission/3_future_ideas.md).

## Repo layout

| Path | Content |
|---|---|
| `esko_brief/extract/`, `spec/`, `model/` | reading the PDF and the content sheet, classification |
| `esko_brief/pipeline/` | email and .eml reading, PDF comments, impacts, calculators, auditor, brief |
| `esko_brief/preview/` | copy-fit, before/after mock-up, 3D carton geometry |
| `esko_brief/verify/` | checking version 2 against the brief |
| `esko_brief/api/` | FastAPI backend |
| `esko_brief/export/` | annotated PDF and Excel |
| `esko_brief/llm/` | model client, prompts, cache |
| `web/` | React frontend (`web/src`), committed build (`web/dist`) |
| `rules/` | label rules and citations as YAML |
| `data/` | sample inputs |
| `cache/llm/` | cached model answers |
| `tests/`, `eval/` | tests, test emails, evaluation |
| `docs/` | architecture, submission write-ups, limitations |
