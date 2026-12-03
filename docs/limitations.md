# Known limitations

Honest list of what the prototype does not handle (yet). Each entry: what, why it matters, how it shows up, possible fix.

## Phase 1 — PDF understanding

### Render check: one text object holding both the checked text and other overlapping text
- **What:** the render confirmation (`esko_brief/extract/visibility_render.py`) switches off whole text objects (`BT … ET` blocks) and compares the rendering. If one `BT` block contains both the candidate text *and* other text that overlaps it, switching the block off also removes the other text, so pixels change and hidden text can be reported as visible.
- **Impact on the sample:** none. The hidden EU per-100g table is its own `BT` block, and the full check of all 55 blocks agrees with expectations.
- **How it shows up:** a block the geometric pass marks `hidden` comes back `disagrees` / `visible` from the render check.
- **Possible fix:** a per-operator pass (switch off one `Tj`/`TJ` at a time inside the block) for blocks whose `BT` object also draws other overlapping text.

### Other Phase 1 limitations
- **Outlined or rasterized text** has no text layer: the extractor emits `NO_TEXT_LAYER_NEEDS_OCR`; OCR is not implemented (`extract/ocr.py`, planned Phase 11).
- **Human-readable barcode digits** are outlined on the sample, so they are not cross-checked against the decoded value (`BARCODE_DIGITS_NOT_TEXT`).
- **Layer roles** come from standard Esko / ArtiosCAD layer names in `rules/layers.yaml`; other naming falls back to artwork with `UNKNOWN_LAYER_ROLE`.
- **Visibility ignores** transparency groups, blend modes, soft masks and clipping paths when computing geometric coverage; the render check covers suspect blocks only (use `--full-visibility` to check all).
- **Rotated text blocks** (e.g. vertical text) are ordered top-to-bottom, not along their own baseline.
- **Only page 1** of a multi-page PDF is analysed (`MULTI_PAGE`).
- **Text-render-mode state inherited into a Form XObject** is assumed to be 0 when the render check restores it.

## Phase 2 — classification and parsing

- **Image clip boxes are approximate:** a circular clip yields its bounding square, and a clip path can extend past a panel edge where a later fill hides the overflow. Geometric visibility still uses the full image box.
- **Nutrition strips** ("label amount unit %" in a row of shapes) state no basis; the parser reports `NUTRITION_STRIP_BASIS_UNKNOWN`.
- **Unit-less values:** a bare "Calories 166" is read with an implied kcal unit (`unit_implied`).
- **Spec reader** reads the first sheet only and detects layouts heuristically; unmapped labels are kept and warned.
- **Marketing-copy rule** relies on display-size type and sentence punctuation; other marketing text is left for the LLM step.

## Phase 2 — AI-suggested classification

- **The model can be wrong with a plausible reason.** On the sample, the wordmark under a small logo was labelled `manufacturer` (now rejected by a guard). Guards cover only `manufacturer`, `net_qty`, `ingredients` and `allergen`, and check plausibility, not correctness. Further mitigation: AI results are tagged `AI_SUGGESTED` and can only produce `AMBIGUOUS` diff rows; a person must confirm them.
- **Candidate names bias mark identification:** the vision step sees the content sheet's claim names, so a match to a claim is only a suggestion.
- **Offline mode needs a cached answer** (`cache/llm/`, committed for the fixture emails). A new input needs one live run first, and any change to element order or prompts changes the key.
- **Data leaves the machine:** artwork text and mark crops are sent to the configured provider. On Google's free tier, content is used to improve Google products.
- **Cost figures are estimates** from a price table dated 2026-12-02, deliberately on the high side.
- **The OpenAI adapter is untested** (no key). The Anthropic adapter has only been tested with a fake provider.

## Phase 3 — auditor

- **No regulatory rule or Daily Value is verified.** `rules/checks.yaml` and `rules/daily_values.yaml` were written from model knowledge; check them against eCFR.
- **Word lists are not exhaustive** (`rules/vocabulary.yaml`): no finding is not proof that a claim or allergen statement is correct.
- **%DV tolerance ignores label rounding of amounts**, so very small amounts could be flagged wrongly. Dual-column and under-4-years panels are not handled.
- **Trans fat greater than saturated fat is not flagged:** it is unusual but not a logical contradiction.
- **Manufacturer check** only looks for a US "City, ST 12345" shape; it cannot tell whether the name is right.
- **Net quantity** is checked for presence and units only, not type size, placement within the panel or rounding format.
- **Outlined text is invisible** to every check.

## Phase 4 — email to brief

- **No fallback without the model:** if the email cannot be read by the LLM (and is not cached), no brief is produced.
- **The parser can miss or misread a request.** Python rejects quotes, words or numbers that are not in the email, and lists unused sentences, but it cannot tell that the kind chosen is right.
- **Matching is literal:** copy is found only by its quoted text, ingredients only by shared words ("sweetener" does not find "honey").
- **Ingredient order by weight is not computed:** only the changed item is shown; the user must confirm its position.
- **One change per element is assumed;** two requests hitting the same line produce two rows.
- **Net quantity format** (ounces to two decimals) and servings rounding are not checked against 21 CFR; both need confirmation.
- **Claim and mark requests** (add / remove) are handled only in a basic way.

## Evaluation (C3): holdout failures, not fixed

- **A percentage change** ("oats are now 82%") has no change kind: it becomes a clarifying question; the value appears only in an AI-suggested row, and no new-nutrition question is asked.
- **Removing a claim** does not look for the same claim in content-sheet claims or notes.
- **Replacing copy without quoting the old line** ("change the tagline to ...") is rejected and asked about; no rows are produced.
- **A retracted request** ("scratch that") produces no row, but the retraction itself is not pointed out.

After the holdout run, unquoted copy changes, percentage changes, sheet claim mentions and retractions were added. The original holdout score (1/4 rows) stays the record; H1/H2 are no longer holdouts. With several candidate lines the tool asks which one, so no rows name the old line until answered.

## Evaluation (C6): unseen holdout h3 / h4, not fixed

Row recall 4/10, 0 forbidden rows.

- **"The net weight has to be on the front"** is not understood: the tool asks what should change and produces no front-panel statement.
- **An ingredient that makes up for a removed one** ("we'll bump the almonds") gets no row or question.
- **A removed ingredient in the "may contain" line** is a confirm question and an AI-suggested row, not `NEEDS_ANSWER`.
- **"Berries go up by a third"** produces no change: no berry percentage rows, no ingredient-order row, no new-nutrition question.
- **A new claim with a number** is added as copy, but "30%" is not compared with "a third" and the baseline is not asked.

## Exports (C5)

- **Not checked in Acrobat, Illustrator or Excel:** popups, dashed boxes and cell formats were tested through PyMuPDF and openpyxl only.
- **Box narrowing is literal:** the box shrinks only when the whole current value is found exactly once, as whole words, inside the element. Otherwise (hyphenated line break, repeated value, "current panel values") it covers the whole element. A value split over two lines gets one rectangle spanning both lines.
- **Legend characters:** the legend page uses Helvetica; arrows and dashes become "->" and "-", other characters outside Latin-1 print as "?". The XLSX and popups keep them.
- **Number badges** are page content on the layer "Brief callouts", not annotations; deleting the annotations leaves them.
- **DRAFT in the XLSX** shows in the file name and print header, not in a cell.
- **Page 1 only** is annotated.
- **Element ids** are removed from Location, but may remain in Reason or Source text.

## Added in the latest round (preview, markup, verify, .eml, hosting)

- The before/after view is a mock-up, not print-ready. It uses the pack's embedded font only when the subset has
  every glyph; otherwise a built-in stand-in, and says so. Curved and outlined text cannot be re-set.
- Copy-fit floors come from rules/legibility.yaml and are unverified; the net quantity floor (21 CFR 101.7(i))
  sets letter height, not point size, so the floor used is lenient. It applies on the principal display panel only.
- New elements (such as a net weight on the front panel) are listed as "not drawn": the designer places them.
- Verify mode compares by position on the same dieline. A version 2 on a different page size or a moved layout
  will give position warnings. Barcode bars cannot be judged beyond decoding the code. Nutrition values are not
  checked. It was tested on synthetic version 2 files made from the sample only.
- Markup input reads clear comments by rules; free-form notes need the model and are reported as not understood
  offline. Comments on curved text cannot be matched to words. Only page 1 is read.
- .eml input takes one artwork PDF and one xlsx from the attachments; with two PDFs it does not guess.
- Holdout 3 has not been scored yet (needs one live run).
- The hosted copy shares one budget cap across all visitors; when it is reached, only cached requests work.
