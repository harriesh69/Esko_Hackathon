# Architecture and flow

![Architecture](architecture.png)

## Flow chart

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

## What each part does

| Step | Part | AI used? |
|---|---|---|
| 1 | **Pack model:** reads the artwork PDF into layers, positioned text, dieline panels, barcode and printed visibility | No |
| 2 | **Sheet reader:** reads the content sheet | No |
| 3 | **Read the request:** email text or .eml through Gemini; comments on a marked-up PDF by rules | Gemini for free text |
| 4 | **Classify elements:** rules first, Gemini for the rest as `AI_SUGGESTED` | Partly |
| 5 | **Auditor:** issues already on the pack | No |
| 6 | **Impact engine:** rules and Python calculators turn each change into rows, and ask questions for missing facts | No |
| 7 | **Revision brief:** rows, questions, do-not-change list | No |
| 8 | **Web app (FastAPI + React):** questions three at a time, review with the artwork overlay | No |
| 9 | **Preview:** before/after mock-up, copy-fit at the legal minimum size, 3D carton | No |
| 10 | **Exports:** annotated PDF and Excel brief | No |
| 11 | **Verify:** checks the designer's version 2 against the approved brief | No |

The dotted lines are the model cache: with `OFFLINE=1`, every model answer comes from disk, so the demo runs without a key.
