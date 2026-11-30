"""Fetcher tests against recorded-shape responses (no network)."""

import json

import httpx
import pytest

from app import fetcher

GREENHOUSE = {
    "title": "Director of Operations",
    "location": {"name": "Austin, TX"},
    "company_name": "Globex",
    "content": "&lt;p&gt;Lead our clinic operations.&lt;/p&gt;&lt;ul&gt;&lt;li&gt;5+ years ops&lt;/li&gt;&lt;/ul&gt;",
    "questions": [
        {"label": "First Name", "required": True, "fields": [{"name": "first_name", "type": "input_text"}]},
        {"label": "Resume/CV", "required": True, "fields": [{"name": "resume", "type": "input_file"}]},
        {"label": "Why do you want to work at Globex?", "required": True, "fields": [{"name": "question_1", "type": "textarea"}]},
        {
            "label": "Will you require sponsorship?",
            "required": True,
            "fields": [{"name": "question_2", "type": "multi_value_single_select", "values": [{"label": "Yes", "value": 1}, {"label": "No", "value": 0}]}],
        },
    ],
    "demographic_questions": {"questions": [{"label": "What is your gender?", "answer_options": [{"label": "Woman"}, {"label": "Man"}]}]},
}

LEVER_POSTING = {
    "text": "Program Manager",
    "categories": {"location": "Remote"},
    "descriptionPlain": "We run programs.",
    "lists": [{"text": "Requirements", "content": "<li>PMP</li><li>Excel</li>"}],
    "additionalPlain": "Benefits galore.",
}
LEVER_CARD = {"fields": [{"type": "textarea", "text": "Describe a program you turned around", "required": True}, {"type": "multiple-choice", "text": "Years of experience", "required": False, "options": [{"text": "0-3"}, {"text": "4+"}]}]}
LEVER_APPLY = f"""<form><input type="hidden" name="cards[abc-123][baseTemplate]" value='{json.dumps(LEVER_CARD)}'>
<div class="eeo-section"><div class="application-label">Gender</div></div></form>"""

WORKDAY = {"jobPostingInfo": {"title": "Ops Analyst", "location": "Austin", "jobDescription": "<p>Analyze things.</p>"}, "hiringOrganization": {"name": "Initech"}}

GENERIC = """<html><head><title>Careers</title><script type="application/ld+json">
{"@context":"https://schema.org","@type":"JobPosting","title":"Care Coordinator","hiringOrganization":{"name":"Umbrella"},"description":"<p>Coordinate care for patients across our network of clinics. You will work with nurses, physicians and families every day to make sure nothing falls through the cracks, and you will own scheduling, follow-ups and reporting.</p>"}
</script></head><body><form><label>Email *</label><label>What draws you to patient care? *</label></form></body></html>"""


def handler(request: httpx.Request) -> httpx.Response:
    url = str(request.url)
    if url.startswith("https://boards-api.greenhouse.io/v1/boards/globex/jobs/123"):
        assert request.url.params["questions"] == "true"
        return httpx.Response(200, json=GREENHOUSE)
    if url == "https://api.lever.co/v0/postings/acme/abc-def":
        return httpx.Response(200, json=LEVER_POSTING)
    if url == "https://jobs.lever.co/acme/abc-def/apply":
        return httpx.Response(200, text=LEVER_APPLY)
    if url == "https://initech.wd5.myworkdayjobs.com/wday/cxs/initech/External/job/Austin-TX/Ops-Analyst_R1":
        return httpx.Response(200, json=WORKDAY)
    if url == "https://umbrella.example.com/jobs/9":
        return httpx.Response(200, text=GENERIC)
    if url.startswith("https://jobs.ashbyhq.com/api/non-user-graphql"):
        body = json.loads(request.content)
        assert body["variables"] == {"organizationHostedJobsPageName": "hooli", "jobPostingId": "uuid-1"}
        return httpx.Response(200, json={"data": {"jobPosting": {
            "title": "Chief of Staff", "locationName": "NYC", "descriptionHtml": "<p>Run the office.</p>",
            "applicationForm": {"sections": [{"fieldEntries": [
                {"field": {"title": "Name", "type": "String"}, "isRequired": True},
                {"field": {"title": "Why Hooli?", "type": "LongText"}, "isRequired": True},
                {"field": {"title": "Work setup", "type": "ValueSelect", "selectableValues": [{"label": "Remote"}, {"label": "Hybrid"}]}, "isRequired": False},
            ]}]},
            "surveyForms": [],
        }}})
    return httpx.Response(404)


T = httpx.MockTransport(handler)


def test_greenhouse_pulls_custom_questions():
    job = fetcher.fetch_job("https://job-boards.greenhouse.io/globex/jobs/123", "Greenhouse", T).to_dict()
    assert job["company"] == "Globex" and job["title"] == "Director of Operations"
    assert "Lead our clinic operations." in job["posting_text"] and "- 5+ years ops" in job["posting_text"]
    lines = job["questions_text"].splitlines()
    assert lines[0] == "Why do you want to work at Globex?  [Required]"
    assert lines[1] == "Will you require sponsorship?  [Options: Yes / No]  [Required]"
    assert "Voluntary EEO" in lines[2]
    assert not any("First Name" in l or "Resume" in l for l in lines)
    assert job["questions_found"]


def test_lever_pulls_cards():
    job = fetcher.fetch_job("https://jobs.lever.co/acme/abc-def", "Lever", T).to_dict()
    assert job["title"] == "Program Manager"
    assert "Requirements" in job["posting_text"] and "PMP" in job["posting_text"]
    lines = job["questions_text"].splitlines()
    assert lines[0] == "Describe a program you turned around  [Required]"
    assert lines[1] == "Years of experience  [Options: 0-3 / 4+]"
    assert "Gender" in lines[2] and "EEO" in lines[2]


def test_ashby():
    job = fetcher.fetch_job("https://jobs.ashbyhq.com/hooli/uuid-1", "Ashby", T).to_dict()
    assert job["title"] == "Chief of Staff"
    assert job["questions_text"].splitlines() == ["Why Hooli?  [Required]", "Work setup  [Options: Remote / Hybrid]"]


def test_workday_posting_and_message():
    job = fetcher.fetch_job("https://initech.wd5.myworkdayjobs.com/en-US/External/job/Austin-TX/Ops-Analyst_R1", "Workday", T).to_dict()
    assert job["company"] == "Initech" and job["title"] == "Ops Analyst"
    assert job["posting_text"] == "Analyze things."
    assert job["question_count"] == 0 and "sign in" in job["message"]


def test_generic_jsonld_and_form_labels():
    job = fetcher.fetch_job("https://umbrella.example.com/jobs/9", "", T).to_dict()
    assert job["company"] == "Umbrella" and job["title"] == "Care Coordinator"
    assert job["questions_text"] == "What draws you to patient care?"


def test_bad_links():
    with pytest.raises(fetcher.FetchError):
        fetcher.fetch_job("not a link", "", T)
    with pytest.raises(fetcher.FetchError):
        fetcher.fetch_job("https://jobs.lever.co/acme/missing", "Lever", T)


def test_aggregators_get_helpful_message_without_fetching():
    with pytest.raises(fetcher.FetchError) as e:
        fetcher.fetch_job("https://www.indeed.com/viewjob?jk=abc", "", T)
    assert "Apply on company site" in str(e.value)
    assert fetcher.aggregator_name("https://www.linkedin.com/jobs/view/1") == "LinkedIn"


def test_blocked_site_message():
    blocked = httpx.MockTransport(lambda r: httpx.Response(403))
    with pytest.raises(fetcher.FetchError) as e:
        fetcher.fetch_job("https://careers.example.com/job/1", "", blocked)
    assert "paste it in by hand" in str(e.value)
