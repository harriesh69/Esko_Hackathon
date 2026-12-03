# PLAN — Esko AIForge (Problem 1)

Read CLAUDE.md first. This file is the phase plan. Work only on the phase I name.

## Working rules (every phase)

- Start in plan mode: show the plan (files, functions, tests, open questions) and wait for my OK.
- Build, test, run on the real sample files, show actual output (max 40 lines), list anything uncertain, then STOP.
- Commit after I approve.
- Never hardcode sample values in `esko_brief/`. The LLM never produces numbers. Regulatory rules cite the CFR and stay `verified: false` until checked.
- Never print whole JSON, PDFs or long logs. Summaries and at most 40 lines.

## Status

Done: Phase 0 (scaffold), Phase 1 (PDF understanding), Phase 2 (spec + classification), C1 (calculators + auditor), C2 (email to brief), C3 (mini evaluation), C4 (Streamlit UI), C5 (exports),
C6 (submission pack) except the video.

---

## SUBMISSION-CRITICAL PATH (deadline: Dec 3, 11:59 PM IST — target submit by 9:30 PM)

Build these in order. Nothing outside this list until the submission is in.
Prefer the simplest version that works. Timeboxes are hard limits: if a step overruns, cut scope, don't extend.

### C1 — Phase 3: calculators + auditor (timebox 2.5 h)
Approved plan. Build checks in this order and stop adding checks at the timebox:
1. claim_vegan, claim_sugar, allergen_may_contain
2. nutrient_order, calories, serving_math
3. net_qty_pdp, hidden_content, spec_diff
4. percent_dv, manufacturer, foreign_format (only if time remains)
Severity: ERROR only for deterministic logic/math contradictions; checks resting on an unverified regulatory rule are WARNING ("rule unverified"); anything resting on AI_SUGGESTED / AMBIGUOUS / assumed input is REVIEW.

### C2 — Phase 4: email → changes → impacts → questions → brief (timebox 5 h) — THE CORE
- `email_parser.py` (LLM, JSON schema): each requested change with its verbatim email quote; flag vague instructions.
- `impact_engine.py` + `rules/impacts.yaml`: dependency rules:
  - net weight → every net-quantity statement, US-unit conversion (calculator), servings, per-container nutrition, IDs containing the weight, carton size question;
  - ingredient change → ingredient list text, order by weight, percentage question, allergen statement, vegan/dietary claims, sugar claims, sweetener field, nutrition values (NEEDS_ANSWER, never invented);
  - marketing copy → exact replacement text, matched by the **quoted text**, never by kind alone;
  - barcode → explicit placeholder row "awaiting GS1".
- One LLM "what else could this affect?" pass over the pack model → extra rows tagged AI_SUGGESTED, passed through the Phase 2 sanity guards.
- Conflicts: auditor findings touched by a change appear in that row's reason (e.g. removing honey resolves the vegan conflict; date syrup keeps "No Added Sugar" false).
- `questions.py`: every missing input → one clear question with why it is needed and which rows it unblocks; pre-fill anything derivable; answers re-run affected impacts.
- `brief_builder.py`: rows with the exact columns `Element | Current value on artwork | New value | Location on artwork | Reason for change | Source`, plus confidence (CERTAIN / AI_SUGGESTED / NEEDS_ANSWER) and status; separate do-not-change list.
- CLI `make brief` prints the brief table, questions and do-not-change list.

### C3 — Mini evaluation (timebox 1.5 h)
Not the full harness. 4 fixture emails: the sample, weight-only, ingredient swap that adds an allergen, vague email ("make it healthier"). Draft expected rows marked `needs_human_review: true` (I check them). `make eval` prints recall, unexpected rows, questions asked, and untraceable-number count (must be 0). The numbers go in the README and pitch.

### C4 — Simple UI in Streamlit (timebox 3.5 h)
Streamlit, not React (React UI is deferred). One page:
1. Inputs: sample preloaded; optional upload of artwork PDF, content sheet, email text box.
2. "Analyze" with visible progress steps.
3. Left: carton render with numbered boxes for brief rows. Right: brief table (st.data_editor) with accept / edit / reject per row and "Accept all CERTAIN rows".
4. Questions panel above the table (one screen, pre-filled where derivable); answering updates rows.
5. Expanders: "Pre-existing issues on current artwork" (auditor findings with evidence) and "Do not change".
6. Download buttons for the exports from C5.
Must run from cache with OFFLINE=1.

### C5 — Exports (timebox 1.5 h)
- `annotated_pdf.py`: copy of the original PDF with numbered boxes matching brief rows, colour by confidence, **as real PDF annotations** (comments visible in Acrobat/Illustrator), plus a legend page.
- `xlsx_export.py`: sheets for brief, do-not-change, questions/answers, pre-existing issues.

### C6 — Submission pack (timebox 2 h)
- LLM cache warmed for the 4 fixture emails; `make demo` runs fully offline; analyze < 10 s from cache.
- `docs/architecture.md` with a mermaid diagram (also export a PNG for the submission).
- README: problem, approach, architecture, models and tech used, how to run, eval numbers, limitations (from docs/limitations.md).
- Commit the `data/` sample inputs and the LLM cache for the fixture emails (after checking the cache holds no
  secrets) so `make demo` works from a fresh clone.
- `docs/demo_script.md`: a script under 2 minutes (target 110 s): sample email → questions → brief → pre-existing issues → annotated PDF.
- I record the video myself.

---

## DEFERRED — do NOT start unless I explicitly name the phase

These are campus-round upgrades if we are shortlisted. Keep the architecture compatible with them, but build nothing for them now.

### D0 — Upload of artwork and content sheet in the UI (cut from C4)
C4 runs the sample artwork and sheet; only the email is editable.

### D1 — Full evaluation harness (was Phase 5)
At least 12 fixture emails (add: claim removal, marketing copy only, contradictory email, email referencing something not on the pack, multi-change, metric-only, two of your own). Same metrics as C3, plus a results chart.

### D2 — React UI + FastAPI (was Phase 6)
FastAPI endpoints /analyze, /answer, /row/{id}, /export/{format}, /render. React UI with click-to-zoom artwork viewer and the same panels as C4.

### D3 — HTML/PDF printable brief (rest of Phase 7)
Header (product, date, requested by, source email), table, do-not-change list, open items.

### D4 — In-place preview + copy-fit (was Phase 8; CLAUDE.md extended features 1–2)
Redraw changed text in place with the PDF's font, size and colour; hatched TBD boxes for unknown values; before/after slider; copy-fit measured with real font metrics (fits / overflows by X% / needs N lines / size that would fit).

### D5 — Task board + verify revision mode (was Phase 9; items 3–4)
Cards from accepted rows. Script to generate a v2 PDF applying every change except one. Verify mode re-extracts v2 and marks done / missed / unexpected / protected-element-changed; moves cards.

### D6 — PDF markup input + scoped suggester (was Phase 10; items 5–6)
Read annotations, map them to elements, merge with email changes. Suggester only for copy-fit failures and auditor findings.

### D7 — OCR fallback (was Phase 11; item 7)
OCR only regions with no text layer; lower confidence. Test with a rasterized copy of the sample.

### D8 — 3D carton (was Phase 12; item 8)
three.js fold from panel polygons, textures from current/preview render, markers, toggle.

### D9 — Honest charts (item 9)
Revision-history chart and eval-results chart only.

If any deferred work threatens the stability of the critical path, stop and tell me. A working core beats extra features.
