import { Suspense, lazy, useEffect, useMemo, useState } from "react";
import { api } from "../api.js";
import Overlay from "./Overlay.jsx";

const Carton3D = lazy(() => import("./Carton3D.jsx")); // three.js loads only when the 3D view opens

// what each highlight colour tells the designer
const TONES = {
  ok: { label: "Set the new text: it fits", colour: "#009fe3" },
  tight: { label: "Fits only at a smaller size", colour: "#c9a400" },
  problem: { label: "Does not fit: needs more room", colour: "#e6007e" },
  remove: { label: "Remove", colour: "#e30613" },
  open: { label: "Value still open: leave a placeholder", colour: "#ffd200", text: "#1d232b" },
  check: { label: "Check by hand", colour: "#4b5563" },
};

function instruction(item) {
  if (item.mode === "replace") return `Set “${item.new}”`;
  if (item.mode === "remove") return `Remove “${item.current}”`;
  if (item.mode === "placeholder") return `Leave a placeholder (${item.label.split(":").slice(1).join(":").trim()})`;
  return item.label ? `Check: ${item.label.split(":").slice(1).join(":").trim()}` : "Check by hand";
}

export default function Preview({ snap, onSeen }) {
  const [data, setData] = useState(null);
  const [view, setView] = useState("flat");
  const [error, setError] = useState(null);
  const [active, setActive] = useState(null);
  const [only, setOnly] = useState(false);
  const stamp = useMemo(() => snap.rows.map((r) => `${r.n}${r.new}${r.status}`).join("|"), [snap.rows]);

  useEffect(() => {
    let live = true;
    setError(null);
    api
      .preview(snap.id)
      .then((d) => {
        if (!live) return;
        setData({ ...d, stamp: Date.now() });
        onSeen?.();
      })
      .catch((e) => live && setError(e.message));
    return () => {
      live = false;
    };
    // onSeen only marks the step done; it must not reload the preview
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [snap.id, stamp]);

  if (error) return <p className="notice bad">{error}</p>;
  if (!data)
    return (
      <div className="registering">
        <div className="plates">
          <span />
          <span />
          <span />
          <span />
        </div>
        <h3>Drawing the brief onto the artwork</h3>
      </div>
    );

  const items = data.items.filter((i) => !only || ["problem", "tight", "open"].includes(i.tone));
  const boxes = items.map((i) => ({
    id: i.id,
    bbox: i.bbox,
    pin: i.id,
    pinColour: TONES[i.tone].colour,
    pinText: TONES[i.tone].text,
    className: `hl ${i.tone}`,
    title: `${i.id}. ${instruction(i)}${i.fit ? ` — ${i.fit.summary}` : ""}`,
  }));
  const tonesUsed = [...new Set(data.items.map((i) => i.tone))];
  const attention = data.items.filter((i) => i.tone === "problem" || i.tone === "tight");
  const focusItem = data.items.find((i) => i.id === active);
  const focus = focusItem ? focusItem.bbox : null;

  return (
    <section className="stack">
      <div className="toolbar">
        <div>
          <h2>Before and after</h2>
          <p className="muted" style={{ marginTop: "0.3rem", maxWidth: "70ch" }}>
            The brief drawn onto the artwork, in the pack's own font where the PDF allows. Every highlight is one
            instruction for the designer below. A mock-up: not print-ready.
          </p>
        </div>
        <div className="spacer" />
        {data.carton.ok && (
          <div className="seg" role="group" aria-label="View">
            <button aria-pressed={view === "flat"} onClick={() => setView("flat")}>
              Flat proofs
            </button>
            <button aria-pressed={view === "3d"} onClick={() => setView("3d")}>
              3D carton
            </button>
          </div>
        )}
        <label className="check">
          <input type="checkbox" checked={only} onChange={(e) => setOnly(e.target.checked)} />
          Only what needs attention
        </label>
      </div>

      {attention.length > 0 && (
        <p className="notice">
          {attention.length === 1 ? "One change does" : `${attention.length} changes do`} not fit the old space at
          the original size: instruction {attention.map((i) => i.id).join(", ")}. Click one to zoom both proofs to it.
        </p>
      )}

      <div className="legend" style={{ marginTop: 0 }}>
        {tonesUsed.map((t) => (
          <span key={t}>
            <i style={{ borderColor: TONES[t].colour }} />
            {TONES[t].label}
          </span>
        ))}
      </div>

      {view === "3d" && data.carton.ok ? (
        <Suspense fallback={<p className="faint">Loading the 3D view…</p>}>
          <Carton3D
            carton={data.carton}
            page={data.page}
            items={items}
            tones={TONES}
            active={active}
            onPick={(id) => setActive((a) => (a === id ? null : id))}
            srcBefore={api.url.preview(snap.id, "before", data.stamp)}
            srcAfter={api.url.preview(snap.id, "after", data.stamp)}
          />
        </Suspense>
      ) : (
        <>
      <div className="zoom-bar">
        <span className="faint">
          {focusItem
            ? `Both proofs zoomed to instruction ${focusItem.id}: ${focusItem.element}`
            : "Click a highlight or an instruction to zoom both proofs to it."}
        </span>
        <div className="spacer" />
        {focusItem && (
          <button className="btn small" onClick={() => setActive(null)}>
            Show the whole pack
          </button>
        )}
      </div>
      <div className="proofs">
        <figure>
          <figcaption>
            Before <span className="faint">the artwork as it is</span>
          </figcaption>
          <Overlay
            focus={focus}
            src={api.url.preview(snap.id, "before", data.stamp)}
            page={data.page}
            boxes={boxes}
            activeId={active}
            onPick={setActive}
            dim
            alt="The artwork before the changes"
          />
        </figure>
        <figure>
          <figcaption>
            After <span className="faint">the brief applied</span>
          </figcaption>
          <Overlay
            focus={focus}
            src={api.url.preview(snap.id, "after", data.stamp)}
            page={data.page}
            boxes={boxes}
            activeId={active}
            onPick={setActive}
            dim
            alt="The artwork after the changes, as a mock-up"
          />
        </figure>
      </div>
        </>
      )}

      <div>
        <h3 style={{ marginTop: "0.6rem" }}>For the designer</h3>
        <div className="guide">
          {items.map((i) => (
            <button
              key={i.id}
              className="step-card"
              aria-pressed={active === i.id}
              onClick={() => {
                setActive(active === i.id ? null : i.id);
                const top = document.querySelector(".proofs, .carton");
                if (top) window.scrollTo({ top: top.offsetTop - 120, behavior: "smooth" });
              }}
            >
              <span className={`badge tone-${i.tone}`}>{i.id}</span>
              <span>
                <strong>{instruction(i)}</strong>
                <span className="what" style={{ display: "block" }}>
                  {i.element}
                  {i.rows.length ? `, row ${i.rows.join(", ")}` : ""}
                  {i.mode === "replace" && i.current && i.current !== i.new ? `. Was “${i.current}”` : ""}
                </span>
                {i.fit && (
                  <span
                    className="fit"
                    style={{
                      display: "block",
                      color: i.fit.status === "OVERFLOW" ? "var(--magenta)" : i.fit.status === "FITS" ? "var(--ok)" : "#8a6d00",
                    }}
                  >
                    {i.fit.summary.charAt(0).toUpperCase() + i.fit.summary.slice(1)}
                  </span>
                )}
                {!i.fit && i.note && (
                  <span className="fit faint" style={{ display: "block" }}>
                    {i.note}
                  </span>
                )}
              </span>
            </button>
          ))}
        </div>
        {data.not_drawn.length > 0 && (
          <div className="sheet pad" style={{ marginTop: "0.9rem" }}>
            <h3>New elements to place</h3>
            <ul className="checklist" style={{ marginTop: "0.4rem" }}>
              {data.not_drawn.map((n) => (
                <li key={n.row}>
                  <span className="swatch" style={{ background: "var(--magenta)" }} />
                  <span>
                    Row {n.row}, {n.element}: {n.why}. The designer chooses the position.
                  </span>
                </li>
              ))}
            </ul>
          </div>
        )}
      </div>
    </section>
  );
}
