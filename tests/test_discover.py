"""Suggested jobs: sources, her preferences as guardrails, ranking with and without Claude."""

import json
import os
import tempfile
from datetime import datetime, timedelta, timezone

import httpx
import pytest

os.environ.setdefault("JAA_DATA_DIR", tempfile.mkdtemp())
os.environ["JAA_NO_BACKGROUND"] = "1"

from fastapi.testclient import TestClient  # noqa: E402

from app import ai, db, discover, fetcher, main  # noqa: E402
from app.models import FollowedCompany  # noqa: E402

NOW = datetime.now(timezone.utc)
RECENT = (NOW - timedelta(days=2)).isoformat()
OLD = (NOW - timedelta(days=40)).isoformat()

PROFILE = {
    "name": "Jane Doe",
    "headline": "Healthcare operations leader",
    "experiences": [{"id": "e1", "company": "Acme Health", "title": "Operations Manager", "accomplishments": [
        {"id": "e1a1", "text": "Cut intake time 30%"}]}],
    "skills": ["Process improvement", "Epic", "Team leadership"],
}

PLACES = {"austin, tx": (30.27, -97.74), "round rock, tx": (30.51, -97.68), "dallas, tx": (32.78, -96.80)}

GREENHOUSE = {"jobs": [
    {"id": 1, "title": "Operations Manager", "location": {"name": "Round Rock, TX"}, "absolute_url": "https://acme.com/jobs/1",
     "updated_at": RECENT, "content": "&lt;p&gt;Run clinic operations. Epic experience a plus. Team leadership.&lt;/p&gt;"},
    {"id": 2, "title": "Operations Manager", "location": {"name": "Dallas, TX"}, "absolute_url": "https://acme.com/jobs/2",
     "updated_at": RECENT, "content": "&lt;p&gt;Same job, far away.&lt;/p&gt;"},
    {"id": 3, "title": "Senior Operations Manager - Night Shift", "location": {"name": "Austin, TX"}, "absolute_url": "x",
     "updated_at": RECENT, "content": "nights"},
    {"id": 4, "title": "Operations Manager", "location": {"name": "Austin, TX"}, "absolute_url": "y",
     "updated_at": OLD, "content": "old"},
]}

LEVER = [
    {"id": "abc", "text": "Clinic Operations Lead", "categories": {"location": "Austin, TX", "commitment": "Full-time"},
     "workplaceType": "hybrid", "hostedUrl": "https://jobs.lever.co/beta/abc", "createdAt": int(NOW.timestamp() * 1000),
     "descriptionPlain": "Lead process improvement across clinics.", "salaryRange": {"min": 90000, "max": 110000, "interval": "per-year-salary"}},
    {"id": "low", "text": "Operations Manager", "categories": {"location": "Austin, TX", "commitment": "Full-time"},
     "workplaceType": "on-site", "hostedUrl": "https://jobs.lever.co/beta/low", "createdAt": int(NOW.timestamp() * 1000),
     "descriptionPlain": "Low pay.", "salaryRange": {"min": 40000, "max": 50000, "interval": "per-year-salary"}},
    {"id": "pt", "text": "Operations Manager", "categories": {"location": "Austin, TX", "commitment": "Part-time"},
     "workplaceType": "on-site", "hostedUrl": "https://jobs.lever.co/beta/pt", "createdAt": int(NOW.timestamp() * 1000),
     "descriptionPlain": "Part time."},
]

ASHBY = {"jobs": [
    {"id": "r1", "title": " Remote Operations Manager", "location": "Remote (US)", "workplaceType": "Remote", "isListed": True,
     "employmentType": "FullTime", "publishedAt": RECENT, "jobUrl": "https://jobs.ashbyhq.com/gamma/r1",
     "descriptionPlain": "Remote ops role using Epic.",
     "compensation": {"compensationTierSummary": "$100K – $130K", "summaryComponents": [
         {"compensationType": "Salary", "interval": "1 YEAR", "minValue": 100000, "maxValue": 130000}]}},
    {"id": "hidden", "title": "Unlisted", "isListed": False, "jobUrl": "https://jobs.ashbyhq.com/gamma/hidden"},
]}

MUSE = {"page": 0, "page_count": 1, "results": [
    {"id": 77, "name": "Program Manager, Operations", "company": {"name": "Muse Co"}, "locations": [{"name": "Austin, TX"}],
     "publication_date": RECENT, "refs": {"landing_page": "https://www.themuse.com/jobs/museco/pm"},
     "contents": "<p>Hybrid role. Process improvement.</p>", "levels": [{"name": "Mid Level"}]},
]}

REMOTIVE = {"jobs": [
    {"id": 5, "title": "Operations Manager", "company_name": "Faraway Ltd", "candidate_required_location": "Europe only",
     "url": "https://remotive.com/remote-jobs/5", "publication_date": RECENT, "description": "<p>ops</p>", "salary": ""},
    {"id": 6, "title": "Healthcare Operations Manager", "company_name": "Remote Health", "candidate_required_location": "USA",
     "url": "https://remotive.com/remote-jobs/6", "publication_date": RECENT, "description": "<p>Epic, team leadership</p>",
     "salary": "$95k - $120k", "job_type": "full_time"},
]}

ADZUNA = {"results": [
    {"id": "9", "title": "Operations <strong>Manager</strong>", "company": {"display_name": "Zed Clinics"},
     "location": {"display_name": "Austin, Travis County"}, "latitude": 30.3, "longitude": -97.7, "salary_min": 85000,
     "salary_max": 85000, "salary_is_predicted": "1", "contract_time": "full_time", "created": RECENT,
     "redirect_url": "https://www.adzuna.com/land/ad/9", "description": "Run operations..."},
]}

CALLS: list[str] = []


def handler(request: httpx.Request) -> httpx.Response:
    url = str(request.url)
    CALLS.append(url)
    host = request.url.host
    if host == "nominatim.openstreetmap.org":
        q = request.url.params["q"].lower()
        hit = PLACES.get(q)
        return httpx.Response(200, json=[{"lat": str(hit[0]), "lon": str(hit[1])}] if hit else [])
    if host == "boards-api.greenhouse.io":
        return httpx.Response(200, json=GREENHOUSE)
    if host == "api.lever.co":
        return httpx.Response(200, json=LEVER)
    if host == "api.ashbyhq.com":
        return httpx.Response(200, json=ASHBY)
    if host == "www.themuse.com":
        return httpx.Response(200, json=MUSE)
    if host == "remotive.com":
        return httpx.Response(200, json=REMOTIVE)
    if host == "api.adzuna.com":
        return httpx.Response(200, json=ADZUNA)
    if host == "careers.example.com":
        return httpx.Response(200, text='<iframe src="https://job-boards.greenhouse.io/embed/job_board?for=acme"></iframe>')
    return httpx.Response(404)


TRANSPORT = httpx.MockTransport(handler)


@pytest.fixture(autouse=True)
def fresh_db(monkeypatch, tmp_path):
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "t.db")
    db.init()
    db.kv_set("profile", PROFILE)
    db.kv_set("search_prefs", {
        "roles": ["Operations Manager"], "home": "Austin, TX", "distance_miles": 30,
        "work_modes": ["remote", "hybrid", "onsite"], "min_salary": 60000, "job_types": ["full_time"],
        "avoid": ["night shift"], "companies": [
            {"name": "Acme", "ats": "Greenhouse", "token": "acme"},
            {"name": "Beta", "ats": "Lever", "token": "beta"},
            {"name": "Gamma", "ats": "Ashby", "token": "gamma"},
        ],
    })
    monkeypatch.setattr(ai, "get_api_key", lambda: None)
    CALLS.clear()


def run(**kw):
    return discover.refresh(transport=TRANSPORT, sleep=lambda s: None, **kw)


def titles(statuses=("new",)):
    return sorted(f"{l['data']['company']}: {l['data']['title']}" for l in db.list_leads(statuses))


def test_guardrails_apply_her_preferences():
    run()
    got = titles()
    assert "Acme: Operations Manager" in got  # Round Rock, ~17 mi away
    assert sum(1 for t in got if t == "Acme: Operations Manager") == 1  # the Dallas one is too far (and a duplicate title)
    assert not any("Night Shift" in t for t in got)  # avoid list
    assert "Beta: Clinic Operations Lead" in got
    assert "Gamma: Remote Operations Manager" in got
    assert "Remote Health: Healthcare Operations Manager" in got
    assert "Faraway Ltd: Operations Manager" not in got  # remote, but Europe only
    for l in db.list_leads(("new",)):
        assert l["data"]["url"] not in ("https://jobs.lever.co/beta/low", "https://jobs.lever.co/beta/pt")  # pay, part-time
    assert not any("Unlisted" in t for t in got)
    acme = next(l for l in db.list_leads(("new",)) if l["data"]["company"] == "Acme")
    assert 10 < acme["data"]["distance_mi"] < 30


def test_work_style_and_distance_filters():
    prefs = discover.get_prefs()
    prefs.work_modes = ["remote"]
    db.kv_set("search_prefs", prefs.model_dump())
    run()
    for l in db.list_leads(("new",)):
        assert l["data"]["workplace"] in ("remote", "unknown")
    assert "Beta: Clinic Operations Lead" not in titles()  # hybrid


def test_keyword_ranking_without_claude():
    run()
    f = discover.feed()
    assert f["has_claude"] is False
    assert f["leads"] and all(l["by"] == "keywords" for l in f["leads"])
    top = f["leads"][0]
    assert "Operations Manager" in top["why"] or "Mentions your skills" in top["why"]
    scores = [l["score"] for l in f["leads"]]
    assert scores == sorted(scores, reverse=True)


def test_claude_ranking_with_guardrails(monkeypatch):
    seen = {}

    def fake_assess(leads, profile, prefs, feedback):
        seen["n"] = seen.get("n", 0) + len(leads)
        out = [{"id": l["id"], "score": 150 if "Remote" in l["title"] else 40, "why": "Your ops work fits.", "concerns": [],
                "workplace": "remote", "meets_preferences": "Clinic" not in l["title"], "preference_note": ""} for l in leads]
        out.append({"id": "999999", "score": 100, "why": "made up", "workplace": "remote", "meets_preferences": True})
        return out

    monkeypatch.setattr(ai, "get_api_key", lambda: "sk-test")
    run(assessor=fake_assess)
    assert seen["n"] == len(db.list_leads(("new", "hidden")))
    f = discover.feed()
    assert f["leads"][0]["score"] == 100  # clamped
    assert all(l["score"] >= 50 for l in f["leads"])  # weak fits stay out of her feed
    assert "Beta: Clinic Operations Lead" in titles(("hidden",))
    # Nothing changed, so a second refresh doesn't ask Claude again.
    seen.clear()
    run(assessor=fake_assess)
    assert not seen


def test_remotive_called_at_most_every_six_hours():
    run()
    run()
    assert sum(1 for c in CALLS if "remotive.com" in c) == 1
    assert "Remote Health: Healthcare Operations Manager" in titles()  # still shown from the cache


def test_adzuna_only_with_keys_and_uses_km():
    run()
    assert not any("adzuna" in c for c in CALLS)
    db.kv_set("settings", {"adzuna_app_id": "id", "adzuna_app_key": "key"})
    run()
    az = [c for c in CALLS if "api.adzuna.com" in c]
    assert az and any("distance=48" in c for c in az)
    lead = next(l for l in db.list_leads(("new",)) if l["source"] == "adzuna")
    assert lead["data"]["title"] == "Operations Manager"
    assert "estimate" in lead["data"]["salary_text"]


def test_her_choices_survive_refresh_and_start_application(monkeypatch):
    run()
    client = TestClient(main.app)
    f = client.get("/api/discover").json()
    first, second = f["leads"][0], f["leads"][1]
    assert client.post(f"/api/leads/{first['id']}/status", json={"status": "saved"}).status_code == 200
    client.post(f"/api/leads/{second['id']}/status", json={"status": "dismissed", "reason": "Too junior"})
    run()
    f = client.get("/api/discover").json()
    assert [l["id"] for l in f["saved"]] == [first["id"]]
    assert f["passed"][0]["dismiss_reason"] == "Too junior"
    assert second["id"] not in [l["id"] for l in f["leads"]]

    monkeypatch.setattr(fetcher, "fetch_job", lambda url, ats, reader=None: fetcher.FetchedJob(
        ats="Greenhouse", posting_text="Full posting text " * 50, questions=[fetcher.Question(label="Why us?")]))
    r = client.post(f"/api/leads/{first['id']}/start").json()
    job = client.get(f"/api/jobs/{r['id']}").json()["job"]
    assert job["title"] == first["title"] and "Why us?" in job["questions_text"]
    assert "Suggested by Tailor" in job["notes"]
    assert client.post(f"/api/leads/{first['id']}/start").json()["id"] == r["id"]  # no duplicate job
    run()
    assert first["id"] not in [l["id"] for l in client.get("/api/discover").json()["leads"]]


def test_start_application_falls_back_to_summary(monkeypatch):
    run()
    client = TestClient(main.app)
    lead = client.get("/api/discover").json()["leads"][0]

    def boom(*a, **k):
        raise fetcher.FetchError("blocked")

    monkeypatch.setattr(fetcher, "fetch_job", boom)
    r = client.post(f"/api/leads/{lead['id']}/start").json()
    assert "blocked" in r["message"]
    assert client.get(f"/api/jobs/{r['id']}").json()["job"]["posting_text"]


def test_follow_company_from_its_careers_page():
    co, count = discover.resolve_company("https://careers.example.com/open-roles", transport=TRANSPORT)
    assert (co.ats, co.token, count) == ("Greenhouse", "acme", 4)
    co, _ = discover.resolve_company("jobs.lever.co/beta", "Beta Inc", transport=TRANSPORT)
    assert (co.ats, co.token, co.name) == ("Lever", "beta", "Beta Inc")
    with pytest.raises(discover.SourceError):
        discover.resolve_company("https://nowhere.example.org", transport=TRANSPORT)


def test_prefs_endpoint_and_suggest_roles(monkeypatch):
    started = []
    monkeypatch.setattr(discover, "start_refresh", lambda: started.append(1) or True)
    client = TestClient(main.app)
    prefs = client.get("/api/discover").json()["prefs"]
    prefs["roles"] = ["  Program Manager ", ""]
    prefs["distance_miles"] = 50
    out = client.put("/api/discover/prefs", json=prefs).json()
    assert out["prefs"]["roles"] == ["Program Manager"] and started
    r = client.post("/api/discover/suggest-roles").json()
    assert r["by"] == "profile" and "Operations Manager" in r["roles"]
    assert client.put("/api/discover/prefs", json={**prefs, "work_modes": ["moon"]}).status_code == 422


def test_salary_and_place_parsing():
    assert discover.parse_salary_text("$80k - $100k") == (80000, 100000)
    assert discover.parse_salary_text("$45/hr") == (45 * 2080, 45 * 2080)
    assert discover.parse_salary_text("Competitive") == (None, None)
    assert discover.first_place("Remote (US) · Miami, FL") == "Miami, FL"
    assert discover.region_ok("USA Only", "United States")
    assert discover.region_ok("Worldwide", "United States")
    assert not discover.region_ok("Europe", "United States")
    assert discover.guess_workplace("Hybrid in Austin") == "hybrid"
