# Future ideas

## Next to build

- **Upload any artwork and content sheet in the web app.** Today the app uses the sample artwork and sheet unless a saved .eml attaches its own; the command line already takes any files.
- **Run the unseen holdout set live.** Eight more test emails (h5 to h12) are written but not yet scored, because they need one live model run.
- **Connect to Gmail or Outlook.** Pick the change request straight from the inbox instead of saving an .eml file.
- **Host it online** so anyone can open a link. The Dockerfile for Hugging Face Spaces is already in the repo.
- **A task board for the designer:** each instruction as a card to tick off, linked to the verify results.
- **A printable HTML or PDF brief** in addition to the annotated artwork and the Excel file.

## Making it more accurate

- **Check every rule against the regulations.** The label rules (21 CFR citations, Daily Values) were written from model knowledge and are marked unverified; they should be checked against eCFR.
- **OCR for outlined text.** Text converted to shapes is invisible to the tool today; it is flagged but not read.
- **Order ingredients by weight** automatically when one changes, instead of asking the user to confirm the position.
- **Broader matching of requests,** so "sweetener" finds "honey", and two requests on the same line merge into one row.
- **Real version-2 files for verify.** The verify test uses synthetic revisions with planted mistakes; real designer revisions would test it properly.
- **More regions and pack types:** EU labelling rules, multi-page PDFs, and shapes other than a folding carton.

## Bigger ideas

- **A plug-in for Esko WebCenter or Illustrator,** so the brief and the verify check run where designers already work.
- **Learn from decisions.** Rows the reviewer often edits or rejects show where the rules need work.
- **Charts for the brand team:** how many changes each request causes and which kinds most often need a question.
