"""Saved emails (.eml): body, headers, attachments. Synthetic messages only."""

import pytest

from esko_brief.pipeline.eml import build_eml, new_text_only, pick, read_eml, save_attachments

BODY = "Hi team, please move the pack from 200 g to 300 g.\nThanks, Meera"


def test_body_headers_and_attachments(tmp_path):
    data = build_eml(
        "Meera <m@example.com>", "Reprint", BODY, {"art.pdf": b"%PDF-1.7 x", "sheet.xlsx": b"PK"}
    )
    msg, files = read_eml(data)
    assert msg.sender == "Meera <m@example.com>" and msg.subject == "Reprint" and msg.date == "02 Dec 2026"
    assert "200 g to 300 g" in msg.body
    assert [(a.name, a.role) for a in msg.attachments] == [
        ("art.pdf", "artwork"),
        ("sheet.xlsx", "content_sheet"),
    ]
    saved = save_attachments(msg, files, tmp_path)
    assert saved["artwork"].read_bytes() == b"%PDF-1.7 x" and saved["content_sheet"].name == "sheet.xlsx"


def test_no_attachments_means_no_files(tmp_path):
    msg, files = read_eml(build_eml("a@b.c", "x", BODY, {}))
    assert msg.attachments == [] and save_attachments(msg, files, tmp_path) == {}


def test_two_pdfs_are_not_guessed():
    msg, _ = read_eml(build_eml("a@b.c", "x", BODY, {"v1.pdf": b"1", "v2.pdf": b"2"}))
    assert pick(msg, "artwork") is None


def test_reply_thread_and_signature_are_cut():
    body = (
        "Please drop the walnuts.\n\n-- \nMeera\n\nOn Mon, 1 Dec 2026, Sam wrote:\n> old request: add pecans"
    )
    assert new_text_only(body) == "Please drop the walnuts."
    quoted = "Please drop the walnuts.\n> earlier: keep the walnuts\nThanks"
    assert "keep the walnuts" not in new_text_only(quoted)


def test_forwarded_request_is_kept():
    body = (
        "FYI, see below.\n\n---------- Forwarded message ---------\nFrom: Meera <m@x.com>\n"
        "Date: Tue, 2 Dec 2026\nSubject: Reprint\n\nPlease move from 200 g to 300 g."
    )
    text = new_text_only(body)
    assert "200 g to 300 g" in text and "From:" not in text


def test_html_only_email_is_read():
    raw = (
        b"From: a@b.c\r\nSubject: x\r\nMIME-Version: 1.0\r\nContent-Type: text/html\r\n\r\n"
        b"<p>Please move from <b>200 g</b> to 300 g.</p>"
    )
    msg, _ = read_eml(raw)
    assert msg.body == "Please move from 200 g to 300 g."


def test_not_an_email():
    with pytest.raises(ValueError):
        read_eml(b"%PDF-1.7 this is a pdf")
