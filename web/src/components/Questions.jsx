import { useState } from "react";

const PAGE = 3;

function QuestionCard({ q, busy, onAnswer }) {
  const [value, setValue] = useState(q.default || "");
  const confirm = q.group === "confirm_default";
  const isDefault = q.default && value.trim() === q.default;
  return (
    <article className={`question${confirm ? " confirm" : ""}`}>
      <span className="kind">{confirm ? "Confirm the proposed answer" : "Only you can answer this"}</span>
      <h3>{q.text}</h3>
      <p className="why">{q.why}</p>
      <div className="answer-area">
        {q.options.length > 0 ? (
          <div className="chips" role="group" aria-label="Answers">
            {q.options.map((o) => (
              <button
                key={o}
                className={`chip${o === q.default ? " default" : ""}`}
                disabled={busy}
                onClick={() => onAnswer(q.id, o)}
                title={o === q.default ? "Proposed answer" : undefined}
              >
                {o}
              </button>
            ))}
          </div>
        ) : (
          <form
            className="field"
            onSubmit={(e) => {
              e.preventDefault();
              if (value.trim()) onAnswer(q.id, value.trim());
            }}
          >
            <input
              value={value}
              onChange={(e) => setValue(e.target.value)}
              inputMode={q.numeric ? "decimal" : "text"}
              placeholder={q.numeric ? "A number" : "Your answer"}
              aria-label={q.text}
            />
            <button className={`btn ${confirm ? "primary" : ""}`} disabled={busy || !value.trim()}>
              {isDefault ? "Confirm" : "Save"}
            </button>
          </form>
        )}
        {q.problem && <p className="problem">{q.problem}</p>}
        <button className="btn quiet small" disabled={busy} onClick={() => onAnswer(q.id, "designer")}>
          Leave this for the designer
        </button>
      </div>
    </article>
  );
}

export default function Questions({ snap, busy, onAnswer, onReview, onPreview }) {
  const open = snap.questions.filter((q) => !q.answer);
  const answered = snap.questions.filter((q) => q.answer);
  const total = snap.questions.length;
  const shown = open.slice(0, PAGE);
  const mustLeft = open.filter((q) => q.group === "must_answer").length;

  return (
    <section>
      <div className="q-head">
        <div>
          <h2>{open.length ? "A few questions first" : "All questions answered"}</h2>
          <p className="muted" style={{ marginTop: "0.35rem" }}>
            {open.length
              ? `${answered.length} of ${total} answered. ${mustLeft ? `${mustLeft} need a fact only you know; ` : ""}the rest have a proposed answer to confirm.`
              : "The brief now reflects every answer. Review the rows, or open the before/after preview."}
          </p>
        </div>
        <div className="spacer" />
        <div className="meter" role="progressbar" aria-valuemin={0} aria-valuemax={total} aria-valuenow={answered.length}>
          <span style={{ width: `${total ? (answered.length / total) * 100 : 100}%` }} />
        </div>
      </div>

      {shown.length > 0 ? (
        <div className="q-grid">
          {shown.map((q) => (
            <QuestionCard key={q.id} q={q} busy={busy} onAnswer={onAnswer} />
          ))}
        </div>
      ) : (
        <div className="done-panel">
          <h3>Every question has an answer.</h3>
          <div className="row">
            <button className="btn preview" onClick={onPreview}>
              Open the before/after preview
            </button>
            <button className="btn primary" onClick={onReview}>
              Review the rows
            </button>
          </div>
        </div>
      )}
      {open.length > PAGE && (
        <p className="faint" style={{ marginTop: "0.8rem" }}>
          {open.length - PAGE} more after these.
        </p>
      )}

      {answered.length > 0 && (
        <details className="answered">
          <summary>Answered ({answered.length})</summary>
          <ul>
            {answered.map((q) => (
              <li key={q.id}>
                <span>
                  {q.text} <b>{q.left_for_designer ? "Left for the designer" : q.answer}</b>
                </span>
                <button className="btn quiet small" disabled={busy} onClick={() => onAnswer(q.id, null)}>
                  Change
                </button>
              </li>
            ))}
          </ul>
        </details>
      )}
    </section>
  );
}
