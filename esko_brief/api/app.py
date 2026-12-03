"""The web API and the built frontend (web/dist), served together: `python -m esko_brief.api`.

Every route is a thin call into esko_brief.api.sessions. The API key is never read or returned here.
"""

from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from esko_brief.api import sessions
from esko_brief.config import REPO_ROOT, get_settings

DIST = REPO_ROOT / "web" / "dist"
MAX_UPLOAD = 60 * 1024 * 1024
OPTIONAL_FILE = File(None)

app = FastAPI(title="Revision brief", docs_url="/api/docs", openapi_url="/api/openapi.json")


def _settings():
    return get_settings()


def _session(session_id: str) -> sessions.Session:
    try:
        return sessions.get(session_id)
    except KeyError as exc:
        raise HTTPException(404, "This review session has expired. Start a new analysis.") from exc


def _snap(s: sessions.Session, problem: str | None = None) -> dict:
    out = sessions.snapshot(s, _settings())
    out["problem"] = problem
    return out


@app.exception_handler(sessions.RequestError)
def _request_error(_, exc: sessions.RequestError):
    return JSONResponse({"detail": str(exc)}, status_code=422)


@app.get("/api/health")
def health() -> dict:
    settings = _settings()
    return {
        "ok": True,
        "offline": settings.offline,
        "live_model": settings.has_api_key() and not settings.offline,
    }


# ---------------------------------------------------------------------------------------------- samples


@app.get("/api/samples/email")
def sample_email() -> dict:
    return {"text": (Path(_settings().data_dir) / "email.txt").read_text(encoding="utf-8")}


@app.get("/api/samples/eml")
def sample_eml() -> Response:
    data = sessions.sample_eml(_settings())
    return Response(data, media_type="message/rfc822",
                    headers={"Content-Disposition": 'attachment; filename="change_request_sample.eml"'})  # fmt: skip


@app.get("/api/samples/markup")
def sample_markup() -> Response:
    data = sessions.sample_markup(_settings())
    return Response(data, media_type="application/pdf",
                    headers={"Content-Disposition": 'attachment; filename="demo_marked_up.pdf"'})  # fmt: skip


# --------------------------------------------------------------------------------------------- sessions


async def _read(upload: UploadFile | None) -> bytes:
    if upload is None:
        return b""
    data = await upload.read()
    if len(data) > MAX_UPLOAD:
        raise sessions.RequestError("The file is larger than 60 MB.")
    return data


@app.post("/api/sessions")
async def create_session(
    kind: str = Form(...),
    text: str = Form(""),
    use_sheet: bool = Form(True),
    file: UploadFile | None = OPTIONAL_FILE,
) -> dict:
    data = await _read(file)
    s = sessions.create(kind, _settings(), text=text, data=data, use_sheet=use_sheet)
    return _snap(s)


@app.get("/api/sessions/{session_id}")
def get_session(session_id: str) -> dict:
    return _snap(_session(session_id))


class Answer(BaseModel):
    question_id: str
    value: str | None = None


@app.post("/api/sessions/{session_id}/answers")
def post_answer(session_id: str, body: Answer) -> dict:
    s = _session(session_id)
    value = body.value.strip() if isinstance(body.value, str) else None
    sessions.answer(s, _settings(), body.question_id, value or None)
    return _snap(s)


class Decision(BaseModel):
    row_key: str
    action: str  # accept | reject | defer | reset
    value: str | None = None


@app.post("/api/sessions/{session_id}/decisions")
def post_decision(session_id: str, body: Decision) -> dict:
    s = _session(session_id)
    try:
        problem = sessions.decide(s, _settings(), body.row_key, body.action, body.value)
    except KeyError as exc:
        raise HTTPException(404, "This row no longer exists; the brief changed.") from exc
    except ValueError as exc:
        raise HTTPException(422, f"Unknown action: {body.action}") from exc
    return _snap(s, problem)


@app.post("/api/sessions/{session_id}/accept-certain")
def post_accept_certain(session_id: str) -> dict:
    s = _session(session_id)
    sessions.accept_certain(s, _settings())
    return _snap(s)


@app.post("/api/sessions/{session_id}/finalise")
def post_finalise(session_id: str) -> dict:
    s = _session(session_id)
    return _snap(s, sessions.finalise(s, _settings()))


# ------------------------------------------------------------------------------------------------ images


def _png(data: bytes) -> Response:
    return Response(data, media_type="image/png", headers={"Cache-Control": "no-store"})


@app.get("/api/sessions/{session_id}/artwork.png")
def artwork_png(session_id: str) -> Response:
    return _png(sessions.artwork_png(_session(session_id)))


@app.get("/api/sessions/{session_id}/preview")
def get_preview(session_id: str) -> dict:
    s = _session(session_id)
    snap = sessions.snapshot(s, _settings())
    if not snap["progress"]["can_preview"]:
        raise HTTPException(
            409, "Answer every question first: the preview shows the brief once it is settled."
        )
    return sessions.preview(s, _settings())


@app.get("/api/sessions/{session_id}/preview/{which}.png")
def preview_png(session_id: str, which: str) -> Response:
    s = _session(session_id)
    if which not in ("before", "after") or s.preview is None:
        raise HTTPException(404, "Open the preview first.")
    return _png(sessions.preview_image(s, which))


# ----------------------------------------------------------------------------------------------- exports


@app.get("/api/sessions/{session_id}/export.{what}")
def get_export(session_id: str, what: str) -> Response:
    if what not in ("pdf", "xlsx"):
        raise HTTPException(404, "Unknown export.")
    data, name, media = sessions.export(_session(session_id), _settings(), what)
    return Response(data, media_type=media, headers={"Content-Disposition": f'attachment; filename="{name}"'})


# ------------------------------------------------------------------------------------------------ verify


@app.post("/api/sessions/{session_id}/verify")
async def post_verify(
    session_id: str, demo: bool = Form(False), file: UploadFile | None = OPTIONAL_FILE
) -> dict:
    s = _session(session_id)
    if not demo and file is None:
        raise sessions.RequestError("Upload version 2, or use the demo version 2.")
    data = None if demo else await _read(file)
    return sessions.run_verify(s, _settings(), data)


@app.get("/api/sessions/{session_id}/verify.pdf")
def verify_pdf(session_id: str) -> Response:
    s = _session(session_id)
    if s.verify is None:
        raise HTTPException(404, "Run the check first.")
    return Response(s.verify[1], media_type="application/pdf",
                    headers={"Content-Disposition": 'attachment; filename="verify_version2.pdf"'})  # fmt: skip


# ---------------------------------------------------------------------------------------------- frontend

if (DIST / "index.html").exists():
    app.mount("/assets", StaticFiles(directory=DIST / "assets"), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    def spa(path: str) -> FileResponse:
        file = (DIST / path).resolve()
        if path and file.is_file() and DIST.resolve() in file.parents:
            return FileResponse(file)
        return FileResponse(DIST / "index.html")
