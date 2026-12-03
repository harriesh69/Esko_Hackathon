**4 emails | change recall 8/8 | row recall 28/28 | untraceable numbers 0 | forbidden rows 0**

Smoke test on one artwork: few emails, expectations are drafts. Not accuracy evidence.

## Development emails (the pipeline was fixed against these)
- first run, before fixes: 4 emails | change recall 8/8 | row recall 21/28 | untraceable numbers 0 | forbidden rows 0
- after fixes, expectations unchanged: 4 emails | change recall 8/8 | row recall 28/28 | untraceable numbers 0 | forbidden rows 0

| email | changes | rows | unexpected | AI rows | forbidden | untraceable | must / confirm |
|---|---|---|---|---|---|---|---|
| allergen_swap | 1/1 | 3/3 | 0 | 1 | 0 | 0 | 2 / 2 |
| sample | 5/5 | 18/18 | 0 | 1 | 0 | 0 | 5 / 9 |
| vague | 1/1 | 0/0 | 0 | 0 | 0 | 0 | 1 / 0 |
| weight_only | 1/1 | 7/7 | 0 | 0 | 0 | 0 | 2 / 4 |
- allergen_swap ai rows: Nutrition strip eu: Review and update the EU nutrition values.
- sample ai rows: Nutrition strip eu: Check and update the sugar and calorie values in t

## holdout (not tuned): original score
2 emails | change recall 0/0 | row recall 1/4 | untraceable numbers 0 | forbidden rows 0 (change kinds not specified for the holdout)

| email | changes | rows | unexpected | AI rows | forbidden | untraceable | must / confirm |
|---|---|---|---|---|---|---|---|
| h1 | n/a | 1/2 | 0 | 3 | 0 | 0 | 1 / 0 |
| h2 | n/a | 0/2 | 0 | 0 | 0 | 0 | 1 / 0 |
- h1 missed rows: Ingredients [79%]
- h1 ai rows: Ingredients: Update the oat flakes percentage to 82%.; Nutrition strip eu: Review and update the nutrition values.; Nutrition panel us: Review and recalculate the Nutrition Facts panel v
- h1 missed questions: nutrition
- h1 should flag '(?=.*content sheet)(?=.*no added sugar)': NO
- h2 missed rows: Marketing copy [Start tapping]; Content sheet: marketing copy
- h2 nice to have 'retract|withdr[ae]w|cancell?ed': NO

## the same two emails after fixes (no longer a holdout)
2 emails | change recall 0/0 | row recall 4/4 | untraceable numbers 0 | forbidden rows 0

| email | changes | rows | unexpected | AI rows | forbidden | untraceable | must / confirm |
|---|---|---|---|---|---|---|---|
| h1 | n/a | 2/2 | 4 | 1 | 0 | 0 | 1 / 3 |
| h2 | n/a | 2/2 | 0 | 0 | 0 | 0 | 0 / 1 |
- h1 unexpected rows: Content sheet: Notes: TBD; Content sheet: Front/Back Panel Claims & Certifications: TBD; Content sheet: ingredient list: Organic Wholegrain Oat Flakes (82%); Nutrition Facts values: TBD
- h1 ai rows: Nutrition strip eu: Review and update the EU nutrition values to refle
- h1 should flag '(?=.*content sheet)(?=.*no added sugar)': yes
- h2 nice to have 'retract|withdr[ae]w|cancell?ed': yes

## unseen holdout, before fixes (h3, h4; frozen first run)
2 emails | change recall 0/0 | row recall 4/10 | untraceable numbers 0 | forbidden rows 0

forbidden count corrected from 1 to 0: the scorer matched 'Vegetable Oil' inside the whole ingredient list; pipeline output unchanged.

| email | changes | rows | unexpected | AI rows | forbidden | untraceable | must / confirm |
|---|---|---|---|---|---|---|---|
| h3 | n/a | 3/6 | 3 | 3 | 0 | 0 | 2 / 2 |
| h4 | n/a | 1/4 | 0 | 3 | 0 | 0 | 1 / 0 |
- h3 missed rows: Ingredients [Almonds]; Allergen; Net quantity on principal display panel
- h3 unexpected rows: Content sheet: ingredient list: (remove); Content sheet: ingredient list: (remove); Content sheet: nutritive sweetener: Honey
- h3 ai rows: Nutrition strip eu: Update the nutritional values to reflect the revis; Allergen: Review and update the allergen information regardi; Claim badge: Verify whether the claim badge is appropriate.
- h3 missed questions: almond
- h3 should flag '(?=.*no added sugar)(?=.*(honey|cane))': yes
- h4 missed rows: Ingredients [berr]; Ingredient; Nutrition Facts
- h4 ai rows: Ingredients: Update the ingredients list to reflect the increas; Nutrition strip eu: Recalculate and update the nutritional values.; Nutrition panel us: Update the nutrition facts panel with recalculated
- h4 missed questions: (?=.*30)(?=.*(33|third)); more than what|compared (to|with); nutrition
- h4 should flag 'no other changes': yes

3 more gold rows appeared only as generic AI suggestions with no proposed value; one of them (the US nutrition panel) under a different element name.

All unseen emails, before fixes: 5/14.

## unseen holdout 3 (h5-h12): written before any run
Not scored yet: 8 of 8 emails need the model (h5, h6, h7, h8, h9, h10, h11, h12). Run `make eval-live` once with a Gemini key; the first complete run is frozen.

## marked-up PDFs (comments instead of an email; read by rules, no model)
3 marked-up PDFs | change recall 0/0 | row recall 9/9 | untraceable numbers 0 | forbidden rows 0 | comments read by rules 8/9

| email | changes | rows | unexpected | AI rows | forbidden | untraceable | must / confirm |
|---|---|---|---|---|---|---|---|
| m1_demo | n/a | 5/5 | 11 | 0 | 0 | 0 | 5 / 9 |
| m2_removals | n/a | 2/2 | 4 | 0 | 0 | 0 | 1 / 3 |
| m3_percentage_and_copy | n/a | 2/2 | 2 | 0 | 0 | 0 | 1 / 0 |
- m1_demo unexpected rows: Content sheet: marketing copy: Berry good mornings start with a splash of crunch; Content sheet: ingredient list: Sunflower Oil; Content sheet: ingredient list: Date Syrup (TBD%); Content sheet: nutritive sweetener: Date Syrup, Coconut Sugar; Net quantity on principal display panel: TBD; Servings per container: TBD; Content sheet: net quantity: 600 g; Content sheet: Portions Selected: TBD; Content sheet: BPN: TBD; Carton dieline: TBD; Claim / mark: TBD
- m2_removals unexpected rows: Content sheet: Notes: TBD; Content sheet: Front/Back Panel Claims & Certifications: TBD; Content sheet: ingredient list: (remove); Nutrition Facts values: TBD
- m3_percentage_and_copy unexpected rows: Content sheet: ingredient list: Organic Wholegrain Oat Flakes (76%); Nutrition Facts values: TBD

## verify mode (version 2 against the approved brief; no model)
Planted mistakes caught: 3/3 | false alarms: 0 (NOT READY: 3 fail, 0 warn, 28 pass, 13 not checked)
Correct version 2: false alarms 0, rows confirmed 5 (NOT READY: 1 fail, 0 warn, 30 pass, 13 not checked; the one barcode fail is right: the old bars are still there)
Unchanged artwork submitted as version 2: 6 changed rows reported as not done
Synthetic version 2 files made from the sample: they show the checks work, not how real revisions vary.
