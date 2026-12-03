"""The extension's API and the fill planner. Claude calls are stubbed."""

import io
import os
import tempfile

os.environ.setdefault("JAA_DATA_DIR", tempfile.mkdtemp())

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app import ai, autofill, db, main  # noqa: E402

PACKET = {
    "job": {"id": 1},
    "ready": {"resume": True, "cover_letter": False, "answers": True},
    "contact": [
        {"label": "First name", "value": "Jane"},
        {"label": "Last name", "value": "Doe"},
        {"label": "Email", "value": "jane@example.com"},
        {"label": "Phone", "value": "555-0100"},
        {"label": "LinkedIn", "value": "https://linkedin.com/in/jane"},
    ],
    "answers": [{"question": "Do you need sponsorship?", "answer": "No"}],
}

FIELDS = [
    {"fid": "a", "type": "text", "label": "First Name", "required": True},
    {"fid": "b", "type": "email", "label": "Email address"},
    {"fid": "c", "type": "radio", "label": "Gender", "options": ["Female", "Male", "Decline"]},
    {"fid": "d", "type": "checkbox", "label": "I certify the information above is true and complete", "options": ["checked"]},
    {"fid": "e", "type": "file", "label": "Resume/CV"},
    {"fid": "f", "type": "select", "label": "Will you require visa sponsorship?", "options": ["Yes", "No"]},
    {"fid": "g", "type": "select", "label": "How did you hear about us?", "options": ["LinkedIn", "Referral"]},
    {"fid": "h", "type": "radio", "label": "Please select one", "section": "Voluntary Self-Identification", "options": ["A", "B"]},
    {"fid": "i", "type": "text", "label": "LinkedIn Profile"},
]


def fake_claude(fields, packet):
    return {
        "f": {"fid": "f", "value": "no", "source": "Answer: sponsorship", "needs_her": False, "note": ""},
        "g": {"fid": "g", "value": "A friend", "source": "", "needs_her": False, "note": ""},
        # Even if Claude tried, EEO fields never reach it.
        "c": {"fid": "c", "value": "Female", "source": "", "needs_her": False, "note": ""},
    }


def test_build_plan_rules(monkeypatch):
    seen = {}

    def spy(fields, packet):
        seen["fids"] = [f["fid"] for f in fields]
        return fake_claude(fields, packet)

    monkeypatch.setattr(autofill, "_ask_claude", spy)
    plan = {e["fid"]: e for e in autofill.build_plan(FIELDS, PACKET)}
    assert plan["a"]["value"] == "Jane" and plan["a"]["fill"]
    assert plan["b"]["value"] == "jane@example.com" and plan["b"]["fill"]
    assert plan["i"]["value"] == "https://linkedin.com/in/jane"
    for fid in ("c", "d", "e", "h"):
        assert not plan[fid]["fill"] and plan[fid]["locked"] and not plan[fid]["value"]
    assert seen["fids"] == ["f", "g"]  # only open questions go to Claude
    assert plan["f"]["value"] == "No" and plan["f"]["fill"]  # matched to the real option
    assert not plan["g"]["fill"] and "isn't one of the choices" in plan["g"]["note"]


def test_build_plan_without_key():
    plan = {e["fid"]: e for e in autofill.build_plan(FIELDS, PACKET, use_ai=False)}
    assert plan["a"]["fill"]
    assert "API key" in plan["f"]["note"] and not plan["f"]["fill"]


@pytest.fixture()
def client():
    return TestClient(main.app)


H = {"x-tailor": "1"}


def test_extension_requires_header_and_local(client):
    assert client.get("/api/ext/status").status_code == 403
    assert client.get("/api/ext/status", headers=H).json()["app"] == "Tailor"
    assert client.get("/api/ext/status", headers={**H, "origin": "https://evil.example"}).status_code == 403
    assert client.get("/api/ext/status", headers={**H, "origin": "chrome-extension://abc"}).status_code == 200
    assert client.get("/api/ext/status", headers={**H, "host": "evil.example"}).status_code == 403
    # The app's own page keeps working from localhost
    assert client.get("/api/jobs", headers={"origin": "http://127.0.0.1:8765"}).status_code == 200


def test_import_match_fill_and_file(client, monkeypatch):
    monkeypatch.setattr(ai, "get_api_key", lambda: "k")
    monkeypatch.setattr(ai, "read_job_page", lambda url, digest: {
        "is_job_posting": True, "company": "Initech", "title": "Office Manager", "location": "",
        "posting_text": "Run the office. " * 20,
        "questions": [{"label": "Why Initech?", "required": True, "options": []}],
    })
    page = {"url": "https://boards.greenhouse.io/initech/jobs/42", "title": "Job Application for Office Manager at Initech",
            "text": "Office Manager. " * 20}
    r = client.post("/api/ext/import", json=page, headers=H).json()
    assert r["created"] and r["questions_added"] == 1
    job_id = r["job_id"]

    # Same posting, different path suffix still matches; a later page adds only new questions
    assert client.post("/api/ext/match", json={"url": page["url"] + "/apply", "title": ""}, headers=H).json()["job_id"] == job_id
    monkeypatch.setattr(ai, "read_job_page", lambda url, digest: {
        "is_job_posting": False, "questions": [{"label": "Why Initech?"}, {"label": "Salary expectations?"}]})
    r = client.post("/api/ext/import", json={**page, "job_id": job_id}, headers=H).json()
    assert r["questions_added"] == 1
    assert "Salary expectations?" in db.get_job(job_id)["questions_text"]

    # Nothing approved yet: no filling
    fields = [{"fid": "a", "type": "text", "label": "First name"}]
    r = client.post("/api/ext/fill-plan", json={"job_id": job_id, "fields": fields}, headers=H)
    assert r.status_code == 400 and "Approve" in r.json()["detail"]
    assert client.get(f"/api/ext/jobs/{job_id}/file/resume", headers=H).status_code == 400

    db.save_draft(job_id, "answers", {"answers": [{"question": "Why Initech?", "answer": "Because.", "source": "x", "flagged": False}]}, "test")
    db.set_draft_status(job_id, "answers", True)
    monkeypatch.setattr(main, "_profile", lambda: {"name": "Jane Doe", "email": "j@example.com", "links": [], "experiences": []})
    r = client.post("/api/ext/fill-plan", json={"job_id": job_id, "fields": fields}, headers=H).json()
    assert r["plan"][0]["value"] == "Jane" and r["files"] == []
