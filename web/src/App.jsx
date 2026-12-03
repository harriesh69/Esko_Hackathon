import { useEffect, useState } from "react";
import { api } from "./api.js";
import Issues from "./components/Issues.jsx";
import Preview from "./components/Preview.jsx";
import Questions from "./components/Questions.jsx";
import Request, { Analysing } from "./components/Request.jsx";
import Review from "./components/Review.jsx";
import Verify from "./components/Verify.jsx";

const STEPS = [
  ["request", "Request"],
  ["questions", "Questions"],
  ["review", "Review"],
  ["preview", "Preview"],
  ["verify", "Verify"],
];

function Summary({ snap, onOpenIssues }) {
  const m = snap.metrics;
  return (
    <div className="summary">
      <div>
        <p className="faint" style={{ marginBottom: "0.2rem" }}>
          {snap.request.caption}
        </p>
        <p className="request">{snap.request.text}</p>
      </div>
      <div>
        <div className="figure">{m.rows}</div>
        <span className="faint">changes in the brief</span>
      </div>
      <div>
        <div className="figure">
          {m.must_open}
          <span className="faint" style={{ fontSize: "1rem" }}>
            {" "}
            of {m.must_total}
          </span>
        </div>
        <span className="faint">facts only you know, still open</span>
      </div>
      <div>
        <div className="figure">{m.findings}</div>
        <button className="link" onClick={onOpenIssues}>
          issues on the current pack
        </button>
      </div>
      <div>
        <div className="figure" style={{ color: m.untraceable.length ? "var(--cut)" : "var(--ok)" }}>
          {m.untraceable.length}
        </div>
        <span className="faint">numbers without a source</span>
      </div>
    </div>
  );
}

export default function App() {
  const [snap, setSnap] = useState(null);
  const [step, setStep] = useState("request");
  const [busy, setBusy] = useState(false);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState(null);
  const [problem, setProblem] = useState(null);
  const [issues, setIssues] = useState(false);
  const [live, setLive] = useState(false);
  const [seen, setSeen] = useState({}); // steps opened in this session: { [sessionId]: { preview, verify } }
  const markSeen = (key) => snap && setSeen((v) => ({ ...v, [snap.id]: { ...v[snap.id], [key]: true } }));

  useEffect(() => {
    api.health().then((h) => setLive(h.live_model)).catch(() => {});
  }, []);
  useEffect(() => {
    window.scrollTo({ top: 0 }); // braces: newer browsers return a Promise here, which React must not get back
  }, [step]);

  const start = async (request) => {
    setLoading(true);
    setError(null);
    try {
      const s = await api.create(request);
      setSnap(s);
      setStep(s.progress.questions_open ? "questions" : "review");
    } catch (e) {
      setError(e.message);
    } finally {
      setLoading(false);
    }
  };

  // every change returns the whole review state; the server is the only source of truth
  const act = async (fn) => {
    setBusy(true);
    try {
      const s = await fn();
      setSnap(s);
      setProblem(s.problem || null);
    } catch (e) {
      setProblem(e.message);
    } finally {
      setBusy(false);
    }
  };

  const canPreview = !!snap?.progress.can_preview;
  const enabled = (id) => id === "request" || (snap && (id !== "preview" || canPreview));
  const doneSteps = {
    request: !!snap,
    questions: snap && snap.progress.questions_open === 0,
    review: snap && snap.progress.finalised,
    preview: canPreview && !!seen[snap?.id]?.preview,
    verify: !!seen[snap?.id]?.verify,
  };

  return (
    <>
      <header className="masthead">
        <div className="colourbar" aria-hidden="true">
          <span />
          <span />
          <span />
          <span />
        </div>
        <div className="masthead-row">
          <div className="brand">
            <h1>Revision brief</h1>
            <small>change request to artwork brief</small>
          </div>
          <nav aria-label="Steps" style={{ flex: 1 }}>
            <ol className="steps">
              {STEPS.map(([id, label], k) => (
                <li key={id}>
                  <button
                    className={doneSteps[id] ? "done" : ""}
                    aria-current={step === id ? "step" : undefined}
                    disabled={!enabled(id)}
                    title={id === "preview" && snap && !canPreview ? "Answer every question first" : undefined}
                    onClick={() => setStep(id)}
                  >
                    <span className="num">{doneSteps[id] ? "✓" : k + 1}</span>
                    <span className="label">{label}</span>
                  </button>
                </li>
              ))}
            </ol>
          </nav>
          {snap && (
            <button
              className="btn preview"
              disabled={!canPreview}
              title={canPreview ? undefined : `Answer every question first (${snap.progress.questions_open} left)`}
              onClick={() => setStep("preview")}
            >
              {canPreview ? "Before/after preview" : `Preview after ${snap.progress.questions_open} questions`}
            </button>
          )}
          <span className={`mode${live ? " live" : ""}`}>{live ? "Live model" : "Offline: samples only"}</span>
        </div>
      </header>

      <main>
        {loading ? (
          <Analysing />
        ) : step === "request" || !snap ? (
          <Request onStart={start} error={error} live={live} />
        ) : (
          <>
            <Summary snap={snap} onOpenIssues={() => setIssues(true)} />
            {snap.request.notes.map((n) => (
              <p key={n} className="notice" style={{ marginBottom: "0.8rem" }}>
                {n}
              </p>
            ))}
            {step === "questions" && (
              <Questions
                snap={snap}
                busy={busy}
                onAnswer={(qid, value) => act(() => api.answer(snap.id, qid, value))}
                onReview={() => setStep("review")}
                onPreview={() => setStep("preview")}
              />
            )}
            {step === "review" && (
              <Review
                snap={snap}
                busy={busy}
                problem={problem}
                onDecide={(key, action, value) => act(() => api.decide(snap.id, key, action, value))}
                onAcceptCertain={() => act(() => api.acceptCertain(snap.id))}
                onFinalise={() => act(() => api.finalise(snap.id))}
                onOpenIssues={() => setIssues(true)}
              />
            )}
            {step === "preview" && canPreview && <Preview snap={snap} onSeen={() => markSeen("preview")} />}
            {step === "verify" && <Verify snap={snap} onSeen={() => markSeen("verify")} />}
          </>
        )}
      </main>
      {issues && snap && <Issues snap={snap} onClose={() => setIssues(false)} />}
    </>
  );
}
