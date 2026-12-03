"""The web API end to end on the sample, offline from the committed cache."""

import os

import pytest

pytest.importorskip("httpx")
from fastapi.testclient import TestClient  # noqa: E402


@pytest.fixture(scope="module")
def client():
    os.environ.setdefault("OFFLINE", "1")
    os.environ.setdefault("LLM_PROVIDER", "gemini")
    from esko_brief.api.app import app

    return TestClient(app)


@pytest.fixture(scope="module")
def sample(client):
    r = client.post("/api/sessions", data={"kind": "sample_text"})
    assert r.status_code == 200, r.text
    return r.json()


def test_sample_session_has_the_brief(sample):
    assert sample["metrics"]["rows"] >= 10 and sample["metrics"]["untraceable"] == []
    assert sample["questions"] and sample["progress"]["can_preview"] is False
    assert any(r["boxes"] for r in sample["rows"]) and sample["page"]["width"] > 0


def test_preview_is_locked_until_every_question_is_answered(client, sample):
    sid = sample["id"]
    assert client.get(f"/api/sessions/{sid}/preview").status_code == 409
    snap = sample
    for q in snap["questions"]:
        value = q["default"] or "designer"
        snap = client.post(
            f"/api/sessions/{sid}/answers", json={"question_id": q["id"], "value": value}
        ).json()
    assert snap["progress"]["questions_open"] == 0 and snap["progress"]["can_preview"]
    preview = client.get(f"/api/sessions/{sid}/preview").json()
    assert preview["items"] and {i["tone"] for i in preview["items"]} <= {
        "ok",
        "tight",
        "problem",
        "remove",
        "open",
        "check",
    }
    carton = preview["carton"]
    assert carton["ok"] and carton["nodes"][0]["parent"] is None
    sides = {n["side"] for n in carton["nodes"][1:]}
    assert {"left", "right", "top", "bottom"} <= sides
    ids = {n["id"] for n in carton["nodes"]}
    on_faces = [i["face"] for i in preview["items"] if i["face"]]
    assert on_faces and all(f["panel"] in ids for f in on_faces)
    for which in ("before", "after"):
        r = client.get(f"/api/sessions/{sid}/preview/{which}.png")
        assert r.status_code == 200 and r.content[:4] == b"\x89PNG"


def test_decisions_finalise_and_exports(client, sample):
    sid = sample["id"]
    snap = client.post(f"/api/sessions/{sid}/accept-certain").json()
    assert any(r["decision"] == "Accepted" for r in snap["rows"])
    refused = client.post(f"/api/sessions/{sid}/finalise").json()
    pending = [r for r in refused["rows"] if r["status"] == "PENDING"]
    assert (refused["problem"] is not None) == bool(pending)
    for r in pending:
        client.post(f"/api/sessions/{sid}/decisions", json={"row_key": r["key"], "action": "defer"})
    done = client.post(f"/api/sessions/{sid}/finalise").json()
    assert done["problem"] is None and done["progress"]["finalised"]
    pdf = client.get(f"/api/sessions/{sid}/export.pdf")
    assert (
        pdf.status_code == 200
        and pdf.content.startswith(b"%PDF")
        and "DRAFT" not in pdf.headers["content-disposition"]
    )
    assert client.get(f"/api/sessions/{sid}/export.xlsx").content[:2] == b"PK"


def test_edit_and_reject(client):
    snap = client.post("/api/sessions", data={"kind": "sample_text"}).json()
    sid, row = snap["id"], next(r for r in snap["rows"] if r["confidence"] == "CERTAIN")
    edited = client.post(f"/api/sessions/{sid}/decisions",
                         json={"row_key": row["key"], "action": "accept", "value": "My own value"}).json()  # fmt: skip
    assert next(r for r in edited["rows"] if r["key"] == row["key"])["decision"] == "Edited"
    rejected = client.post(
        f"/api/sessions/{sid}/decisions", json={"row_key": row["key"], "action": "reject"}
    ).json()
    assert next(r for r in rejected["rows"] if r["key"] == row["key"])["decision"] == "Rejected"


def test_verify_demo(client, sample):
    out = client.post(f"/api/sessions/{sample['id']}/verify", data={"demo": "true"}).json()
    assert out["counts"]["FAIL"] >= 2 and out["planted"]
    assert client.get(f"/api/sessions/{sample['id']}/verify.pdf").content.startswith(b"%PDF")


def test_other_request_kinds(client):
    eml = client.post("/api/sessions", data={"kind": "sample_eml"}).json()
    assert eml["request"]["caption"].startswith("Saved email") and eml["metrics"]["rows"] >= 10
    markup = client.post("/api/sessions", data={"kind": "sample_markup"}).json()
    assert markup["request"]["caption"].startswith("Marked-up PDF") and markup["metrics"]["rows"] >= 5


def test_bad_requests_say_why(client):
    r = client.post(
        "/api/sessions", data={"kind": "eml"}, files={"file": ("x.eml", b"not an email", "message/rfc822")}
    )
    assert r.status_code == 422 and "saved email" in r.json()["detail"]
    r = client.post("/api/sessions", data={"kind": "text", "text": "Please change the colour of the sky."})
    assert r.status_code == 422 and "offline cache" in r.json()["detail"]
    assert client.get("/api/sessions/nope").status_code == 404
