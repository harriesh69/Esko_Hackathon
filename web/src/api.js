// Thin client for esko_brief.api. Every call returns parsed JSON or throws an Error with the server's reason.

async function call(path, options = {}) {
  const res = await fetch(path, options);
  if (!res.ok) {
    let detail = `${res.status} ${res.statusText}`;
    try {
      const body = await res.json();
      if (body.detail) detail = typeof body.detail === "string" ? body.detail : JSON.stringify(body.detail);
    } catch {
      /* not JSON */
    }
    throw new Error(detail);
  }
  return res.json();
}

const json = (body) => ({
  method: "POST",
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(body),
});

export const api = {
  health: () => call("/api/health"),
  sampleEmail: () => call("/api/samples/email"),
  create: ({ kind, text = "", file = null, useSheet = true }) => {
    const form = new FormData();
    form.append("kind", kind);
    form.append("text", text);
    form.append("use_sheet", useSheet ? "true" : "false");
    if (file) form.append("file", file);
    return call("/api/sessions", { method: "POST", body: form });
  },
  answer: (id, questionId, value) => call(`/api/sessions/${id}/answers`, json({ question_id: questionId, value })),
  decide: (id, rowKey, action, value) =>
    call(`/api/sessions/${id}/decisions`, json({ row_key: rowKey, action, value })),
  acceptCertain: (id) => call(`/api/sessions/${id}/accept-certain`, { method: "POST" }),
  finalise: (id) => call(`/api/sessions/${id}/finalise`, { method: "POST" }),
  preview: (id) => call(`/api/sessions/${id}/preview`),
  verify: (id, file) => {
    const form = new FormData();
    if (file) form.append("file", file);
    else form.append("demo", "true");
    return call(`/api/sessions/${id}/verify`, { method: "POST", body: form });
  },
  url: {
    artwork: (id) => `/api/sessions/${id}/artwork.png`,
    preview: (id, which, stamp) => `/api/sessions/${id}/preview/${which}.png?v=${stamp}`,
    export: (id, what) => `/api/sessions/${id}/export.${what}`,
    verifyPdf: (id) => `/api/sessions/${id}/verify.pdf`,
    sampleEml: "/api/samples/eml",
    sampleMarkup: "/api/samples/markup",
  },
};
