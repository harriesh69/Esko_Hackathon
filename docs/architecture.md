# Architecture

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

- The web app is FastAPI (`esko_brief/api/`) serving a React build (`web/dist`). The 3D carton is Three.js, folded from the panels found on the dieline (`esko_brief/preview/carton.py`).
- Verify (`esko_brief/verify/`) and copy-fit (`esko_brief/preview/copyfit.py`) use no model.
- All model calls go through `esko_brief/llm/client.py` (JSON-schema output, disk cache, budget cap).
- Gemini is called in three places: `pipeline/email_parser.py`, `model/element_llm.py` (leftover elements and marks) and `pipeline/proposer.py`.
- `pipeline/auditor.py` checks the current artwork independently of the email; the impact rules also use it.
