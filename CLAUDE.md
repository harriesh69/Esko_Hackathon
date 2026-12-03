# CLAUDE.md — Esko AIForge: Artwork Change Request → Revision Brief

Read this file fully before every task. It is the source of truth for this project.

The phase plan is in docs/PLAN.md; read the current phase before planning.

## 1. What we are building

A hackathon prototype (Esko AIForge, NIT Rourkela, Problem 1). An AI assistant that:

1. Reads a change-request email written in casual language.
2. Reads the current packaging artwork (a print-ready PDF dieline made in Esko DeskPack) and the approved content sheet (xlsx).
3. Works out **everything** on the pack that must change — including changes the email does not mention but which follow from it.
4. Detects conflicts between the email, the artwork and the content sheet, and asks the user to resolve them.
5. Asks follow-up questions for any information that is needed but missing.
6. Produces a revision brief for the design agency: one row per change, columns
   `Element | Current value on artwork | New value | Location on artwork | Reason for change | Source (email line or user answer)`.
7. Lists separately the elements the designer must NOT change.
8. Lets the user accept, edit or reject each row before the brief is finalized.
9. Exports the brief as an annotated PDF (original artwork with numbered callouts matching the rows), an XLSX, and a PDF/HTML brief.

Judges are Esko engineers. They care about: a working prototype, simple UX, AI used where it actually helps, and **thoughtful handling of uncertainty and incorrect AI outputs**. They may test it live with a different email.

## 2. Non-negotiable rules

1. **The LLM never produces numbers.** Unit conversions, servings, percentages, nutrition math, %DV: all computed in Python. If a number cannot be computed from known inputs, it becomes a question to the user, never a guess.
2. **Every brief row cites its source**: an email line (quoted), an artwork element id + location, a content-sheet field, a rule id, or a user answer.
3. **Every brief row carries a confidence tag**: `CERTAIN` (arithmetic or deterministic rule), `AI_SUGGESTED` (LLM inferred, user must confirm), `NEEDS_ANSWER` (blocked on user input).
4. **No hardcoding of the sample.** Nothing specific to "Dancing Fish", "granola", "480 g" or "honey" may appear in `esko_brief/` logic. Sample-specific facts live only in `tests/fixtures/` and `data/`. The tool must work on a different email and, as far as practical, a different artwork.
5. **Regulatory statements must cite a section** (e.g. "21 CFR 101.7") and every rule in `rules/` carries `verified: false` until a human checks it against the official text. Never invent a regulation. If unsure, mark the rule `verified: false` and say so in the output.
6. **Determinism for the demo.** All LLM calls go through one wrapper that caches responses on disk (keyed by a hash of model + prompt + inputs) and supports an `OFFLINE=1` mode that only reads the cache.
7. **Never read or print secrets.** API keys come from `.env` (gitignored). Never commit `.env`.
8. Work in phases (see `PLAN` in the kickoff prompt). After each phase: run tests, show me the output on the sample files, summarize what was built and what is uncertain, then STOP and wait for my review. Commit after each approved phase.
9. Prefer simple, readable code over clever code. Every team member must be able to explain their module to judges.

## 3. Inputs (in `data/`)

- `data/artwork.pdf` — DancingFish_Granola_Berry_US_Carton. Single page, ~1292×1081 pt. Creator: Esko DeskPack. Contains a full carton dieline (front, back, left, right, top/bottom flaps, glue flap) and **optional content groups (layers)** including: `DESIGN`, `Main Design`, `Artwork Panels`, `Artwork panel`, `Inkfree artwork panel`, `Cut`, `Crease`, `Glue`, `Glue Code`, `Bleed`, `Outside Bleed`, `Coating`, `Outside Coating`, `Dimensions`, `Dimensions and text`, `Overall Dimensions`, `UPC A`, `3D Assist`, `Other`, `FOLDING CARTON_DYNAMIC.ARD`.
- `data/spec.xlsx` — US content sheet (one sheet). Label-info fields, product overview (BPN, UPC, sweetener, claims), legal name, allergen text, storage, ingredient list, marketing copy, dietary info, claims, nutrition panel fields and a nutrient table. Column C/F hold notes that say several fields were reconstructed and need verification.
- `data/email.txt` — the change request:

> Hi team, we are moving Berry Crunch from 480 g to 600 g from the next production run. We are also simplifying the recipe: the oil is now sunflower oil only, and we are replacing the honey with date syrup. Please remove the line "Start tapping, swishing & shaking your tail fins!" as marketing is replacing it with new copy "Berry good mornings start with a splash of crunch". The new barcode is coming from the GS1 team next week, so leave that empty for now.

## 4. Observed facts about the sample (DRAFT — a human must verify each against the files)

Use these to build test fixtures and to sanity-check extraction. Do not put them in `esko_brief/`.

Layers (checked against the file 2026-12-01):
- 33 optional content groups but only 20 distinct names: 5× "Dimensions and text" (xref 56, 110, 148, 184, 216), 3× "Other" (27, 90, 218), 2× each of "Cut" (9, 38), "Crease" (68, 236), "Glue" (83, 136), "Artwork panel", "Inkfree artwork panel", "Coating", "Bleed". Attribute content by OCG xref, never by name alone.
- Only 22 OCGs appear in the viewer's layer list (`/OCProperties/D/Order`). Eleven do not: xref 38, 68, 90, 110, 136, 153, 171, 189, 208, 225 (`UPC A`) and 237 (`Glue Code`).
- All artwork text (372 spans) is on `DESIGN`. All dieline labels and dimension numbers (39 spans) are on `Dimensions and text`.
- `Main Design` is **not** artwork. In the layer tree it is the ARD's structural parent group of `Cut`, `Crease` and `Other`, and no span or drawing reports it as its layer. `Artwork panel` / `Artwork Panels` are ARD panel outlines, not artwork either.

Panel grid (from Crease lines): vertical creases at x ≈ 46 / 443 / 669 / 1066, horizontal creases at y ≈ 171 / 401 / 854 (PDF points, top-left origin). Main row y 401–854, columns: glue flap (x < 46), back (46–443), "Right panel" (443–669), front (669–1066), "Left panel" (1066–end). Row y 171–401 holds the top flaps; row y > 854 the bottom flaps.

Artwork (text layer):
- Front panel (principal display panel; main front column, y 401–854; dieline labels "Front panel" + "Principal Display Panel"): "GRANOLA", "PACKED WITH GOODNESS", "BERRY CRUNCH", cereal bowl photo. **No net quantity statement found on the front panel.**
- Top panel above the front (x 669–1066, y 171–401, with a tuck flap above it; the dieline labels this cell "Front panel" as well, but **not** "Principal Display Panel"): "HIGH-GRAIN", Dancing Fish logo, Certified Vegan (vegan.org) mark. The logo and vegan mark are vector drawings, not text. *(Corrected: section 4 previously listed these on the principal display panel.)*
- Back panel: "BERRY CRUNCH", marketing line "Start tapping, swishing & shaking your tail fins!", ingredients, allergen box, dietary line, an EU-style per-serving strip (Calories 197 kJ / 46 kcal, Fat 3.8 g, Saturates 1.1 g, Sugars 2.4 g, Salt 0.4 g with % values), "480g" (only net weight occurrence found), storage text, "All our products are certified organic, GMO free, suitable for vegetarians (vegan), with no artificial additives.", USDA Organic mark, barcode, "PRODUCED BY DANCING FISH GRANOLA CO." (no city/state/zip).
- Ingredients on artwork: "INGREDIENTS: Organic Wholegrain Oat Flakes (79%), Almonds, Pecans, Walnuts, Flax Seeds, Vegetable Oil (Rapeseed and Sunflower in varying proportions), Dried Strawberries, Blueberries, Cranberries, Pumpkin Seeds, Sunflower Seeds, Honey (1%), Coconut Sugar, Crystallized Ginger (cane sugar), Himalayan Pink Salt. Natural Flavoring."
- Allergen box: "May Contain Almonds, May Contain Brazil Nuts, May Contain Pecan Nuts, May Contain Walnuts or Cereals Containing Gluten, May Contain Nuts, Oats." (almonds, pecans, walnuts are actual ingredients, not just "may contain").
- Dietary: "DIETARY INFORMATION: Suitable for Vegans."
- Top flap above the back panel (x 46–443, y 171–401) badges: "NO ADDED SUGAR", "OVEN BAKED", "GMO FREE".
- Panel labelled "Right panel" by the dieline (x 443–669): solid background, no DESIGN text.
- Panel labelled **"Left panel"** by the dieline (x 1066–end, label at (1126, 609)): paperboard "RECYCLABLE" mark at the top, then US Nutrition Facts (title at (1111, 492)). *(Corrected: section 4 previously said "Right panel".)* US Nutrition Facts — 8 servings per container, Serving size "85" (unit not extracted), Calories 166, Total Fat 15g 2.2%, Sat Fat 5g 8%, Trans Fat 8g, Cholesterol 45mg 26%, Sodium 23mg 12%, Total Carbohydrate 66g 18%, Dietary Fiber 3g 5%, Total Sugars 18g, Incl. 0g Added Sugars 0%, Protein 34g, Vitamin D 89mcg 12%, Calcium 206mg 48%, Iron 5mg 20%, Potassium 23mg 11%. "PACKAGING POWERED BY esko" logo.
- **Hidden content:** an EU table "NUTRITION FACTS Typical Values per 100g" (Energy 1868kJ/445kcal, Fat 15g, saturates 2.2g, Carbohydrate 65g, sugars 15g, Fibre 6.9g, Protein 9.0g, Salt 0.04g) exists in the text layer at the same location as the US panel but is **not visible** in the render (covered).
- Dieline label text (not artwork content): "Art orientation", "Orientation", "Front panel", "Back panel", "Left panel", "Right panel", "Bottom panel", "Principal Display Panel", "Copy free", glue codes like "gl1".

Content sheet (spec.xlsx), selected:
- Label ID DF-GRAN-BERRY-US-001, BPN DF-BERRY-480G-US, UPC 1 20000 00003 6, Nutritive Sweetener "Honey, Coconut Sugar", Notes "Organic certified (USDA Organic), Certified Vegan (vegan.org), GMO free, No Added Sugar, Oven Baked".
- Ingredient list differs from artwork (Honey 9% vs 1% on artwork; missing walnuts, flax, strawberries, pumpkin seeds; "Sunflower Seeds" listed twice; "Vegetable Oils (in varying proportions)").
- Dietary: "Suitable for vegetarians…" (artwork says "Suitable for Vegans").
- Servings 8, net weight 480g, serving size "not clearly legible".
- The nutrient table is titled "per serving, as printed", but its first value column is headed "250g", and the formula columns scale those values to 480g and 1000g using 250 as the base (cached value for Calories at 480g = 319). Treat the formula columns as derived, not as source data.
- Nutrient table per serving: Calories 166, Total Fat 15g, Sat 5g, Trans 8g, Cholesterol 45mg, Sodium 25mg (artwork 23mg), Total Carb 15g (artwork 66g), Fiber 3g, Total Sugars 18g, Added 0g, Protein 34g, etc.

Pre-existing inconsistencies the auditor should be able to find (verify each):
- Certified Vegan / "Suitable for Vegans" while ingredients contain honey.
- "No Added Sugar" claim and Added Sugars 0 g while ingredients contain honey, coconut sugar, cane sugar.
- Tree nuts present as ingredients but declared only as "May Contain".
- Nutrition math: calories vs 4/4/9 Atwater estimate far apart; Total Sugars > Total Carbohydrate (spec); Trans Fat > Saturated Fat; %DV values inconsistent with grams; cholesterol in a vegan product.
- Serving size × servings ≠ net weight (85 × 8 ≠ 480).
- Net quantity missing from principal display panel; no ounce declaration.
- Manufacturer statement lacks place of business.
- EU-format nutrition elements on a US carton (per-serving strip on the **back** panel at x ≈ 73–96, y ≈ 600–713; hidden per-100g table on the "Left panel"). *(Corrected: previously said "front strip".)*
- Content sheet vs artwork mismatches listed above.

Expected implications of the email (draft ground truth — human must verify and complete):
- Net weight 480 g → 600 g, with US customary declaration computed in code (600 g ≈ 21.16 oz; rounding/format rule to be verified against 21 CFR 101.7). Location problem: currently back panel only.
- Servings per container: depends on serving size → NEEDS_ANSWER (current serving math already broken).
- Nutrition Facts values per container / per serving: recipe changed → NEEDS_ANSWER (new lab values). Never invent.
- Ingredients: "Vegetable Oil (Rapeseed and Sunflower in varying proportions)" → "Sunflower Oil"; "Honey (1%)" → "Date Syrup (?%)" with position by weight → NEEDS_ANSWER for %.
- Content sheet "Nutritive Sweetener": "Honey, Coconut Sugar" → "Date Syrup, Coconut Sugar".
- Vegan claim / mark: removing honey resolves an existing conflict → note in Reason.
- "No Added Sugar" claim and Added Sugars line: still inconsistent (date syrup is an added sugar under FDA definitions — verify 21 CFR 101.9(c)(6)(iii)) → conflict, ask user.
- Marketing line replaced with "Berry good mornings start with a splash of crunch" (exact text from email).
- Barcode: leave empty → explicit placeholder row "awaiting GS1"; UPC in content sheet → TBD.
- IDs embedding weight: BPN DF-BERRY-480G-US → ask (likely DF-BERRY-600G-US).
- Carton dimensions / dieline: +25% product may need a larger carton → NEEDS_ANSWER.
- Spec/artwork conflicts (e.g. honey 1% vs 9%) → ask which source is correct.
- Do-not-change list: brand logo, product name, statement of identity, USDA Organic mark, vegan.org mark (pending claim review), GMO Free, Oven Baked, storage text, "PACKAGING POWERED BY esko", recycling mark, all other ingredients, allergen text (unless the user chooses to fix it).

## 5. Architecture

```
data/                      sample inputs
rules/                     YAML: dependency rules, consistency checks, regulatory refs (verified flags)
esko_brief/                package (imports: `from esko_brief.extract import pdf_layers`)
  extract/
    pdf_layers.py          list OCGs; attribute text spans + drawings to layers
    pdf_text.py            spans with bbox, font, size, layer, draw order
    visibility.py          occlusion check (draw order + coverage); mark hidden spans
    panels.py              panel polygons from Cut/Crease geometry; name them from dieline labels
    barcode.py             locate UPC layer region, render, decode (zxing-cpp or pyzbar)
  spec/
    spec_reader.py         xlsx → normalized fields
  model/
    pack_model.py          PackModel: elements[{id, kind, text, panel, bbox, layer, visible, font_size}], spec fields
    element_classifier.py  classify elements: net_qty, ingredients, allergen, claim, nutrition_row, marketing, barcode, logo, manufacturer, dieline_label
  llm/
    client.py              provider-agnostic wrapper, JSON-schema outputs, disk cache, OFFLINE mode
    prompts/               versioned prompt templates
  pipeline/
    email_parser.py        email → ChangeRequest[] (each with verbatim quote)
    calculators.py         unit conversion, servings, %DV, Atwater, rounding
    impact_engine.py       rules graph + LLM proposer → Impact[] (rule-derived = CERTAIN, LLM = AI_SUGGESTED)
    auditor.py             consistency checks (pre-existing issues + email-introduced conflicts)
    questions.py           collect unknowns → Question[]; answers feed back into impacts
    brief_builder.py       BriefRow[] + DoNotChange[]
  export/
    pdf.py                 numbered callouts + bbox highlights on the original PDF
    xlsx.py                brief, do-not-change, questions, pre-existing issues
    common.py              DRAFT status, colours, file names
    html_brief.py          printable brief (to PDF)
tests/
  fixtures/emails/*.txt + expected/*.yaml
  test_*.py
eval/
  run_eval.py              recall / precision / invented-number count across fixture emails
docs/
  architecture.md          mermaid diagram
  demo_script.md
```

Data contracts (pydantic):
- `ChangeRequest{id, kind, target, old_value?, new_value?, email_quote}`
- `Impact{id, element_id?, element_label, current_value, new_value?, location, reason, source, confidence, rule_id?}`
- `Question{id, text, why, options?, blocks:[impact_ids]}`
- `Finding{id, severity: ERROR|WARNING|REVIEW, title, evidence:[element_ids/spec_fields], explanation, rule_ref?, verified}`
- `BriefRow{n, element, current, new, location, reason, source, confidence, status: PENDING|ACCEPTED|EDITED|REJECTED}`

## 6. Tech choices

- Python 3.11+, PyMuPDF (fitz) for PDF, pikepdf only if PyMuPDF cannot attribute content to layers, openpyxl, pydantic v2, FastAPI (deferred to the campus round), pytest, PyYAML, zxing-cpp (or pyzbar).
- LLM: provider via `LLM_PROVIDER` (`anthropic` default, `gemini`, `openai`; the current `.env` uses gemini). Per-task models `LLM_MODEL_CLASSIFY`, `LLM_MODEL_VISION`, `LLM_MODEL_REASON` (defaults in `esko_brief/config.py`). Structured JSON output validated with pydantic; one automatic retry on validation failure, then surface the error. Refusal or error -> `LLMUnavailable` + warning, no fallback model. Total live spend is capped by `LLM_BUDGET_USD` (default 1.00).
- Frontend: the submitted app is Streamlit only. Deferred to the campus round: React + Vite + TS. Page rendered as PNG by backend; element boxes as an SVG overlay; clicking a brief row pans/zooms to its box.

## 7. UX (one flow, done well)

1. Upload or pick sample (artwork PDF, content sheet, email). Show the carton with panels outlined.
2. "Analyze" → progress steps visible (Extracting layers → Reading email → Computing impacts → Auditing).
3. Left: artwork viewer with numbered markers. Right: brief table grouped by confidence. Above the table: "Questions for you (N)" and "Conflicts found (N)".
4. Answering a question updates the affected rows live.
5. Each row: Accept / Edit / Reject. Finalize is disabled until no NEEDS_ANSWER rows remain unresolved (user can explicitly mark "leave for designer to confirm").
6. Separate "Pre-existing issues on current artwork" panel (auditor findings, with evidence boxes), clearly marked as outside the email's scope.
7. Export: annotated PDF, XLSX, printable brief.

## 8. Commands

- `make setup` / `make test` / `make test-all` (adds slow tests) / `make eval` / `make dev` (the Streamlit app; the submitted app is Streamlit only, backend + frontend is deferred to the campus round) / `make demo` (OFFLINE=1 with cached responses).
- `make audit` runs the Phase 3 auditor on the sample (cached AI classification only, no live calls).
- `make extract` runs Phase 1 on the sample: writes `data/out/pack_model.json`, `pack_debug.png` and `summary.txt`. It uses the pack cache (`cache/pack/`, keyed by PDF sha256 + content sheet + options + extractor code); pass `--no-cache` to the CLI to rebuild.

## 9. Extended features (Phases 8–12; build only after the core works)

1. In-place preview: render the carton with proposed changes painted in (same font/size/colour/position where extractable, else closest metric match, stated); unknown values as hatched TBD boxes; before/after slider.
2. Copy-fit check: measure new text with real font metrics in the original box and the free space on that panel; report fits / overflows by X% / needs N lines, plus the size that would fit; minimum legibility sizes in rules/ (verified: false).
3. Task board: each accepted brief row becomes a card (To do / In progress / Done / Missed) with element crop, old/new text, copy-fit status.
4. Verify revision mode: upload agency v2 PDF; compare to accepted rows: done (green), missed (red), unexpected change (amber), do-not-change element altered (red); moves cards. Demo v2 generated with PyMuPDF applying all but one change.
5. PDF markup input: read annotations (sticky notes, free text, strikeout, highlight, ink), attach each to the element under it, feed to the email parser with source "PDF comment on <panel>"; handwritten ink via vision model, AI_SUGGESTED.
6. Suggester (scoped): shorter alternative copy when copy-fit fails; claim/compliance suggestions triggered by auditor findings touched by the change. Text only, never numbers; AI_SUGGESTED.
7. OCR fallback: only for regions with no text layer or a flattened input; text layer always wins; OCR lower confidence.
8. 3D carton: fold the dieline in three.js from the panel polygons; textures from the current or preview render; numbered markers; toggle current/proposed.
9. Honest graphs only: revision-history chart and eval-results chart. No invented historical data.

UX rule: the brand manager only writes the email. Pre-fill derivable answers with one-click confirm, ask only true unknowns on one screen, offer an "Accept all CERTAIN rows" button.

## 10. Phase notes

Decisions and review notes that later phases must follow. Known limitations are logged in `docs/limitations.md`.

Phase 1 (done):
- Content is attributed to layers by OCG **xref**, never by name. Every span, drawing and image keeps `ocg_xref`, `ocg_name` and `ocg_chain`.
- Visibility is decided geometrically first (draw order + coverage), then confirmed by rendering for suspect blocks (`visibility_render.py`). Visibility values: `visible | hidden | partially_hidden | covered_by_outline_copy`. `covered_by_outline_copy` counts as visible content and is listed for REVIEW.
- Panel names outside the main row are positional ("Top panel above Front panel"). The raw dieline label is kept in `dieline_labels`. Panel p10 on the sample ("Top flap above Back panel (fold 1)") is pending the user's visual check; keep the name unless told otherwise.
- Every uncertainty becomes a structured warning (`code`, `message`, `item_ids`). No silent guesses.

Phase 2 (planning notes from review):
- **Logical elements:** merge stroke / fill / outline / duplicate copies of the same text into ONE element with a `copies[]` list (ids, render mode, visibility). The brief must never show the same change twice.
- **Ingredients:** parse into ordered items with percentages and parentheticals; a parenthetical such as "Vegetable Oil (Rapeseed and Sunflower in varying proportions)" is one item with sub-items.
- **Nutrition:** parse rows from **line positions** (`lines` with bboxes), not from blocks; blocks split the panel into label and %-value columns. Output `{nutrient, amount, unit, %DV}` for both the US panel and the hidden EU table, keeping the hidden flag.
- **Spec vs artwork diff:** normalize whitespace, line breaks, curly vs straight quotes, case and trailing punctuation; report only real differences, each with both values and both locations.
- **Graphic regions** (logo, vegan.org mark, USDA Organic, How2Recycle / recycle mark, Esko logo): classify by rendering crops, rules first; a vision-model result is only `AI_SUGGESTED`.
- **CLI:** print an element inventory table (id, kind, panel, visible, first 60 chars) for checking classification by eye.

Phase 2 Step A (done):
- `LogicalElement.bbox` is the content only (text box for text). `background_graphic_id` is the badge / pill / frame behind it and `union_bbox` = content plus backgrounds (optional, for callouts). Photos are clipped to their clip path, else to their panel.
- Element ids (`e001`…) are assigned by reading order and are **not stable** across code changes. Refer to elements by kind and content.
- Spec diff kinds: `DIFF | NOT_ON_ARTWORK | NOT_IN_SPEC | AMBIGUOUS`. A leading qualifier that may carry over a list ("Dried X, Y") is AMBIGUOUS, not DIFF.
- Spec nutrient basis is AMBIGUOUS on the sample; derived columns are evidence only (`SpecNutrient.formulas`).

Phase 2 Step B (AI step):
- `make classify` uses the LLM for leftovers only; `--no-llm` gives the deterministic result, `OFFLINE=1` reads `cache/llm/` only.
- Everything the model decides is `AI_SUGGESTED`. A spec-diff row resting on such an element is `AMBIGUOUS`; a claim matched only by an identified mark is a `suggested_match`, not a match. Later phases must keep this rule.
- AI text suggestions must pass the guards in `rules/ai_guards.yaml`; failures stay `UNCLASSIFIED` with `AI_SUGGESTION_REJECTED`.
- Text within 6 pt of a logo graphic joins that logo element (lockup).
- A claim label with alternatives ("A / B") matched on one of them leaves the others `AMBIGUOUS`.
- Sample claim matches reviewed by the user 2026-12-03: USDA Organic yes; Certified Vegan (vegan.org) yes; the left-panel mark accepted as "recyclable paperboard mark" only, How2Recycle is AMBIGUOUS (not proven by the artwork).

Phase 4 notes:
- Email-driven changes target elements by matching the quoted text, never by kind alone (there are several `marketing_copy` elements; only the quoted line changes).

Phase 3 notes:
- ERROR only for logic / arithmetic contradictions. Regulatory checks are WARNING ("rule unverified") until `verified: true` in `rules/checks.yaml`. AI-suggested, ambiguous or assumed inputs make a finding REVIEW. Spec diffs are REVIEW (barcode mismatch: ERROR).
