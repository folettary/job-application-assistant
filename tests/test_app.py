"""End-to-end tests of the API with Claude calls stubbed out (no API key or network needed)."""

import io
import os
import tempfile
from types import SimpleNamespace

import pytest

os.environ["JAA_DATA_DIR"] = tempfile.mkdtemp()

from fastapi.testclient import TestClient  # noqa: E402

from app import ai, main  # noqa: E402
from app.models import (  # noqa: E402
    CoverLetter,
    FormAnswer,
    FormAnswers,
    JobAnalysis,
    Profile,
    ResumeBullet,
    ResumeRole,
    TailoredResume,
)

PROFILE = {
    "name": "Jane Q Doe",
    "email": "jane@example.com",
    "phone": "555-0100",
    "location": "Austin, TX",
    "links": [{"label": "LinkedIn", "url": "https://linkedin.com/in/jane"}],
    "experiences": [
        {
            "id": "e1",
            "company": "Acme Health",
            "title": "Operations Manager",
            "start": "2020",
            "end": "Present",
            "accomplishments": [
                {"id": "e1a1", "text": "Cut patient intake time by 30% by redesigning the check-in flow", "metrics": "30%"},
                {"id": "e1a2", "text": "Managed a team of 12 coordinators"},
            ],
        }
    ],
    "skills": ["Process improvement", "Team leadership", "Epic"],
    "education": [{"school": "UT Austin", "degree": "BA", "field": "Economics", "end": "2014"}],
}


def fake_resume(*_a, **_k):
    return ai._verify_resume(
        TailoredResume(
            headline="Healthcare operations leader",
            summary="Ops manager who makes clinics run faster.",
            roles=[
                ResumeRole(
                    experience_id="e1",
                    company="Acme Health",
                    title="Operations Manager",
                    start="2020",
                    end="Present",
                    bullets=[
                        ResumeBullet(text="Cut intake time 30%", source_ids=["e1a1"], flagged=False),
                        ResumeBullet(text="Led Epic rollout", source_ids=["zzz"], flagged=False),
                    ],
                )
            ],
            skills=["Process improvement", "Epic"],
            change_notes="Led with intake results.",
        ),
        PROFILE,
    )


@pytest.fixture()
def client(monkeypatch):
    monkeypatch.setattr(ai, "parse_resume", lambda text, pdf=None: Profile.model_validate(PROFILE))
    monkeypatch.setattr(
        ai,
        "analyze_job",
        lambda job, profile: JobAnalysis(
            company="Globex", title="Director of Operations", must_haves=["5+ yrs ops"], keywords=["Epic"], fit_summary="Strong."
        ),
    )
    monkeypatch.setattr(ai, "draft_resume", fake_resume)
    monkeypatch.setattr(
        ai, "draft_cover_letter", lambda *a, **k: CoverLetter(text="Dear team,\n\nHello.\n\nJane", flagged_claims=["Hello."])
    )
    monkeypatch.setattr(
        ai,
        "draft_answers",
        lambda *a, **k: FormAnswers(
            answers=[
                FormAnswer(question="Sponsorship?", answer="No", source="answer bank", flagged=False),
                FormAnswer(question="Gender", answer="", source="needs her input", flagged=True, note="Voluntary"),
            ]
        ),
    )
    return TestClient(main.app)


def test_full_flow(client):
    # Import + save profile
    r = client.post("/api/profile/import", files={"file": ("resume.txt", io.BytesIO(b"Jane resume"), "text/plain")})
    assert r.status_code == 200
    assert client.put("/api/profile", json=r.json()["profile"]).status_code == 200

    # Add job; ATS detected from URL
    r = client.post(
        "/api/jobs",
        json={"url": "https://globex.wd5.myworkdayjobs.com/en-US/careers/job/123", "posting_text": "We need an ops director"},
    )
    job_id = r.json()["id"]
    job = client.get(f"/api/jobs/{job_id}").json()["job"]
    assert job["ats"] == "Workday"

    # Drafting analyzes first and fills company/title
    data = client.post(f"/api/jobs/{job_id}/drafts/resume/generate", json={}).json()
    assert data["job"]["company"] == "Globex"
    resume = data["drafts"]["resume"]
    assert resume["status"] == "draft"
    bullets = resume["content"]["roles"][0]["bullets"]
    assert bullets[0]["flagged"] is False
    assert bullets[1]["flagged"] is True  # unknown source id is caught in code

    # Can't approve while flagged, and can't export before approval
    r = client.post(f"/api/jobs/{job_id}/drafts/resume/approve", json={"approved": True})
    assert r.status_code == 400 and "flagged" in r.json()["detail"]
    assert client.get(f"/api/jobs/{job_id}/export/resume.docx").status_code == 400

    # She removes the flagged bullet, saves, approves
    content = resume["content"]
    content["roles"][0]["bullets"] = content["roles"][0]["bullets"][:1]
    client.put(f"/api/jobs/{job_id}/drafts/resume", json={"content": content})
    r = client.post(f"/api/jobs/{job_id}/drafts/resume/approve", json={"approved": True})
    assert r.json()["drafts"]["resume"]["status"] == "approved"

    # Editing again resets approval
    client.put(f"/api/jobs/{job_id}/drafts/resume", json={"content": content})
    assert client.get(f"/api/jobs/{job_id}").json()["drafts"]["resume"]["status"] == "draft"
    client.post(f"/api/jobs/{job_id}/drafts/resume/approve", json={"approved": True})

    r = client.get(f"/api/jobs/{job_id}/export/resume.docx")
    assert r.status_code == 200 and r.content[:2] == b"PK"
    assert "Resume_Globex" in r.headers["content-disposition"]

    # Cover letter + answers
    cl = client.post(f"/api/jobs/{job_id}/drafts/cover_letter/generate", json={}).json()["drafts"]["cover_letter"]
    cl["content"]["flagged_claims"] = []
    client.put(f"/api/jobs/{job_id}/drafts/cover_letter", json={"content": cl["content"]})
    client.post(f"/api/jobs/{job_id}/drafts/cover_letter/approve", json={})
    assert client.get(f"/api/jobs/{job_id}/export/cover_letter.docx").status_code == 200

    ans = client.post(f"/api/jobs/{job_id}/drafts/answers/generate", json={}).json()["drafts"]["answers"]
    ans["content"]["answers"][1]["flagged"] = False
    client.put(f"/api/jobs/{job_id}/drafts/answers", json={"content": ans["content"]})
    data = client.post(f"/api/jobs/{job_id}/drafts/answers/approve", json={}).json()
    assert data["job"]["status"] == "ready"

    # Packet uses approved, tailored bullets
    p = client.get(f"/api/jobs/{job_id}/packet").json()
    assert all(p["ready"].values())
    assert {"label": "First name", "value": "Jane"} in p["contact"]
    assert {"label": "Last name", "value": "Q Doe"} in p["contact"]
    assert p["work_history"][0]["description"] == "- Cut intake time 30%"
    assert len(p["answers"]) == 2

    # History keeps every version
    versions = client.get(f"/api/jobs/{job_id}/drafts/resume/history").json()["versions"]
    assert len(versions) == 3


def test_requires_profile_before_drafting(client, monkeypatch):
    monkeypatch.setattr(main, "_profile", lambda: Profile().model_dump())
    job_id = client.post("/api/jobs", json={"posting_text": "x"}).json()["id"]
    r = client.post(f"/api/jobs/{job_id}/drafts/resume/generate", json={})
    assert r.status_code == 400


def test_detect_ats():
    assert main.detect_ats("https://boards.greenhouse.io/acme/jobs/1") == "Greenhouse"
    assert main.detect_ats("https://jobs.lever.co/acme/abc") == "Lever"
    assert main.detect_ats("https://careers-acme.icims.com/jobs/1") == "iCIMS"
    assert main.detect_ats("https://evilgreenhouse.io/x") == ""
    assert main.detect_ats("") == ""


def test_call_uses_structured_output_and_fallbacks(monkeypatch):
    captured = {}

    class FakeBetaMessages:
        def parse(self, **kwargs):
            captured.update(kwargs)
            return SimpleNamespace(stop_reason="end_turn", parsed_output="ok")

    fake = SimpleNamespace(beta=SimpleNamespace(messages=FakeBetaMessages()))
    monkeypatch.setattr(ai, "_client", lambda: fake)
    assert ai._call("claude-opus-5-5", "sys", "hi", CoverLetter, effort="high") == "ok"
    assert captured["model"] == "claude-opus-5-5"
    assert captured["output_format"] is CoverLetter
    assert captured["output_config"] == {"effort": "high"}
    assert captured["fallbacks"] == "default"

    captured.clear()
    ai._call("claude-haiku-5-5", "sys", "hi", CoverLetter, effort="medium")
    assert "fallbacks" not in captured


def test_refusal_is_reported(monkeypatch):
    class FakeBetaMessages:
        def parse(self, **kwargs):
            return SimpleNamespace(stop_reason="refusal", parsed_output=None)

    monkeypatch.setattr(ai, "_client", lambda: SimpleNamespace(beta=SimpleNamespace(messages=FakeBetaMessages())))
    with pytest.raises(ai.AIError):
        ai._call("claude-opus-5-5", "sys", "hi", CoverLetter, effort="high")


def test_read_pasted_page(client, monkeypatch):
    page = "Indeed\nCare Coordinator\nUmbrella Health - Austin, TX\nFull job description\n" + "Coordinate patient care. " * 20
    # Without a key: the text is kept as the description
    monkeypatch.setattr(ai, "get_api_key", lambda: None)
    got = client.post("/api/read-pasted", json={"text": page, "url": "https://www.indeed.com/viewjob?jk=1"}).json()
    assert got["posting_text"] == page.strip() and got["source"] == "pasted"

    # With a key: Claude picks out the details and questions
    monkeypatch.setattr(ai, "get_api_key", lambda: "k")
    monkeypatch.setattr(ai, "read_job_page", lambda url, digest: {
        "is_job_posting": True, "company": "Umbrella Health", "title": "Care Coordinator", "location": "Austin, TX",
        "posting_text": "Coordinate patient care.",
        "questions": [{"label": "Do you have a valid driver's license?", "required": True, "options": ["Yes", "No"]}],
    })
    got = client.post("/api/read-pasted", json={"text": page}).json()
    assert got["company"] == "Umbrella Health" and got["source"] == "Claude"
    assert got["questions_text"] == "Do you have a valid driver's license?  [Options: Yes / No]  [Required]"

    assert client.post("/api/read-pasted", json={"text": "too short"}).status_code == 400
