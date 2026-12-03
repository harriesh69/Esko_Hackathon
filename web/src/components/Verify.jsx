import { useRef, useState } from "react";
import { api } from "../api.js";

const STATUS = { FAIL: "Fail", WARN: "Check", PASS: "Pass", NOT_CHECKED: "Not checked" };

function Finding({ c }) {
  return (
    <div className={`finding ${c.status}`}>
      <span className="status">{STATUS[c.status]}</span>
      <div>
        <strong>
          {c.what === "unexpected change" ? "Text changed that the brief does not mention" : c.what === "do not change" ? "Should not have changed" : `Row ${c.row}`}
          {": "}
          {c.element}
        </strong>
        <dl>
          <dt>Expected</dt>
          <dd>{c.expected}</dd>
          {c.found && (
            <>
              <dt>Found</dt>
              <dd>{c.found}</dd>
            </>
          )}
          {c.detail && (
            <>
              <dt>Note</dt>
              <dd>{c.detail}</dd>
            </>
          )}
        </dl>
      </div>
    </div>
  );
}

export default function Verify({ snap, onSeen }) {
  const input = useRef(null);
  const [file, setFile] = useState(null);
  const [result, setResult] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const [showPassed, setShowPassed] = useState(false);

  const run = async (f) => {
    setBusy(true);
    setError(null);
    try {
      setResult(await api.verify(snap.id, f));
      onSeen?.();
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  };

  const issues = result ? result.checks.filter((c) => c.status === "FAIL" || c.status === "WARN") : [];
  const rest = result ? result.checks.filter((c) => c.status === "PASS" || c.status === "NOT_CHECKED") : [];
  const verdict = !result ? null : result.counts.FAIL ? "bad" : result.counts.WARN ? "warn" : "good";

  return (
    <section className="stack">
      <div>
        <h2>Check version 2</h2>
        <p className="muted" style={{ marginTop: "0.3rem", maxWidth: "70ch" }}>
          When the designer sends the revised artwork, check it against this brief: every new value where the old one
          was, the old values gone, the do-not-change elements untouched, the barcode, and no other text changed. No
          model is used.
        </p>
      </div>
      <div className="row">
        <label className="btn">
          <input
            ref={input}
            type="file"
            accept="application/pdf,.pdf"
            style={{ display: "none" }}
            onChange={(e) => setFile(e.target.files[0] || null)}
          />
          {file ? file.name : "Choose version 2 (PDF)"}
        </label>
        <button className="btn primary" disabled={!file || busy} onClick={() => run(file)}>
          Check version 2
        </button>
        <span className="faint">or</span>
        <button className="btn" disabled={busy} onClick={() => run(null)}>
          Make a demo version 2 with three planted mistakes
        </button>
      </div>
      {busy && <p className="faint">Checking every row and element…</p>}
      {error && <p className="notice bad">{error}</p>}

      {result && (
        <>
          <div className="verdict">
            <span className={`stamp ${verdict}`}>
              {verdict === "bad" ? "Not ready" : verdict === "warn" ? "Review" : "Matches"}
            </span>
            <div>
              <strong>
                {result.counts.FAIL} to fix, {result.counts.WARN} to check, {result.counts.PASS} passed,{" "}
                {result.counts.NOT_CHECKED} not checkable on the artwork
              </strong>
              {result.planted.length > 0 && (
                <p className="faint" style={{ marginTop: "0.25rem" }}>
                  Planted in the demo version 2: {result.planted.join("; ")}.
                  {result.net_weight_open &&
                    " The net weight is still open in this brief, so its planted mistake is not checked."}
                </p>
              )}
              {!result.same_page_size && (
                <p className="faint">The two versions have different page sizes: positions were compared as they are.</p>
              )}
            </div>
            <div className="spacer" />
            <a className="btn" href={api.url.verifyPdf(snap.id)}>
              Download the marked-up version 2
            </a>
          </div>
          <div className="findings">
            {issues.map((c, k) => (
              <Finding key={`i${k}`} c={c} />
            ))}
          </div>
          <button className="btn quiet small" onClick={() => setShowPassed(!showPassed)}>
            {showPassed ? "Hide" : "Show"} the {rest.length} passed and not-checked items
          </button>
          {showPassed && (
            <div className="findings">
              {rest.map((c, k) => (
                <Finding key={`r${k}`} c={c} />
              ))}
            </div>
          )}
        </>
      )}
    </section>
  );
}
