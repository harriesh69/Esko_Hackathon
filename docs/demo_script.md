# Demo script (under 2 minutes)

Record the web app at 1440 px wide or more. Before recording: run `.venv\Scripts\python -m esko_brief.api`, open
http://localhost:8000, run the sample email once so everything is warm, then reload the page.

| Video seconds | Screen | Narration |
|---|---|---|
| 0-12 | Request screen, pick the sample email, press Analyse | "A brand manager sends a casual change request. We read it with the artwork PDF and the content sheet." |
| 12-25 | Summary strip, open "issues on the current pack" | "20 changes, 5 facts only a person can give, 0 numbers without a source. Before reading the email, it already found that the pack says Vegan but contains honey." |
| 25-45 | Questions, three at a time; answer the nutrition one and confirm two defaults | "Questions come three at a time. A wrong answer is caught: the nutrition question needs real values, not a guess." |
| 45-60 | Review: click row 1, then accept the certain rows | "Changing the weight changes more than the weight. The ounces are computed in code, never by the model." |
| 60-80 | Before/after preview, click instruction 1 so both proofs zoom | "Every change drawn onto the artwork in the pack's own font. Pink means it does not fit at a legal size, so the designer knows before opening Illustrator." |
| 80-92 | 3D carton: it folds itself, switch Before/After, turn it | "The same brief on the folded carton, built from the dieline's real panel sizes." |
| 92-108 | Verify: demo version 2 | "When the designer sends version 2, we check it against the brief without a model. It catches the old weight, the old barcode and a typo nobody asked for." |
| 108-118 | Static slide with the eval numbers | "The model never writes a number. Here is how it scores, and what it still misses." |

Eval slide: development emails 28/28 rows; unseen emails before any fix 5/14; untraceable numbers 0; markup cases 9/9;
verify 3/3 planted mistakes caught, 0 false alarms.
