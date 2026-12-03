import { useEffect, useRef, useState } from "react";
import { api } from "../api.js";

const SOURCES = [
  { id: "text", title: "Email text", hint: "Paste the change request" },
  { id: "eml", title: "Saved email", hint: ".eml from Gmail or Outlook, with attachments" },
  { id: "markup", title: "Marked-up PDF", hint: "The artwork with comments on it" },
];

const STEPS = ["Reading the artwork layers", "Finding panels and elements", "Reading the request", "Working out what changes"];

function Drop({ accept, file, onFile, children }) {
  const input = useRef(null);
  const [over, setOver] = useState(false);
  return (
    <label
      className={`drop${over ? " over" : ""}`}
      onDragOver={(e) => {
        e.preventDefault();
        setOver(true);
      }}
      onDragLeave={() => setOver(false)}
      onDrop={(e) => {
        e.preventDefault();
        setOver(false);
        if (e.dataTransfer.files[0]) onFile(e.dataTransfer.files[0]);
      }}
    >
      <input ref={input} type="file" accept={accept} onChange={(e) => onFile(e.target.files[0] || null)} />
      {file ? (
        <>
          <strong>{file.name}</strong>
          <span className="faint">{(file.size / 1024 / 1024).toFixed(1)} MB. Click to choose another file.</span>
        </>
      ) : (
        children
      )}
    </label>
  );
}

export function Analysing() {
  const [k, setK] = useState(0);
  useEffect(() => {
    const t = setInterval(() => setK((v) => Math.min(v + 1, STEPS.length - 1)), 1600);
    return () => clearInterval(t);
  }, []);
  return (
    <div className="registering" role="status" aria-live="polite">
      <div className="plates">
        <span />
        <span />
        <span />
        <span />
      </div>
      <h3>{STEPS[k]}</h3>
      <p className="faint">The first analysis of an artwork takes longest; samples are cached.</p>
    </div>
  );
}

export default function Request({ onStart, error, live }) {
  const [source, setSource] = useState("text");
  const [text, setText] = useState("");
  const [eml, setEml] = useState(null);
  const [pdf, setPdf] = useState(null);
  const [useSheet, setUseSheet] = useState(true);

  useEffect(() => {
    api.sampleEmail().then((r) => setText(r.text)).catch(() => {});
  }, []);

  return (
    <>
      <section className="intro">
        <div>
          <h2>Turn a change request into a revision brief the designer can work from.</h2>
          <p>
            The tool reads the request, the print-ready artwork and the content sheet, works out every element that
            has to change, including the ones the request only implies, and asks you only what it cannot work out.
          </p>
        </div>
        <div className="sheet pad">
          <h3>How rows are marked</h3>
          <ul className="checklist" style={{ marginTop: "0.5rem" }}>
            <li>
              <span className="swatch" style={{ background: "var(--key)" }} />
              <span>
                <b>Certain</b>: copied from the inputs or computed in code
              </span>
            </li>
            <li>
              <span className="swatch" style={{ background: "var(--magenta)" }} />
              <span>
                <b>Needs your answer</b>: a fact only you or the brand team know
              </span>
            </li>
            <li>
              <span className="swatch" style={{ background: "var(--cyan)" }} />
              <span>
                <b>AI suggested</b>: a guess to confirm; the model never writes a number
              </span>
            </li>
          </ul>
        </div>
      </section>

      <div className="sources" role="group" aria-label="Request type">
        {SOURCES.map((s) => (
          <button key={s.id} className="source" aria-pressed={source === s.id} onClick={() => setSource(s.id)}>
            <strong>{s.title}</strong>
            <span>{s.hint}</span>
          </button>
        ))}
      </div>
      <div className="source-body stack">
        {source === "text" && (
          <>
            <textarea
              className="email"
              value={text}
              onChange={(e) => setText(e.target.value)}
              aria-label="Change request email"
            />
            <div className="row">
              <button className="btn primary" disabled={!text.trim()} onClick={() => onStart({ kind: "text", text })}>
                Analyse this email
              </button>
              <span className="faint">
                Runs on the sample artwork and content sheet.{" "}
                {live ? "Any email works." : "Offline: only the sample email is cached."}
              </span>
            </div>
          </>
        )}
        {source === "eml" && (
          <>
            <Drop accept=".eml,message/rfc822" file={eml} onFile={setEml}>
              <strong>Drop a saved email here, or click to choose one</strong>
              <span className="faint">
                Gmail: open the message, then More, Download message. An attached artwork PDF and content sheet are
                used too.
              </span>
            </Drop>
            <div className="row">
              <button className="btn primary" disabled={!eml} onClick={() => onStart({ kind: "eml", file: eml })}>
                Analyse this email
              </button>
              <button className="btn" onClick={() => onStart({ kind: "sample_eml" })}>
                Use the sample email file
              </button>
              <a className="btn quiet" href={api.url.sampleEml}>
                Download the sample .eml
              </a>
            </div>
          </>
        )}
        {source === "markup" && (
          <>
            <Drop accept="application/pdf,.pdf" file={pdf} onFile={setPdf}>
              <strong>Drop the marked-up artwork PDF here, or click to choose it</strong>
              <span className="faint">
                Strike-outs with the new text, highlights with a note, sticky notes. Acrobat, Edge and Preview all work.
              </span>
            </Drop>
            <label className="check">
              <input type="checkbox" checked={useSheet} onChange={(e) => setUseSheet(e.target.checked)} />
              Also compare with the sample content sheet
            </label>
            <div className="row">
              <button
                className="btn primary"
                disabled={!pdf}
                onClick={() => onStart({ kind: "markup", file: pdf, useSheet })}
              >
                Analyse this PDF
              </button>
              <button className="btn" onClick={() => onStart({ kind: "sample_markup", useSheet })}>
                Use the demo marked-up PDF
              </button>
              <a className="btn quiet" href={api.url.sampleMarkup}>
                Download the demo PDF
              </a>
            </div>
          </>
        )}
        {error && <p className="notice bad">{error}</p>}
      </div>
    </>
  );
}
