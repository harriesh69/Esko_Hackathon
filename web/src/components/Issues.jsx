export default function Issues({ snap, onClose }) {
  return (
    <>
      <div className="drawer-back" onClick={onClose} />
      <aside className="drawer" role="dialog" aria-label="Issues on the current pack">
        <div className="row">
          <h2 style={{ fontSize: "1.3rem" }}>Issues on the current pack</h2>
          <div className="spacer" />
          <button className="btn quiet small" onClick={onClose}>
            Close
          </button>
        </div>
        <p className="muted" style={{ margin: "0.4rem 0 0.8rem" }}>
          Found on the artwork as it is today, before reading the request. {snap.metrics.severity}.
        </p>
        {snap.findings.map((f, k) => (
          <div key={k} className="issue">
            <p>
              <span className={`sev ${f.severity}`}>{f.severity.toLowerCase()}</span>
              <strong>{f.title}</strong>
            </p>
            <p className="muted" style={{ marginTop: "0.3rem", fontSize: "0.92rem" }}>
              {f.explanation}
            </p>
            {f.rule && (
              <p className="faint">
                {f.rule}
                {f.verified ? "" : ", not yet verified"}
              </p>
            )}
          </div>
        ))}
        <h3 style={{ marginTop: "1.5rem" }}>Do not change ({snap.do_not_change.length})</h3>
        <ul className="checklist" style={{ marginTop: "0.4rem" }}>
          {snap.do_not_change.map((k, i) => (
            <li key={i}>
              <span className="swatch" style={{ background: "var(--ok)" }} />
              <span>
                <b>{k.element}</b>: {k.text}
              </span>
            </li>
          ))}
        </ul>
      </aside>
    </>
  );
}
