"""Compact text view of a Brief."""

from __future__ import annotations

from esko_brief.pipeline.brief_builder import Brief


def _cut(text: str, n: int) -> str:
    return text if len(text) <= n else text[: n - 1] + "…"


def keep_lines(b: Brief) -> list[str]:
    """Do-not-change list, one line per kind; every element id is named."""
    groups: dict[str, list] = {}
    for k in b.do_not_change:
        groups.setdefault(k.element, []).append(k)
    out = []
    for kind, items in groups.items():
        texts = " / ".join(dict.fromkeys(_cut(k.text, 24) for k in items if k.text))
        pending = [k.element_id for k in items if k.note]
        note = f"  [pending review: {','.join(pending)}]" if pending else ""
        ids = ",".join(k.element_id for k in items)
        out.append(f"   {_cut(kind, 18):18s} {_cut(texts or '(graphic)', 60):60s} {ids}{note}")
    return out


def summary_text(b: Brief) -> str:
    out = [f"== Changes requested ({len(b.email.changes)}): " + ", ".join(c.kind for c in b.email.changes)]
    out.append(f"== Brief ({len(b.rows)} rows)")
    for r in b.rows:
        out.append(
            f"{r.n:>2} {r.confidence[:5]:5s} {_cut(r.element, 34):34s} | {_cut(r.current, 34):34s} -> {_cut(r.new, 40)}"
        )
    for group, title in (("must_answer", "Must answer"), ("confirm_default", "Confirm the default")):
        qs = [q for q in b.questions if q.group == group]
        out.append(f"== {title} ({sum(not q.answer for q in qs)} open of {len(qs)})")
        for q in qs:
            state = q.answer or (f"default: {q.default}" if q.default else "open")
            out.append(f"   {q.id:32s} {_cut(q.text, 72)} [{_cut(state, 30)}]")
            if q.problem:
                out.append(f"      answer not accepted: {q.problem}")
    out.append(f"== Do not change ({len(b.do_not_change)} elements)")
    out += keep_lines(b)
    out += [f"NOTE {_cut(n, 140)}" for n in b.notes]
    return "\n".join(out)
