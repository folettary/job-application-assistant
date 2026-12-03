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


NEOGOV_ITEM = """<div class="row-fluid question-item">
  <div class="span1 text-right question-index-container"><span class="question-index{req}">{n}</span></div>
  <div class="span11 question-container"><span>{label}</span><ul>{opts}</ul></div>
</div>"""
NEOGOV_TERMS = """<form><label><input type="checkbox"> I accept the Privacy Policy and Terms of Use. ( required )</label></form>"""
NEOGOV_JSONLD = """<script type="application/ld+json">{"@context":"https://schema.org","@type":"JobPosting","title":"Environmental Health Specialist III",
"hiringOrganization":{"name":"County of Monterey"},"description":"<p>Inspect food facilities, pools and permitted sites across the county, investigate complaints, enforce state and local codes, and lead complex environmental health programs with other agencies, businesses and the public.</p>"}</script>"""


def _neogov_page(questions_html: str) -> str:
    return f"""<html><head><title>Job Opportunities | County of Monterey</title>{NEOGOV_JSONLD}</head><body>
{NEOGOV_TERMS}<div id="details-info" class="tab-pane active">Posting</div>
<div id="details-questions" class="job-details-questions tab-pane"><dl><dt></dt><dd>{questions_html}</dd></dl></div></body></html>"""


def test_governmentjobs_reads_supplemental_questions():
    items = "".join([
        NEOGOV_ITEM.format(req=" required", n="01", label="Are you able to read, speak and write effectively in English and Spanish? (Select One)", opts="<li>Yes</li><li>No</li>"),
        NEOGOV_ITEM.format(req=" required", n="02", label="Please describe your experience with\n   permitted and unpermitted facilities.", opts=""),
        NEOGOV_ITEM.format(req="", n="03", label="How did you hear about this position?", opts="<li>Website</li><li>Referral</li>"),
    ])
    page = _neogov_page(items)
    t = httpx.MockTransport(lambda r: httpx.Response(200, text=page))
    job = fetcher.fetch_job("https://www.governmentjobs.com/careers/montereycounty/jobs/5303480/ehs-iii", "GovernmentJobs", t).to_dict()
    assert job["company"] == "County of Monterey" and job["title"] == "Environmental Health Specialist III"
    assert job["questions_text"].splitlines() == [
        "Are you able to read, speak and write effectively in English and Spanish? (Select One)  [Options: Yes / No]  [Required]",
        "Please describe your experience with permitted and unpermitted facilities.  [Required]",
        "How did you hear about this position?  [Options: Website / Referral]",
    ]
    assert "Privacy" not in job["questions_text"] and not job["message"]


def test_governmentjobs_without_questions_explains_sign_in():
    t = httpx.MockTransport(lambda r: httpx.Response(200, text=_neogov_page("")))
    job = fetcher.fetch_job("https://www.governmentjobs.com/careers/montereycounty/jobs/1/x", "GovernmentJobs", t).to_dict()
    assert job["question_count"] == 0
    assert "GovernmentJobs shows its supplemental questions only after you sign in" in job["message"]


def test_generic_skips_site_chrome_forms_and_boilerplate():
    page = GENERIC.replace("<body>", """<body><form id="login"><label>Username</label><input type="password"></form>
<form class="site-search"><label>Keywords</label></form>
<form><label>Sign up for job alerts</label><label>I accept the Privacy Policy</label></form>""")
    t = httpx.MockTransport(lambda r: httpx.Response(200, text=page))
    job = fetcher.fetch_job("https://umbrella.example.com/jobs/9", "", t).to_dict()
    assert job["questions_text"] == "What draws you to patient care?"


# ---------- Claude page reading ----------

QUESTIONS_TAB = """<html><head><title>Analyst | City of Springfield</title></head><body>
<form id="cookieForm"><label>I accept the Privacy Policy</label><input type="checkbox"></form>
<main><h1>Analyst</h1><p>Analyze city budgets and present findings to council. """ + ("Details. " * 40) + """</p></main>
<div id="questions" style="display:none"><ol><li>Do you have a BA? Yes / No</li><li>Describe your budget experience.</li></ol></div>
<form id="apply"><label for="q1">Years of experience</label><select id="q1" required><option>0-2</option><option>3+</option></select>
<label for="em">Email</label><input id="em" name="email"></form>
</body></html>"""


def _page(_r):
    return httpx.Response(200, text=QUESTIONS_TAB)


def test_digest_includes_hidden_tabs_and_controls_not_chrome():
    from bs4 import BeautifulSoup

    d = fetcher.page_digest(BeautifulSoup(QUESTIONS_TAB, "html.parser"))
    assert "Describe your budget experience." in d
    assert "[select] Years of experience  options: 0-2 / 3+  (required)" in d
    assert "FORM CONTROLS" in d and "Privacy Policy" not in d.split("PAGE TEXT")[0]


def test_claude_reads_unfamiliar_page():
    seen = {}

    def reader(url, digest):
        seen["digest"] = digest
        return {
            "is_job_posting": True, "company": "City of Springfield", "title": "Analyst", "location": "",
            "posting_text": "Analyze city budgets and present findings to council. " * 5,
            "questions": [
                {"label": "Do you have a BA?", "required": True, "options": ["Yes", "No"], "kind": "custom"},
                {"label": "Describe your budget experience.", "required": True, "options": [], "kind": "custom"},
                {"label": "Email", "required": True},  # a contact field slipping through is still filtered
            ],
            "questions_note": "",
        }

    job = fetcher.fetch_job("https://springfield.example.gov/jobs/1", "", httpx.MockTransport(_page), reader).to_dict()
    assert "Describe your budget experience." in seen["digest"]
    assert job["source"] == "Claude" and job["company"] == "City of Springfield"
    assert job["questions_text"].splitlines() == [
        "Do you have a BA?  [Options: Yes / No]  [Required]",
        "Describe your budget experience.  [Required]",
    ]
    assert "quick check" in job["message"]


def test_known_systems_skip_claude():
    def reader(*_a):
        raise AssertionError("should not be called for Greenhouse")

    job = fetcher.fetch_job("https://job-boards.greenhouse.io/globex/jobs/123", "Greenhouse", T, reader).to_dict()
    assert job["source"] == "site data"


def test_claude_failure_falls_back_to_scan():
    def reader(*_a):
        raise RuntimeError("no key")

    job = fetcher.fetch_job("https://springfield.example.gov/jobs/1", "", httpx.MockTransport(_page), reader).to_dict()
    assert job["source"] == "page scan"
    assert "Years of experience" in job["questions_text"]
    assert "Privacy" not in job["questions_text"]


def test_not_a_job_page():
    job = fetcher.fetch_job(
        "https://springfield.example.gov/jobs/1", "", httpx.MockTransport(_page),
        lambda *_a: {"is_job_posting": False},
    ).to_dict()
    assert "doesn't look like a job posting" in job["message"]


def test_claude_reviews_site_data_when_available():
    seen = {}

    def reader(url, digest):
        seen["digest"] = digest
        return {"is_job_posting": True, "company": "", "title": "", "questions": [
            {"label": "Why do you want to work at Globex?", "required": True},
            {"label": "Will you require sponsorship?", "required": True, "options": ["Yes", "No"]},
            {"label": "Gender", "kind": "eeo"},
        ]}

    job = fetcher.fetch_job("https://job-boards.greenhouse.io/globex/jobs/123", "Greenhouse", T, reader=reader).to_dict()
    assert "Will you require sponsorship?  [Options: Yes / No]" in seen["digest"]  # site data given as context
    assert job["source"] == "site data + Claude" and job["company"] == "Globex"
    assert job["questions_text"].splitlines()[1] == "Will you require sponsorship?  [Options: Yes / No]  [Required]"

    def broken(url, digest):
        raise RuntimeError("no key")

    job = fetcher.fetch_job("https://job-boards.greenhouse.io/globex/jobs/123", "Greenhouse", T, reader=broken).to_dict()
    assert job["source"] == "site data" and len(job["questions_text"].splitlines()) == 3
