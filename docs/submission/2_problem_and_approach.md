# Problem and approach

## In short

- **Problem:** a brand manager sends a casual email asking for a pack change. Someone has to work out every element on the artwork that the change touches, including the knock-on effects nobody mentioned. That is slow, and missed items reach print.
- **Input:** the change-request email (as text, an .eml file, or comments on the PDF), the current artwork PDF and the content sheet.
- **Output:** a revision brief with one row per change, giving element, current value, new value, location on the artwork, reason and source. It also lists what must not change and the questions only a person can answer.
- **Approach:** rules and Python do the work wherever they can. The AI reads language and makes suggestions, but never writes a number, and anything it infers is marked for a person to confirm.
- **Beyond the brief:** a before/after preview with a copy-fit check, a 3D carton, and a verify mode that checks the designer's revision against the brief.
- **Results:** 28 of 28 expected rows on the development emails, 0 numbers without a source, and all 3 planted mistakes caught by verify with 0 false alarms.

## The problem

The sample request asks for five things: the pack goes from 480 g to 600 g, the oil becomes sunflower only, honey is replaced with date syrup, one marketing line changes, and the barcode stays blank until GS1 sends a new one.

Those five lines touch far more of the carton than they name:
- The net weight needs an ounce conversion.
- Servings per container depend on the serving size.
- The ingredient list must be rewritten.
- The nutrition panel needs new values.
- Replacing honey with date syrup still leaves the "No Added Sugar" claim false.

The artwork also has problems before any change: it claims Vegan but lists honey, and the front panel has no net weight. A designer working from the email alone would miss most of this.

## How it works

1. **Read the artwork as data.** The PDF is broken into layers, text with positions, dieline panels, the barcode, and what is actually visible when printed. A hidden EU nutrition table under the US panel is detected and left out.
2. **Classify every element.** Rules come first; the model handles only what the rules cannot, and its answers are marked `AI_SUGGESTED`.
3. **Audit the current pack.** Conflicts that already exist (Vegan with honey, No Added Sugar with three sugars, impossible nutrition values) are listed separately from the requested changes.
4. **Read the request.** The model turns the email into structured changes. Python checks that every quote and number actually appears in the email.
5. **Work out the impact.** An impact engine with written rules and Python calculators turns each change into brief rows, including knock-on changes. Where a fact is missing, it asks a question instead of guessing. The web app shows questions three at a time and rejects answers that cannot be right, such as a single number for a full nutrition panel.
6. **Review.** The reviewer accepts, edits or rejects each row against an overlay of the artwork. Nothing is final until every row has a decision.
7. **Preview.** Once every question is answered, the brief is drawn onto the artwork in the pack's own font. Each highlight is a numbered instruction for the designer. Pink means the text does not fit at the legal minimum size, so the designer knows before opening Illustrator. The same brief can be seen on a 3D carton folded from the dieline.
8. **Export.** An annotated PDF (with real PDF comments the designer can open in Acrobat or Illustrator, plus the after mock-up) and an Excel brief.
9. **Verify.** When the designer sends version 2, it is checked against the approved brief with no model: every new value is present, the old values are gone, do-not-change elements are untouched, and no other text changed.

## Why this design

Packaging errors are costly once printed, so the tool has to be trustworthy rather than clever. Keeping the AI to reading language and suggesting, and putting every number and every check in plain Python, means each row can be traced back to its source. Uncertain items are shown as uncertain rather than hidden.

## Evaluation

| Test | Result |
|---|---|
| Development emails (4) | 28/28 expected rows, 8/8 changes found |
| Unseen emails, first run before any fixes | 5/14 rows: the honest score on new input |
| Numbers without a source | 0 in every brief |
| Marked-up PDFs (3 cases) | 9/9 rows, 8 of 9 comments read by rules alone |
| Verify mode | 3/3 planted mistakes caught, 0 false alarms |
| Automated tests | 297 passing |

The unseen-email score shows where the tool is weakest: requests worded in ways the rules have not seen. Those misses are listed in `docs/limitations.md`.
