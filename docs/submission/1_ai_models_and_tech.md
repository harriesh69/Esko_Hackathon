# AI models and technologies

## AI model

**Google Gemini (`gemini-3.8-flash`)** is the only AI model, and it does three jobs:

1. **Reads the change request.** It turns a casual email into a list of structured changes (weight, ingredient swap, new copy, barcode). Python then rejects any quote, word or number the model returns that is not in the email itself.
2. **Classifies artwork elements the rules cannot place,** such as logos and certification marks, from text and small image crops. These come back marked `AI_SUGGESTED`, and a person must confirm them.
3. **Suggests what else a change might affect.** These also come back marked `AI_SUGGESTED`.

The model never writes a number. Every value in the brief is copied from the email, the artwork, the content sheet or the user's answer, or is calculated in Python (for example 600 g = 21.16 oz). The evaluation counts any number that cannot be traced to one of these sources; that count is 0.

Every row carries a confidence level:
- `CERTAIN`: arithmetic or a fixed rule
- `AI_SUGGESTED`: the model inferred it, so a person confirms it
- `NEEDS_ANSWER`: only a person knows it, so the tool asks

Model answers are cached on disk. With `OFFLINE=1` the app runs from the cache alone, so the demo works without an API key or internet. A spend cap stops live calls at a set budget.

## Parts that use no AI

- **Copy-fit check:** measures whether new text fits the old space in the pack's own font, at or above the legal minimum type size (21 CFR 101.7(i) for net quantity).
- **Before/after mock-up:** draws the brief onto the artwork PDF.
- **Verify mode:** compares the designer's version 2 PDF against the approved brief, row by row.
- **Marked-up PDF input:** reads strike-outs, highlights and sticky notes by rules. Only free-form comments go to the model.

## Technologies

| Area | Tools |
|---|---|
| PDF reading and drawing | PyMuPDF, pikepdf (layers, text with positions, redaction, embedded fonts) |
| Geometry | shapely (dieline panels, what is visible on the printed pack) |
| Barcode | zxing-cpp |
| Content sheet and export | openpyxl (Excel), PyMuPDF (annotated PDF with real PDF comments) |
| Data models | pydantic |
| Backend | Python 3.11+, FastAPI, uvicorn |
| Frontend | React 18, Vite |
| 3D carton | Three.js, folded from the panel sizes detected on the dieline |
| Email files | Python standard `email` library (.eml with attachments) |
| Testing | pytest (297 tests), Puppeteer browser tests, an evaluation harness with held-out emails |
