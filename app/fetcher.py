"""Pull a job posting and its application questions from a link.

Greenhouse and Lever expose the posting and the custom form questions publicly, and Ashby's
job-board pages load theirs from a public endpoint, so those come through in full.
Workday postings come from Workday's public job JSON, but Workday and iCIMS only show their
questions after you sign in to that employer's portal, so for those she pastes the questions in.
Anything else: read the page, use its JobPosting data if present, and collect form labels.
"""

from __future__ import annotations

import html as htmllib
import json
import re
from dataclasses import dataclass, field
from urllib.parse import parse_qs, urlparse

import httpx
from bs4 import BeautifulSoup

TIMEOUT = 20.0
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131 Safari/537.36",
    "Accept-Language": "en-US,en;q=0.9",
}

# Fields every form has; these are covered by the contact section of the packet, not drafted.
STANDARD_FIELDS = {
    "first name", "last name", "preferred first name", "preferred name", "full name", "name", "email",
    "phone", "resume/cv", "resume", "cv", "cover letter", "resume text", "cover letter text",
    "location", "location (city)", "current location", "linkedin profile", "linkedin", "linkedin url",
    "website", "portfolio", "github", "twitter", "current company", "org", "urls",
}


class FetchError(RuntimeError):
    pass


@dataclass
class Question:
    label: str
    required: bool = False
    options: list[str] = field(default_factory=list)
    kind: str = "custom"  # custom | eeo
    max_length: int | None = None

    def as_line(self) -> str:
        line = self.label.strip()
        if self.options:
            line += "  [Options: " + " / ".join(self.options) + "]"
        if self.max_length:
            line += f"  [Max {self.max_length} characters]"
        if self.kind == "eeo":
            line += "  [Voluntary EEO: answer yourself]"
        elif self.required:
            line += "  [Required]"
        return line


@dataclass
class FetchedJob:
    ats: str
    company: str = ""
    title: str = ""
    location: str = ""
    posting_text: str = ""
    questions: list[Question] = field(default_factory=list)
    questions_found: bool = False
    message: str = ""
    source: str = "site data"  # site data | site data + Claude | Claude | page scan | pasted

    def to_dict(self) -> dict:
        return {
            "ats": self.ats,
            "company": self.company,
            "title": self.title,
            "location": self.location,
            "posting_text": self.posting_text,
            "questions_text": "\n".join(q.as_line() for q in self.questions),
            "question_count": len(self.questions),
            "questions_found": self.questions_found,
            "message": self.message,
            "source": self.source,
        }


# ---------- helpers ----------


def html_to_text(raw: str) -> str:
    if not raw:
        return ""
    # Greenhouse returns HTML-escaped HTML.
    if "&lt;" in raw and "<" not in raw:
        raw = htmllib.unescape(raw)
    soup = BeautifulSoup(raw, "html.parser")
    for tag in soup(["script", "style", "noscript", "svg"]):
        tag.decompose()
    for li in soup.find_all("li"):
        li.insert_before("\n- ")
    for br in soup.find_all("br"):
        br.replace_with("\n")
    for block in soup.find_all(["p", "div", "h1", "h2", "h3", "h4", "h5", "ul", "ol", "section", "tr"]):
        block.insert_after("\n")
    text = soup.get_text()
    text = re.sub(r"[ \t\xa0]+", " ", text)
    text = re.sub(r" *\n *", "\n", text)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


# Job boards that aggregate listings and block automated reading. The real application
# usually lives on the employer's own system, linked from "Apply on company site".
AGGREGATORS = {
    "indeed.com": "Indeed",
    "linkedin.com": "LinkedIn",
    "glassdoor.com": "Glassdoor",
    "ziprecruiter.com": "ZipRecruiter",
    "monster.com": "Monster",
    "simplyhired.com": "SimplyHired",
    "dice.com": "Dice",
}


def aggregator_name(url: str) -> str:
    host = (urlparse(url).hostname or "").lower()
    for suffix, name in AGGREGATORS.items():
        if host == suffix or host.endswith("." + suffix):
            return name
    return ""


def aggregator_message(name: str) -> str:
    return (
        f"{name} doesn't let apps read its job pages, so paste the page instead: on the {name} listing press Cmd+A, "
        f"then Cmd+C, and paste it in the box below. Tip: if the listing has \"Apply on company site\", that link "
        f"usually works here directly and brings the application questions with it."
    )


def _get(client: httpx.Client, url: str, **kw) -> httpx.Response:
    try:
        r = client.get(url, **kw)
    except httpx.HTTPError as e:
        raise FetchError(f"Couldn't reach {urlparse(url).hostname}: {e.__class__.__name__}") from e
    if r.status_code == 404:
        raise FetchError("That job wasn't found. It may have been closed or the link is incomplete.")
    if r.status_code in (401, 403, 429):
        raise FetchError(
            f"{urlparse(url).hostname} blocks apps from reading its pages. "
            "Copy the job description from the page and paste it in by hand."
        )
    if r.status_code >= 400:
        raise FetchError(f"The site answered with an error ({r.status_code}).")
    return r


def _is_standard(label: str) -> bool:
    return label.strip().rstrip("*").strip().lower() in STANDARD_FIELDS


def _dedupe(questions: list[Question]) -> list[Question]:
    seen, out = set(), []
    for q in questions:
        key = q.label.strip().lower()
        if key and key not in seen and not _is_standard(q.label):
            seen.add(key)
            out.append(q)
    return out


# ---------- Greenhouse ----------


def _greenhouse_ids(url: str) -> tuple[str, str] | None:
    u = urlparse(url)
    host = (u.hostname or "").lower()
    if host.endswith("greenhouse.io"):
        m = re.search(r"/([^/]+)/jobs/(\d+)", u.path)
        if m:
            return m.group(1), m.group(2)
        qs = parse_qs(u.query)
        if "for" in qs and "token" in qs:  # embed links: /embed/job_app?for=acme&token=123
            return qs["for"][0], qs["token"][0]
    return None


def fetch_greenhouse(client: httpx.Client, board: str, job_id: str) -> FetchedJob:
    data = _get(client, f"https://boards-api.greenhouse.io/v1/boards/{board}/jobs/{job_id}", params={"questions": "true"}).json()
    job = FetchedJob(ats="Greenhouse", questions_found=True)
    job.title = data.get("title", "")
    job.location = (data.get("location") or {}).get("name", "")
    job.company = data.get("company_name") or board.replace("-", " ").title()
    job.posting_text = html_to_text(data.get("content", ""))

    qs: list[Question] = []
    for q in (data.get("questions") or []) + (data.get("location_questions") or []):
        fields = q.get("fields") or []
        opts = [v.get("label", "") for f in fields for v in (f.get("values") or [])]
        qs.append(Question(label=q.get("label", ""), required=bool(q.get("required")), options=opts))
    for block in data.get("compliance") or []:
        for q in block.get("questions") or []:
            opts = [v.get("label", "") for f in (q.get("fields") or []) for v in (f.get("values") or [])]
            qs.append(Question(label=q.get("label", ""), options=opts, kind="eeo"))
    demo = data.get("demographic_questions") or {}
    for q in demo.get("questions") or []:
        opts = [o.get("label", "") for o in (q.get("answer_options") or [])]
        qs.append(Question(label=q.get("label", ""), options=opts, kind="eeo"))
    job.questions = _dedupe(qs)
    return job


# ---------- Lever ----------


def _lever_ids(url: str) -> tuple[str, str, str] | None:
    u = urlparse(url)
    host = (u.hostname or "").lower()
    if host in ("jobs.lever.co", "jobs.eu.lever.co"):
        parts = [p for p in u.path.split("/") if p]
        if len(parts) >= 2:
            api = "api.eu.lever.co" if ".eu." in host else "api.lever.co"
            return host, api, f"{parts[0]}/{parts[1]}"
    return None


def fetch_lever(client: httpx.Client, host: str, api_host: str, site_and_id: str) -> FetchedJob:
    site, posting_id = site_and_id.split("/")
    data = _get(client, f"https://{api_host}/v0/postings/{site}/{posting_id}").json()
    job = FetchedJob(ats="Lever")
    job.title = data.get("text", "")
    job.location = (data.get("categories") or {}).get("location", "")
    job.company = site.replace("-", " ").title()
    parts = [data.get("descriptionPlain") or html_to_text(data.get("description", ""))]
    for lst in data.get("lists") or []:
        parts.append(lst.get("text", "") + "\n" + html_to_text(lst.get("content", "")))
    parts.append(data.get("additionalPlain") or html_to_text(data.get("additional", "")))
    job.posting_text = "\n\n".join(p.strip() for p in parts if p and p.strip())

    # Custom questions live on the apply page as JSON "cards".
    page = _get(client, f"https://{host}/{site}/{posting_id}/apply").text
    job.questions = _dedupe(parse_lever_apply_page(page))
    job.questions_found = True
    return job


def parse_lever_apply_page(page: str) -> list[Question]:
    soup = BeautifulSoup(page, "html.parser")
    qs: list[Question] = []
    for inp in soup.find_all("input", attrs={"name": re.compile(r"^cards\[.+\]\[baseTemplate\]$")}):
        try:
            card = json.loads(inp.get("value", "{}"))
        except json.JSONDecodeError:
            continue
        for f in card.get("fields") or []:
            opts = [o.get("text", "") for o in (f.get("options") or [])]
            qs.append(Question(label=f.get("text", ""), required=bool(f.get("required")), options=opts))
    if not qs:  # Fallback: visible labels in the custom question section
        for lab in soup.select(".application-question .application-label, .custom-question .application-label"):
            qs.append(Question(label=lab.get_text(" ", strip=True).rstrip("✱* ").strip()))
    for sel in soup.select(".eeo-section .application-label, [name^='eeo[']"):
        label = sel.get_text(" ", strip=True) if sel.name != "select" else sel.get("name", "")
        if label:
            qs.append(Question(label=label, kind="eeo"))
    return qs


# ---------- Ashby ----------

ASHBY_QUERY = """query ApiJobPosting($organizationHostedJobsPageName: String!, $jobPostingId: String!) {
  jobPosting(organizationHostedJobsPageName: $organizationHostedJobsPageName, jobPostingId: $jobPostingId) {
    title locationName descriptionHtml
    applicationForm { sections { title fieldEntries { field isRequired } } }
    surveyForms { sections { title fieldEntries { field isRequired } } }
  }
}"""


def _ashby_ids(url: str) -> tuple[str, str] | None:
    u = urlparse(url)
    if (u.hostname or "").lower() == "jobs.ashbyhq.com":
        parts = [p for p in u.path.split("/") if p]
        if len(parts) >= 2:
            return parts[0], parts[1]
    return None


def fetch_ashby(client: httpx.Client, org: str, posting_id: str) -> FetchedJob:
    try:
        r = client.post(
            "https://jobs.ashbyhq.com/api/non-user-graphql",
            params={"op": "ApiJobPosting"},
            json={
                "operationName": "ApiJobPosting",
                "variables": {"organizationHostedJobsPageName": org, "jobPostingId": posting_id},
                "query": ASHBY_QUERY,
            },
        )
        posting = (r.json().get("data") or {}).get("jobPosting") if r.status_code == 200 else None
    except (httpx.HTTPError, ValueError):
        posting = None
    if not posting:
        raise FetchError("Ashby didn't return this job.")

    job = FetchedJob(ats="Ashby", questions_found=True, company=org.replace("-", " ").title())
    job.title = posting.get("title", "")
    job.location = posting.get("locationName", "")
    job.posting_text = html_to_text(posting.get("descriptionHtml", ""))
    qs: list[Question] = []
    for form_key, kind in (("applicationForm", "custom"), ("surveyForms", "eeo")):
        forms = posting.get(form_key) or []
        forms = forms if isinstance(forms, list) else [forms]
        for form in forms:
            for section in (form or {}).get("sections") or []:
                for entry in section.get("fieldEntries") or []:
                    f = entry.get("field") or {}
                    if f.get("type") in ("File",) and _is_standard(f.get("title", "")):
                        continue
                    opts = [o.get("label", "") for o in (f.get("selectableValues") or [])]
                    qs.append(Question(label=f.get("title", ""), required=bool(entry.get("isRequired")), options=opts, kind=kind))
    job.questions = _dedupe(qs)
    return job


# ---------- Workday ----------


def _workday_ids(url: str) -> tuple[str, str, str, str] | None:
    u = urlparse(url)
    host = (u.hostname or "").lower()
    if not host.endswith("myworkdayjobs.com"):
        return None
    tenant = host.split(".")[0]
    parts = [p for p in u.path.split("/") if p]
    if parts and re.fullmatch(r"[a-z]{2}-[A-Z]{2}", parts[0]):
        parts = parts[1:]
    if "job" not in parts:
        return None
    i = parts.index("job")
    site = parts[0] if i > 0 else ""
    return host, tenant, site, "/".join(parts[i + 1 :])


def fetch_workday(client: httpx.Client, host: str, tenant: str, site: str, path: str) -> FetchedJob:
    data = _get(client, f"https://{host}/wday/cxs/{tenant}/{site}/job/{path}", headers={"Accept": "application/json"}).json()
    info = data.get("jobPostingInfo") or {}
    job = FetchedJob(ats="Workday")
    job.title = info.get("title", "")
    job.location = info.get("location", "")
    job.company = (data.get("hiringOrganization") or {}).get("name") or tenant.title()
    job.posting_text = html_to_text(info.get("jobDescription", ""))
    job.message = (
        "Workday shows its application questions only after you sign in to this employer's portal. "
        "When you reach them, paste them into Application questions and redraft the answers."
    )
    return job


# ---------- GovernmentJobs (NEOGOV) ----------


def _neogov_question(item) -> Question | None:
    box = item.select_one(".question-container")
    label_el = box.find("span", recursive=False) if box else None
    label = re.sub(r"\s+", " ", label_el.get_text(" ", strip=True)) if label_el else ""
    if not label:
        return None
    options = [li.get_text(" ", strip=True) for li in box.select("ul > li")]
    required = item.select_one(".question-index.required") is not None
    return Question(label=label, required=required, options=[o for o in options if o])


# ---------- Generic page ----------

# Site furniture that shows up as form labels but is never an application question.
BOILERPLATE_LABEL = re.compile(
    r"privacy policy|terms of (use|service)|cookie|sign ?in|log ?in|username|password|remember me"
    r"|email alerts?|job alerts?|newsletter|subscribe|^search\b|keywords?$",
    re.I,
)


def _is_site_chrome_form(form) -> bool:
    """Sign-in, search and newsletter forms, not the job application."""
    if form.find("input", type="password"):
        return True
    marker = " ".join(filter(None, [form.get("id", ""), " ".join(form.get("class", [])), form.get("action", ""), form.get("role", "")])).lower()
    return any(w in marker for w in ("login", "signin", "sign-in", "search", "newsletter", "subscribe", "alert"))


def fetch_generic(client: httpx.Client, url: str, ats: str, reader=None) -> FetchedJob:
    target = url
    if ats == "iCIMS" and "in_iframe=1" not in url:
        target = url + ("&" if "?" in url else "?") + "in_iframe=1"
    page = _get(client, target, follow_redirects=True).text

    # Company career pages often embed Greenhouse: ...?gh_jid=123 plus a board token in the page.
    gh_jid = parse_qs(urlparse(url).query).get("gh_jid")
    board = re.search(r"greenhouse\.io/embed/[\w/]+\?for=([\w-]+)", page) or re.search(
        r"(?:job-)?boards(?:-api)?\.greenhouse\.io/(?:v1/boards/)?(?!embed\b)([\w-]+)", page
    )
    if gh_jid and board:
        try:
            return fetch_greenhouse(client, board.group(1), gh_jid[0])
        except FetchError:
            pass

    soup = BeautifulSoup(page, "html.parser")
    job = _scan_page(soup, ats)
    if reader is not None:
        _read_with_claude(job, soup, url, reader)
    return job


def _scan_page(soup: BeautifulSoup, ats: str) -> FetchedJob:
    """Rule-based reading, used when Claude isn't available (no API key) or as a base for it."""
    job = FetchedJob(ats=ats, source="page scan")
    has_jsonld = False

    # schema.org JobPosting is common on career sites.
    for script in soup.find_all("script", type="application/ld+json"):
        try:
            blob = json.loads(script.string or "")
        except (json.JSONDecodeError, TypeError):
            continue
        items = blob if isinstance(blob, list) else blob.get("@graph", [blob]) if isinstance(blob, dict) else []
        for item in items:
            if isinstance(item, dict) and item.get("@type") == "JobPosting":
                job.title = item.get("title", "")
                org = item.get("hiringOrganization") or {}
                job.company = org.get("name", "") if isinstance(org, dict) else ""
                job.posting_text = html_to_text(item.get("description", ""))
                has_jsonld = bool(job.posting_text)
                break

    if not job.posting_text:
        main_el = soup.find("main") or soup.find("article") or soup.body or soup
        job.posting_text = html_to_text(str(main_el))[:20000]
        if not job.title and soup.title:
            job.title = soup.title.get_text(strip=True)

    qs = []
    # NEOGOV (governmentjobs.com) lists the supplemental questions on the posting's Questions tab.
    # Its only <form> is the site's terms-of-use checkbox, so don't read form labels there.
    neogov_items = soup.select("#details-questions .question-item")
    if neogov_items:
        job.ats = job.ats or "GovernmentJobs"
        qs = [q for q in (_neogov_question(item) for item in neogov_items) if q]
    else:
        for form in soup.find_all("form"):
            if _is_site_chrome_form(form):
                continue
            for lab in form.find_all(["label", "legend"]):
                text = lab.get_text(" ", strip=True).rstrip("*✱ ").strip()
                if 3 < len(text) < 400 and not BOILERPLATE_LABEL.search(text):
                    qs.append(Question(label=text))
    job.questions = _dedupe(qs)
    job.questions_found = bool(job.questions)

    if len(job.posting_text) < 200:
        job.message = "This page loads its content in a way the app can't read. Copy the job description from the page and paste it in."
    elif job.ats == "GovernmentJobs" and not job.questions:
        job.message = (
            "GovernmentJobs shows its supplemental questions only after you sign in and start the application. "
            "When you reach them, paste them into Application questions and redraft the answers."
        )
    elif ats in ("iCIMS", "Taleo", "SuccessFactors") and not job.questions:
        job.message = f"{ats} shows its application questions after you sign in. Paste them into Application questions when you reach them."
    elif not job.questions:
        job.message = "No application form was found on this page. If the application has its own questions, paste them in."
    job._has_jsonld = has_jsonld  # type: ignore[attr-defined]
    return job


def page_digest(soup: BeautifulSoup, limit: int = 80000) -> str:
    """Everything a reader needs: the page's text (hidden tabs included) and its form controls."""
    soup = BeautifulSoup(str(soup), "html.parser")  # work on a copy
    parts = []
    title = soup.title.get_text(strip=True) if soup.title else ""
    if title:
        parts.append(f"PAGE TITLE: {title}")
    for script in soup.find_all("script", type="application/ld+json"):
        if script.string and "JobPosting" in script.string:
            parts.append("STRUCTURED JOB DATA (JSON-LD):\n" + script.string.strip()[:15000])
    controls = []
    for form in soup.find_all("form"):
        if _is_site_chrome_form(form):
            continue
        for el in form.find_all(["input", "select", "textarea"]):
            kind = el.get("type", el.name)
            if kind in ("hidden", "submit", "button", "password"):
                continue
            label = ""
            if el.get("id"):
                lab = form.find("label", attrs={"for": el["id"]})
                label = lab.get_text(" ", strip=True) if lab else ""
            label = label or el.get("aria-label") or el.get("placeholder") or el.get("name") or ""
            opts = [o.get_text(" ", strip=True) for o in el.find_all("option")] if el.name == "select" else []
            line = f"- [{kind}] {label}" + (f"  options: {' / '.join(o for o in opts if o)}" if opts else "")
            if el.has_attr("required") or el.get("aria-required") == "true":
                line += "  (required)"
            controls.append(line)
    if controls:
        parts.append("FORM CONTROLS:\n" + "\n".join(controls[:300]))
    body = soup.body or soup
    parts.append("PAGE TEXT (includes content of hidden tabs):\n" + html_to_text(str(body)))
    return "\n\n".join(parts)[:limit]


def questions_from_reading(got: dict) -> list[Question]:
    return _dedupe(
        [
            Question(
                label=q["label"],
                required=bool(q.get("required")),
                options=list(q.get("options") or []),
                kind="eeo" if q.get("kind") == "eeo" else "custom",
                max_length=q.get("max_length"),
            )
            for q in got.get("questions", [])
            if q.get("label")
        ]
    )


def _read_with_claude(job: FetchedJob, soup: BeautifulSoup, url: str, reader) -> None:
    """Let Claude read the page and find the posting and its questions, whatever the site."""
    try:
        got = reader(url, page_digest(soup))
    except Exception as e:  # AI unavailable or failed: keep the rule-based result
        job.message = (job.message + " " if job.message else "") + f"(Claude couldn't read this page: {e})"
        return
    if not got.get("is_job_posting"):
        job.message = "This page doesn't look like a job posting. Check the link, or paste the job description by hand."
        return
    job.source = "Claude"
    for k in ("company", "title", "location"):
        if got.get(k):
            setattr(job, k, got[k])
    # Prefer the employer's own structured description when the page has one; else Claude's cleaned copy.
    if not getattr(job, "_has_jsonld", False) and len(got.get("posting_text", "")) > 150:
        job.posting_text = got["posting_text"]
    job.questions = questions_from_reading(got)
    job.questions_found = bool(job.questions)
    if job.questions:
        job.message = "Claude read this page to find the questions. Give them a quick check against the real application."
    else:
        job.message = got.get("questions_note") or (
            "No application questions are listed on this page. If the application asks its own questions, paste them in."
        )




# ---------- entry point ----------


def fetch_job(url: str, ats: str, transport: httpx.BaseTransport | None = None, reader=None) -> FetchedJob:
    """Known systems are read from their own data (exact and free). Any other page is read by
    Claude when `reader` is given, else by a rule-based scan."""
    url = (url or "").strip()
    if not url.startswith(("http://", "https://")):
        raise FetchError("Paste the full job link, starting with https://")
    if name := aggregator_name(url):
        raise FetchError(aggregator_message(name))
    with httpx.Client(timeout=TIMEOUT, headers=HEADERS, follow_redirects=True, transport=transport) as client:
        known = None
        if ids := _greenhouse_ids(url):
            known = fetch_greenhouse(client, *ids)
        elif ids := _lever_ids(url):
            known = fetch_lever(client, *ids)
        elif ids := _ashby_ids(url):
            try:
                known = fetch_ashby(client, *ids)
            except FetchError:
                pass  # fall through to the page itself
        elif ids := _workday_ids(url):
            known = fetch_workday(client, *ids)
        if known is None:
            return fetch_generic(client, url, ats, reader)
    if reader:
        _review_with_claude(known, url, reader)
    return known


def _review_with_claude(job: FetchedJob, url: str, reader) -> None:
    """The site's own data is the starting point; Claude reads it like a person would, so odd or
    site-specific question formats still come out as clean questions with the right options."""
    digest = (
        f"PAGE TITLE: {job.title} at {job.company}\n\n"
        "THE APPLICATION SYSTEM'S OWN DATA FOR THIS FORM (exact; keep every real question it lists):\n"
        + ("\n".join("- " + q.as_line() for q in job.questions) or "(no questions listed)")
        + f"\n\nJOB POSTING:\n{job.posting_text[:40000]}"
    )
    try:
        got = reader(url, digest)
    except Exception as e:  # AI unavailable: the site's data is still good
        job.message = (job.message + " " if job.message else "") + f"(Claude couldn't review the questions: {e})"
        return
    questions = questions_from_reading(got)
    if questions:
        job.questions = questions
        job.questions_found = True
    for k in ("company", "title", "location"):
        if not getattr(job, k) and got.get(k):
            setattr(job, k, got[k])
    job.source = "site data + Claude"
