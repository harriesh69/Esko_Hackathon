import { useEffect, useState } from "react";
import { api } from "../api.js";
import Overlay from "./Overlay.jsx";

const PIN = { CERTAIN: "#000000", AI_SUGGESTED: "#009fe3", NEEDS_ANSWER: "#e6007e" };
const CONF = { CERTAIN: "Certain", AI_SUGGESTED: "AI suggested", NEEDS_ANSWER: "Needs answer" };
const FILTERS = [
  ["todo", "To decide"],
  ["done", "Decided"],
  ["all", "All"],
];

const decisionClass = (d) => (d.startsWith("Left") ? "Left" : d);

function RowDetail({ row, busy, onDecide }) {
  const [value, setValue] = useState(row.new);
  useEffect(() => {
    setValue(row.new);
  }, [row.key, row.new]);
  return (
    <div className="rowdetail">
      <dl>
        <dt>Current</dt>
        <dd>{row.current}</dd>
        <dt>Location</dt>
        <dd>{row.location}</dd>
        <dt>Why</dt>
        <dd>{row.reason}</dd>
        <dt>Source</dt>
        <dd>{row.source.replaceAll("; ", "\n")}</dd>
      </dl>
      <form
        className="field"
        onSubmit={(e) => {
          e.preventDefault();
          onDecide(row.key, "accept", value);
        }}
      >
        <input value={value} onChange={(e) => setValue(e.target.value)} aria-label="New value" />
        <button className="btn primary" disabled={busy}>
          {value.trim() !== row.new ? "Save my value" : "Accept"}
        </button>
      </form>
      <div className="row">
        <button className="btn small" disabled={busy} onClick={() => onDecide(row.key, "defer")}>
          Leave for the designer
        </button>
        <button className="btn small" disabled={busy} onClick={() => onDecide(row.key, "reject")}>
          Reject
        </button>
        {row.status !== "PENDING" && (
          <button className="btn quiet small" disabled={busy} onClick={() => onDecide(row.key, "reset")}>
            Undo decision
          </button>
        )}
      </div>
    </div>
  );
}

export default function Review({ snap, busy, problem, onDecide, onAcceptCertain, onFinalise, onOpenIssues }) {
  const [selected, setSelected] = useState(null);
  const [filter, setFilter] = useState("todo");
  const rows = snap.rows;
  const decided = rows.filter((r) => r.status !== "PENDING").length;
  const shown = rows.filter((r) => filter === "all" || (filter === "todo") === (r.status === "PENDING"));
  const certainOpen = rows.filter((r) => r.confidence === "CERTAIN" && r.status === "PENDING").length;
  const offArtwork = rows.filter((r) => r.boxes.length === 0 && r.status !== "REJECTED");

  const boxes = rows.flatMap((r) =>
    r.status === "REJECTED"
      ? []
      : r.boxes.map((b) => ({
          id: r.key,
          bbox: b.bbox,
          pin: r.n,
          pinColour: PIN[r.confidence],
          className: `box ${r.confidence}${b.visible ? "" : " hidden"}${r.status !== "PENDING" ? " decided" : ""}`,
          activeClass: "selected",
          title: `${r.n}. ${r.element}: ${r.current} → ${r.new}`,
        })),
  );

  const focusRow = rows.find((r) => r.key === selected && r.boxes.length);
  const focus = focusRow ? focusRow.boxes[0].bbox : null;

  const pick = (key) => {
    setSelected(key);
    const row = rows.find((r) => r.key === key);
    if (row && filter !== "all" && (filter === "todo") !== (row.status === "PENDING")) setFilter("all");
    requestAnimationFrame(() => document.getElementById(`row-${key}`)?.scrollIntoView({ block: "nearest" }));
  };

  return (
    <div className="review">
      <div className="proof">
        <div className="zoom-bar">
          <span className="faint">
            {focusRow ? `Zoomed to row ${focusRow.n}: ${focusRow.element}` : "Click a box or a row to zoom in."}
          </span>
          <div className="spacer" />
          {focusRow && (
            <button className="btn small" onClick={() => setSelected(null)}>
              Show the whole pack
            </button>
          )}
        </div>
        <Overlay
          focus={focus}
          src={api.url.artwork(snap.id)}
          page={snap.page}
          boxes={boxes}
          activeId={selected}
          onPick={pick}
          alt="The current artwork with a numbered box on every element that changes"
        />
        <div className="legend">
          <span>
            <i style={{ borderColor: "var(--key)" }} />
            Certain
          </span>
          <span>
            <i style={{ borderColor: "var(--magenta)" }} />
            Needs answer
          </span>
          <span>
            <i style={{ borderColor: "var(--cyan)" }} />
            AI suggested
          </span>
          <span>
            <i style={{ borderColor: "var(--ok)", background: "rgba(31,157,85,.15)" }} />
            Decided
          </span>
          <span>Dashed: hidden on the printed pack</span>
        </div>
        {offArtwork.length > 0 && (
          <p className="faint" style={{ marginTop: "0.6rem" }}>
            Not on the artwork (content sheet or new elements): {offArtwork.map((r) => r.n).join(", ")}
          </p>
        )}
      </div>

      <div>
        <div className="toolbar">
          <h2 style={{ fontSize: "1.35rem" }}>Revision brief</h2>
          <div className="spacer" />
          <button className="btn" disabled={busy || certainOpen === 0} onClick={onAcceptCertain}>
            Accept all {certainOpen > 0 ? certainOpen : ""} certain rows
          </button>
        </div>
        <div className="toolbar">
          <div className="meter" style={{ flex: 1 }}>
            <span style={{ width: `${(decided / rows.length) * 100}%`, background: "var(--ok)" }} />
          </div>
          <span className="faint">
            {decided} of {rows.length} decided
          </span>
          <div className="filters" role="group" aria-label="Show rows">
            {FILTERS.map(([id, label]) => (
              <button key={id} aria-pressed={filter === id} onClick={() => setFilter(id)}>
                {label}
              </button>
            ))}
          </div>
        </div>

        {snap.warnings.map((w) => (
          <p key={w} className="notice" style={{ marginBottom: "0.6rem" }}>
            {w}
          </p>
        ))}
        {problem && (
          <p className="notice bad" style={{ marginBottom: "0.6rem" }}>
            {problem}
          </p>
        )}

        {shown.length === 0 ? (
          <div className="sheet pad">
            <p className="muted">
              {filter === "todo" ? "Every row has a decision. Finalise the brief below." : "No rows here yet."}
            </p>
          </div>
        ) : (
          <ul className="rows">
            {shown.map((r) => (
              <li key={r.key} id={`row-${r.key}`} className={`rowitem${selected === r.key ? " open" : ""}`}>
                <button onClick={() => setSelected(selected === r.key ? null : r.key)} aria-expanded={selected === r.key}>
                  <span className={`n ${r.confidence}`} title={CONF[r.confidence]}>
                    {r.n}
                  </span>
                  <span className="rowtext">
                    <strong>{r.element}</strong>
                    <span className="change">
                      <del>{r.current}</del> <ins>{r.new}</ins>
                    </span>
                  </span>
                  <span className={`decision ${decisionClass(r.decision)}`}>{r.decision}</span>
                </button>
                {selected === r.key && <RowDetail row={r} busy={busy} onDecide={onDecide} />}
              </li>
            ))}
          </ul>
        )}

        <div className="finalise">
          {snap.progress.finalised ? (
            <strong style={{ color: "var(--ok)" }}>Brief finalised.</strong>
          ) : (
            <button className="btn primary" disabled={busy || !snap.progress.can_finalise} onClick={onFinalise}>
              Finalise the brief
            </button>
          )}
          {!snap.progress.can_finalise && (
            <span className="faint">{snap.progress.rows_open} rows still need a decision.</span>
          )}
          <div className="spacer" />
          <a className="btn small" href={api.url.export(snap.id, "pdf")}>
            Annotated PDF{snap.progress.finalised ? "" : " (draft)"}
          </a>
          <a className="btn small" href={api.url.export(snap.id, "xlsx")}>
            Spreadsheet{snap.progress.finalised ? "" : " (draft)"}
          </a>
          <button className="btn quiet small" onClick={onOpenIssues}>
            Issues on the current pack ({snap.metrics.findings})
          </button>
        </div>
      </div>
    </div>
  );
}
