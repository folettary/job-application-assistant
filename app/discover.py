"""Suggest jobs that fit her, from job sources that publish their listings for apps to use.

Where listings come from (all public APIs offered for this purpose, no scraping):
- Companies she follows: Greenhouse, Lever and Ashby publish each employer's job board as a public API
  meant for building career pages. These are also the systems where Tailor pulls in every application
  question, so they make the best leads.
- The Muse: a public jobs API (no key needed, 500 requests an hour) covering many US employers.
- Remotive: a public API of remote jobs. Their terms: link back to the listing, credit Remotive, and
  call it at most a few times a day. Tailor calls it at most every 6 hours.
- Adzuna: a large job search engine with a free developer API (needs a free app id and key). It is the
  only source here that searches by distance from home and covers most of the job market.

Code collects listings and applies her hard preferences (distance, work style, pay, job type, avoid list)
as guardrails. Claude then reads each remaining posting against her profile and explains the fit.
Without an API key, a simple keyword match ranks them instead. Nothing is ever applied to: she picks.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
import threading
import time
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta, timezone
from urllib.parse import urlparse

import httpx

from . import ai, db
from .fetcher import HEADERS, html_to_text
from .models import FollowedCompany, Profile, SearchPrefs

TIMEOUT = 20.0
FEED_SIZE = 30  # she sees a short, ranked list, never a firehose
CLAUDE_CAP = 60  # postings Claude reads per refresh
CLAUDE_BATCH = 12
GEOCODE_CAP = 40  # new place lookups per refresh (OpenStreetMap asks for at most one a second)
REMOTIVE_MIN_GAP = timedelta(hours=6)
AUTO_REFRESH_EVERY = timedelta(hours=12)
KM_PER_MILE = 1.609344

SOURCES = {
    "companies": {"label": "Companies you follow", "site": ""},
    "muse": {"label": "The Muse", "site": "https://www.themuse.com"},
    "remotive": {"label": "Remotive", "site": "https://remotive.com"},
    "adzuna": {"label": "Adzuna", "site": "https://www.adzuna.com"},
}


@dataclass
class Lead:
    source: str
    source_id: str
    title: str
    company: str
    location: str = ""
    workplace: str = "unknown"  # remote | hybrid | onsite | unknown
    lat: float | None = None
    lon: float | None = None
    distance_mi: float | None = None
    salary_min: float | None = None
    salary_max: float | None = None
    salary_text: str = ""
    salary_estimated: bool = False
    job_type: str = ""  # full_time | part_time | contract | ""
    posted_at: str = ""
    url: str = ""
    description: str = ""
    source_label: str = ""
    region: str = ""  # where remote workers must live, if the source says
    keyword_score: int = 0
    keyword_why: str = ""
    extra: dict = field(default_factory=dict)

    @property
    def key(self) -> str:
        return f"{self.source}:{self.source_id}"


# ---------- small helpers ----------


def _iso(value) -> str:
    if value in (None, ""):
        return ""
    try:
        if isinstance(value, (int, float)):  # Lever uses epoch milliseconds
            return datetime.fromtimestamp(value / 1000, timezone.utc).isoformat(timespec="seconds")
        return datetime.fromisoformat(str(value).replace("Z", "+00:00")).astimezone(timezone.utc).isoformat(timespec="seconds")
    except (ValueError, OSError):
        return ""


def guess_workplace(*texts: str) -> str:
    t = " ".join(x for x in texts if x).lower()
    if re.search(r"\bhybrid\b", t):
        return "hybrid"
    if re.search(r"\b(remote|work from home|wfh|anywhere|flexible / remote)\b", t):
        return "remote"
    if re.search(r"\b(on-?site|in[- ]office|in person)\b", t):
        return "onsite"
    return "unknown"


def _job_type(text: str) -> str:
    t = (text or "").lower().replace("-", "").replace(" ", "").replace("_", "")
    if "fulltime" in t or t == "permanent":
        return "full_time"
    if "parttime" in t:
        return "part_time"
    if any(w in t for w in ("contract", "freelance", "temporary", "temp")):
        return "contract"
    return ""


def parse_salary_text(text: str) -> tuple[float | None, float | None]:
    """'$80k - $100k', '80,000-100,000 USD', '$45/hr'. Hourly is converted to yearly (2080 hours)."""
    if not text:
        return None, None
    t = text.lower().replace(",", "")
    nums = []
    for m in re.finditer(r"(\d+(?:\.\d+)?)\s*(k)?", t):
        n = float(m.group(1))
        if m.group(2):
            n *= 1000
        nums.append(n)
    nums = [n for n in nums if n >= 10]
    if not nums:
        return None, None
    if re.search(r"(/\s*h(ou)?r|per hour|hourly)", t):
        nums = [n * 2080 for n in nums]
    nums = [n for n in nums if n >= 1000]
    if not nums:
        return None, None
    return min(nums), max(nums)


def _money(n: float | None) -> str:
    if n is None:
        return ""
    return f"${n / 1000:.0f}k" if n >= 1000 else f"${n:.0f}"


def salary_label(lo: float | None, hi: float | None) -> str:
    if lo and hi and abs(hi - lo) > 1:
        return f"{_money(lo)} – {_money(hi)}"
    return _money(lo or hi)


def miles_between(a: tuple[float, float], b: tuple[float, float]) -> float:
    lat1, lon1, lat2, lon2 = map(math.radians, (*a, *b))
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    return 3958.8 * 2 * math.asin(math.sqrt(h))


STOP = {"and", "the", "for", "with", "of", "a", "an", "to", "in", "or", "sr", "jr", "ii", "iii", "i", "&", "-", "/"}


def _words(text: str) -> list[str]:
    return [w for w in re.findall(r"[a-z0-9+#]+", (text or "").lower()) if w not in STOP and len(w) > 1]


# ---------- sources ----------


class SourceError(RuntimeError):
    pass


def _get_json(client: httpx.Client, url: str, **kw):
    try:
        r = client.get(url, **kw)
    except httpx.HTTPError as e:
        raise SourceError(f"couldn't reach {urlparse(url).hostname}") from e
    if r.status_code in (401, 403):
        raise SourceError("access was refused (check the key)" if "adzuna" in url else "the site refused the request")
    if r.status_code == 404:
        raise SourceError("not found")
    if r.status_code == 429:
        raise SourceError("asked us to slow down; will try again later")
    if r.status_code >= 400:
        raise SourceError(f"error {r.status_code}")
    try:
        return r.json()
    except ValueError as e:
        raise SourceError("sent something unexpected") from e


def fetch_greenhouse_board(client: httpx.Client, co: FollowedCompany) -> list[Lead]:
    data = _get_json(client, f"https://boards-api.greenhouse.io/v1/boards/{co.token}/jobs", params={"content": "true"})
    out = []
    for j in data.get("jobs") or []:
        loc = (j.get("location") or {}).get("name", "")
        desc = html_to_text(j.get("content", ""))
        out.append(Lead(
            source="companies", source_id=f"gh-{co.token}-{j.get('id')}", title=j.get("title", ""), company=co.name,
            location=loc, workplace=guess_workplace(loc, j.get("title", "")),
            posted_at=_iso(j.get("first_published") or j.get("updated_at")),
            url=f"https://boards.greenhouse.io/{co.token}/jobs/{j.get('id')}", description=desc,
            source_label=co.name, extra={"view_url": j.get("absolute_url") or ""},
        ))
    return out


def fetch_lever_board(client: httpx.Client, co: FollowedCompany) -> list[Lead]:
    data = _get_json(client, f"https://api.lever.co/v0/postings/{co.token}", params={"mode": "json"})
    out = []
    for j in data if isinstance(data, list) else []:
        cats = j.get("categories") or {}
        loc = cats.get("location") or ", ".join(cats.get("allLocations") or [])
        wt = (j.get("workplaceType") or "").lower()
        workplace = {"remote": "remote", "hybrid": "hybrid", "on-site": "onsite", "onsite": "onsite"}.get(wt) or guess_workplace(loc)
        sr = j.get("salaryRange") or {}
        lo, hi = sr.get("min"), sr.get("max")
        if lo and (sr.get("interval") or "").startswith("per-hour"):
            lo, hi = lo * 2080, (hi or lo) * 2080
        out.append(Lead(
            source="companies", source_id=f"lever-{co.token}-{j.get('id')}", title=j.get("text", ""), company=co.name,
            location=loc, workplace=workplace, salary_min=lo, salary_max=hi, salary_text=salary_label(lo, hi),
            job_type=_job_type(cats.get("commitment", "")), posted_at=_iso(j.get("createdAt")),
            url=j.get("hostedUrl", ""), description=(j.get("descriptionPlain") or "") + "\n" + "\n".join(
                f"{l.get('text', '')}\n{html_to_text(l.get('content', ''))}" for l in j.get("lists") or []),
            source_label=co.name,
        ))
    return out


def fetch_ashby_board(client: httpx.Client, co: FollowedCompany) -> list[Lead]:
    data = _get_json(client, f"https://api.ashbyhq.com/posting-api/job-board/{co.token}", params={"includeCompensation": "true"})
    out = []
    for j in data.get("jobs") or []:
        if j.get("isListed") is False:
            continue
        locs = [j.get("location") or ""] + [s.get("location", "") for s in j.get("secondaryLocations") or []]
        loc = " · ".join(l for l in locs if l)
        wt = (j.get("workplaceType") or "").lower()
        workplace = {"remote": "remote", "hybrid": "hybrid", "onsite": "onsite"}.get(wt) or ("remote" if j.get("isRemote") else guess_workplace(loc))
        lo = hi = None
        comp = j.get("compensation") or {}
        for c in comp.get("summaryComponents") or []:
            if (c.get("compensationType") or "").lower() == "salary":
                lo, hi = c.get("minValue"), c.get("maxValue")
                if lo and "hour" in (c.get("interval") or "").lower():
                    lo, hi = lo * 2080, (hi or lo) * 2080
        out.append(Lead(
            source="companies", source_id=f"ashby-{co.token}-{j.get('id')}", title=(j.get("title") or "").strip(),
            company=co.name, location=loc, workplace=workplace, salary_min=lo, salary_max=hi,
            salary_text=comp.get("compensationTierSummary") or salary_label(lo, hi),
            job_type=_job_type(j.get("employmentType", "")), posted_at=_iso(j.get("publishedAt")),
            url=j.get("jobUrl", ""), description=j.get("descriptionPlain") or html_to_text(j.get("descriptionHtml", "")),
            source_label=co.name,
        ))
    return out


BOARD_FETCHERS = {"Greenhouse": fetch_greenhouse_board, "Lever": fetch_lever_board, "Ashby": fetch_ashby_board}


def fetch_muse(client: httpx.Client, prefs: SearchPrefs, home_place: str, pages: int = 3) -> list[Lead]:
    """The Muse can't search by keyword, only by place, so it is asked for jobs near home and/or remote."""
    locations = []
    if home_place and {"hybrid", "onsite"} & set(prefs.work_modes):
        locations.append(home_place)
    if "remote" in prefs.work_modes:
        locations.append("Flexible / Remote")
    if not locations:
        return []
    out = []
    for page in range(pages):
        data = _get_json(client, "https://www.themuse.com/api/public/jobs",
                         params=[("page", page), ("descending", "true")] + [("location", l) for l in locations])
        for j in data.get("results") or []:
            locs = [l.get("name", "") for l in j.get("locations") or []]
            loc = " · ".join(locs)
            out.append(Lead(
                source="muse", source_id=str(j.get("id")), title=j.get("name", ""),
                company=(j.get("company") or {}).get("name", ""), location=loc,
                workplace="remote" if locs and all("remote" in l.lower() for l in locs) else guess_workplace(loc, j.get("name", "")),
                posted_at=_iso(j.get("publication_date")), url=(j.get("refs") or {}).get("landing_page", ""),
                description=html_to_text(j.get("contents", "")), source_label="The Muse",
                extra={"levels": [l.get("name") for l in j.get("levels") or []]},
            ))
        if page + 1 >= (data.get("page_count") or 0):
            break
    return out


def fetch_remotive(client: httpx.Client, roles: list[str]) -> list[Lead]:
    out = []
    for role in roles[:4]:
        data = _get_json(client, "https://remotive.com/api/remote-jobs", params={"search": role, "limit": 50})
        for j in data.get("jobs") or []:
            lo, hi = parse_salary_text(j.get("salary", ""))
            out.append(Lead(
                source="remotive", source_id=str(j.get("id")), title=j.get("title", ""), company=j.get("company_name", ""),
                location=j.get("candidate_required_location") or "Remote", workplace="remote",
                region=j.get("candidate_required_location") or "", salary_min=lo, salary_max=hi,
                salary_text=j.get("salary") or "", job_type=_job_type(j.get("job_type", "")),
                posted_at=_iso(j.get("publication_date")), url=j.get("url", ""),
                description=html_to_text(j.get("description", "")), source_label="Remotive",
            ))
    return out


def fetch_adzuna(client: httpx.Client, prefs: SearchPrefs, roles: list[str], app_id: str, app_key: str) -> list[Lead]:
    base = f"https://api.adzuna.com/v1/api/jobs/{prefs.country or 'us'}/search/1"
    common = {"app_id": app_id, "app_key": app_key, "results_per_page": 50, "max_days_old": prefs.posted_within_days,
              "content-type": "application/json", "sort_by": "date"}
    if prefs.job_types == ["full_time"]:
        common["full_time"] = 1
    elif prefs.job_types == ["part_time"]:
        common["part_time"] = 1
    elif prefs.job_types == ["contract"]:
        common["contract"] = 1
    queries = []
    for role in roles[:4]:
        if prefs.home and {"hybrid", "onsite"} & set(prefs.work_modes):
            q = {**common, "what": role, "where": prefs.home}
            if prefs.distance_miles:
                q["distance"] = round(prefs.distance_miles * KM_PER_MILE)
            queries.append(q)
        if "remote" in prefs.work_modes:
            queries.append({**common, "what": role, "what_and": "remote"})
    out = []
    for q in queries:
        data = _get_json(client, base, params=q)
        for j in data.get("results") or []:
            lo, hi = j.get("salary_min"), j.get("salary_max")
            predicted = str(j.get("salary_is_predicted", "0")) == "1"
            title = html_to_text(j.get("title", ""))
            desc = html_to_text(j.get("description", ""))
            loc = (j.get("location") or {}).get("display_name", "")
            out.append(Lead(
                source="adzuna", source_id=str(j.get("id")), title=title,
                company=(j.get("company") or {}).get("display_name", ""), location=loc,
                workplace=guess_workplace(title, desc, loc), lat=j.get("latitude"), lon=j.get("longitude"),
                salary_min=lo, salary_max=hi, salary_estimated=predicted,
                salary_text=(salary_label(lo, hi) + (" (estimate)" if predicted else "")) if (lo or hi) else "",
                job_type=_job_type(j.get("contract_time") or j.get("contract_type") or ""),
                posted_at=_iso(j.get("created")), url=j.get("redirect_url", ""), description=desc, source_label="Adzuna",
                extra={"snippet": True},
            ))
    return out


# ---------- following a company ----------

BOARD_PATTERNS = [
    ("Greenhouse", re.compile(r"(?:boards|job-boards)(?:\.eu)?\.greenhouse\.io/(?:embed/job_board\?for=)?([A-Za-z0-9_-]+)")),
    ("Greenhouse", re.compile(r"boards-api\.greenhouse\.io/v1/boards/([A-Za-z0-9_-]+)")),
    ("Lever", re.compile(r"jobs\.lever\.co/([A-Za-z0-9_.-]+)")),
    ("Ashby", re.compile(r"jobs\.ashbyhq\.com/([A-Za-z0-9_.%-]+)")),
]
NOT_TOKENS = {"embed", "api", "v1", "jobs", "job_app", "static"}


def find_board(text: str) -> tuple[str, str] | None:
    for ats, pat in BOARD_PATTERNS:
        for m in pat.finditer(text or ""):
            token = m.group(1)
            if token.lower() not in NOT_TOKENS:
                return ats, token
    return None


def resolve_company(link: str, name: str = "", transport: httpx.BaseTransport | None = None) -> tuple[FollowedCompany, int]:
    """Turn a careers link into a followed company. Works with Greenhouse, Lever and Ashby boards,
    and with a company's own careers page when it embeds one of those."""
    link = (link or "").strip()
    if not link:
        raise SourceError("Paste the company's careers page link.")
    if not link.startswith(("http://", "https://")):
        link = "https://" + link
    with httpx.Client(timeout=TIMEOUT, headers=HEADERS, follow_redirects=True, transport=transport) as client:
        found = find_board(link)
        if not found:
            try:
                page = client.get(link)
                found = find_board(str(page.url)) or find_board(page.text)
            except httpx.HTTPError:
                found = None
        if not found:
            raise SourceError(
                "I couldn't find a Greenhouse, Lever or Ashby job board on that page. Try the link from one of its "
                "job postings (it often starts with boards.greenhouse.io, jobs.lever.co or jobs.ashbyhq.com)."
            )
        ats, token = found
        co = FollowedCompany(name=name.strip() or token.replace("-", " ").replace("_", " ").title(), ats=ats, token=token, url=link)
        count = len(BOARD_FETCHERS[ats](client, co))
    return co, count


# ---------- geocoding (OpenStreetMap Nominatim, cached, at most one lookup a second) ----------


class Geocoder:
    def __init__(self, client: httpx.Client, country: str, cap: int = GEOCODE_CAP, sleep=time.sleep):
        self.client, self.country, self.cap, self.sleep = client, country, cap, sleep
        self.cache: dict = db.kv_get("geocache", {})
        self.lookups = 0
        self.changed = False

    def __call__(self, place: str) -> tuple[float, float] | None:
        key = re.sub(r"\s+", " ", (place or "").strip().lower())
        if not key or re.search(r"\bremote\b|anywhere|worldwide", key):
            return None
        if key in self.cache:
            v = self.cache[key]
            return tuple(v) if v else None
        if self.lookups >= self.cap:
            return None
        if self.lookups:
            self.sleep(1.1)
        self.lookups += 1
        try:
            r = self.client.get(
                "https://nominatim.openstreetmap.org/search",
                params={"q": place, "format": "jsonv2", "limit": 1, "countrycodes": self.country or "us"},
                headers={"User-Agent": "Tailor personal job search app (single user)"},
            )
            hits = r.json() if r.status_code == 200 else None
        except (httpx.HTTPError, ValueError):
            return None  # don't cache failures
        if hits is None:
            return None
        v = [float(hits[0]["lat"]), float(hits[0]["lon"])] if hits else None
        self.cache[key] = v
        self.changed = True
        return tuple(v) if v else None

    def save(self) -> None:
        if self.changed:
            db.kv_set("geocache", self.cache)


def first_place(location: str) -> str:
    for part in re.split(r"\s*(?:·|;|\||/| or )\s*", location or ""):
        p = re.sub(r"\(.*?\)", "", part).strip(" ,-")
        if p and not re.search(r"\bremote\b|anywhere", p, re.I):
            return p
    return ""


# ---------- her preferences as guardrails ----------

US_WORDS = ("us", "usa", "u.s", "united states", "america", "north america", "americas")
ANYWHERE_WORDS = ("worldwide", "anywhere", "global", "international")


def region_ok(region: str, wanted: str) -> bool:
    if not region or not wanted:
        return True
    r = region.lower()
    if any(w in r for w in ANYWHERE_WORDS):
        return True
    w = wanted.lower()
    if w in ("united states", "us", "usa"):
        return any(re.search(rf"\b{re.escape(x)}\b", r) for x in US_WORDS)
    return w in r


def check_prefs(lead: Lead, prefs: SearchPrefs, home: tuple[float, float] | None, geocode) -> str:
    """Returns why the lead breaks one of her hard preferences, or '' if it may be a fit."""
    hay = f"{lead.title} {lead.company}".lower()
    for term in prefs.avoid:
        t = term.strip().lower()
        if t and re.search(rf"(?<![a-z0-9]){re.escape(t)}(?![a-z0-9])", hay):
            return f"On your avoid list ({term})"
    if lead.posted_at:
        try:
            age = datetime.now(timezone.utc) - datetime.fromisoformat(lead.posted_at)
            if age > timedelta(days=prefs.posted_within_days):
                return "Posted too long ago"
        except ValueError:
            pass
    if lead.job_type and prefs.job_types and lead.job_type not in prefs.job_types:
        return "Job type"
    top = lead.salary_max or lead.salary_min
    if prefs.min_salary:
        if top and top < prefs.min_salary:
            return "Pay below your minimum"
        if not top and prefs.hide_unlisted_salary:
            return "No pay listed"
    if lead.workplace != "unknown" and lead.workplace not in prefs.work_modes:
        return "Work style"
    if lead.workplace == "remote":
        if not region_ok(lead.region, prefs.remote_region):
            return f"Remote only for {lead.region}"
        return ""
    # On-site, hybrid or not stated: distance from home matters.
    if home and prefs.distance_miles:
        coords = (lead.lat, lead.lon) if lead.lat is not None and lead.lon is not None else None
        if coords is None and (place := first_place(lead.location)):
            coords = geocode(place)
        if coords:
            lead.distance_mi = round(miles_between(home, coords), 1)
            if lead.distance_mi > prefs.distance_miles:
                if lead.workplace == "unknown" and "remote" in prefs.work_modes and re.search(r"\bremote\b", lead.location, re.I):
                    return ""
                return "Too far from home"
    return ""


# ---------- ranking without Claude ----------


def profile_terms(profile: dict) -> tuple[list[str], list[str]]:
    titles = [e.get("title", "") for e in profile.get("experiences", [])[:3]]
    if profile.get("headline"):
        titles.append(profile["headline"])
    skills = [s for s in profile.get("skills", []) if 2 < len(s) < 40]
    return [t for t in titles if t], skills


def keyword_score(lead: Lead, roles: list[str], skills: list[str]) -> tuple[int, str]:
    title_words = set(_words(lead.title))
    best, best_role = 0.0, ""
    for role in roles:
        rw = set(_words(role))
        if not rw:
            continue
        frac = len(rw & title_words) / len(rw)
        if role.lower() in lead.title.lower():
            frac = 1.0
        if frac > best:
            best, best_role = frac, role
    text = f"{lead.title}\n{lead.description}".lower()
    hits = [s for s in skills if re.search(rf"(?<![a-z0-9]){re.escape(s.lower())}(?![a-z0-9])", text)]
    score = round(best * 65 + min(len(hits), 5) * 7)
    parts = []
    if best_role and best >= 0.5:
        parts.append(f"Title matches “{best_role}”.")
    if hits:
        parts.append("Mentions your skills: " + ", ".join(hits[:5]) + ".")
    return min(score, 100), " ".join(parts)


# ---------- the refresh ----------

STATE = {"running": False, "stage": "", "error": "", "warning": ""}
_lock = threading.Lock()


def get_prefs() -> SearchPrefs:
    return SearchPrefs.model_validate(db.kv_get("search_prefs") or {})


def meta() -> dict:
    return db.kv_get("discover_meta", {})


def search_roles(prefs: SearchPrefs, profile: dict) -> list[str]:
    if prefs.roles:
        return prefs.roles
    titles, _ = profile_terms(profile)
    return list(dict.fromkeys(titles))[:3]


def is_ready(prefs: SearchPrefs, profile: dict) -> bool:
    return bool(search_roles(prefs, profile) or prefs.companies)


def _sig(prefs: SearchPrefs, profile: dict) -> str:
    p = prefs.model_dump(exclude={"sources", "companies"})
    return hashlib.sha256(json.dumps([p, profile], sort_keys=True).encode()).hexdigest()[:16]


def _adzuna_keys() -> tuple[str, str]:
    s = db.kv_get("settings", {})
    return (s.get("adzuna_app_id") or "").strip(), (s.get("adzuna_app_key") or "").strip()


def _lead_payload(lid: int, lead: dict) -> dict:
    return {
        "id": str(lid), "title": lead["title"], "company": lead["company"], "location": lead["location"],
        "workplace_hint": lead["workplace"], "pay": lead["salary_text"], "job_type": lead["job_type"],
        "posted": lead["posted_at"][:10], "posting": lead["description"][:2500],
    }


def refresh(transport: httpx.BaseTransport | None = None, assessor=None, sleep=time.sleep) -> dict:
    """Collect, filter and rank. Safe to call from a background thread."""
    if not _lock.acquire(blocking=False):
        return {"started": False}
    STATE.update(running=True, stage="Looking for new jobs…", error="", warning="")
    try:
        return _refresh(transport, assessor, sleep)
    except Exception as e:  # keep the app healthy; show the problem
        STATE["error"] = f"The search stopped early: {e}"
        raise
    finally:
        STATE["running"] = False
        STATE["stage"] = ""
        _lock.release()


def _refresh(transport, assessor, sleep) -> dict:
    prefs = get_prefs()
    profile = db.kv_get("profile") or Profile().model_dump()
    roles = search_roles(prefs, profile)
    m = meta()
    status: list[dict] = []
    leads: list[Lead] = []

    with httpx.Client(timeout=TIMEOUT, headers=HEADERS, follow_redirects=True, transport=transport) as client:
        geocode = Geocoder(client, prefs.country, sleep=sleep)
        home = geocode(prefs.home) if prefs.home else None
        home_place = prefs.home

        def run(source: str, label: str, fn):
            STATE["stage"] = f"Checking {label}…"
            try:
                got = fn()
                leads.extend(got)
                status.append({"source": source, "label": label, "count": len(got), "error": ""})
            except SourceError as e:
                status.append({"source": source, "label": label, "count": 0, "error": str(e)})

        for co in prefs.companies:
            run("companies", co.name, lambda co=co: BOARD_FETCHERS[co.ats](client, co))
        if prefs.sources.get("muse", True) and roles:
            run("muse", "The Muse", lambda: fetch_muse(client, prefs, home_place))
        if prefs.sources.get("remotive", True) and "remote" in prefs.work_modes and roles:
            last = m.get("remotive_at")
            fresh = not last or datetime.now(timezone.utc) - datetime.fromisoformat(last) >= REMOTIVE_MIN_GAP
            if fresh:
                def remotive():
                    got = fetch_remotive(client, roles)
                    m["remotive_at"] = db.now()
                    db.kv_set("remotive_cache", [asdict(l) for l in got])
                    return got
                run("remotive", "Remotive", remotive)
            else:  # Remotive asks apps to call only a few times a day
                cached = [Lead(**d) for d in db.kv_get("remotive_cache", [])]
                leads.extend(cached)
                status.append({"source": "remotive", "label": "Remotive", "count": len(cached), "error": ""})
        app_id, app_key = _adzuna_keys()
        if prefs.sources.get("adzuna", True) and app_id and app_key and roles:
            run("adzuna", "Adzuna", lambda: fetch_adzuna(client, prefs, roles, app_id, app_key))

        # Guardrails: her hard preferences, duplicates, jobs she already has.
        STATE["stage"] = "Checking distance, pay and work style…"
        have = db.job_urls()
        _, skills = profile_terms(profile)
        rank_roles = roles or profile_terms(profile)[0]
        kept: dict[str, Lead] = {}
        seen_titles: set[tuple[str, str]] = set()
        for lead in leads:
            if not lead.title or not lead.url or lead.url in have or lead.key in kept:
                continue
            dup = (lead.title.lower().strip(), lead.company.lower().strip())
            if dup in seen_titles:
                continue
            if check_prefs(lead, prefs, home, geocode):
                continue
            lead.description = lead.description[:6000]
            lead.keyword_score, lead.keyword_why = keyword_score(lead, rank_roles, skills)
            seen_titles.add(dup)
            kept[lead.key] = lead
        geocode.save()

    # Store, keeping her earlier choices (saved / passed / added).
    ids: dict[str, int] = {}
    for key, lead in kept.items():
        ids[key] = db.upsert_lead(key, lead.source, asdict(lead))
    db.prune_leads(set(kept))

    # Rank: Claude reads the most promising postings; keywords otherwise.
    sig = _sig(prefs, profile)
    assess = assessor or (ai.assess_leads if ai.get_api_key() and profile.get("experiences") else None)
    rows = {r["key"]: r for r in db.list_leads(("new", "hidden", "saved"))}
    for key, lead in kept.items():
        r = rows.get(key)
        if r and r["score_sig"] != sig and not (r["assessment"] or {}).get("by") == "claude":
            db.update_lead(r["id"], score=lead.keyword_score, assessment={"by": "keywords", "why": lead.keyword_why})
    claude_count = 0
    if assess:
        todo = sorted(
            [rows[k] for k in kept if k in rows and rows[k]["score_sig"] != sig],
            key=lambda r: -r["data"]["keyword_score"],
        )[:CLAUDE_CAP]
        feedback = [f"{d['data']['title']} at {d['data']['company']}: {d['dismiss_reason'] or 'not for me'}"
                    for d in db.list_leads(("dismissed",))[:25]]
        prefs_for_claude = prefs.model_dump(exclude={"sources", "companies", "country"})
        for i in range(0, len(todo), CLAUDE_BATCH):
            batch = todo[i:i + CLAUDE_BATCH]
            STATE["stage"] = f"Claude is reading postings ({min(i + CLAUDE_BATCH, len(todo))} of {len(todo)})…"
            try:
                results = assess([_lead_payload(r["id"], r["data"]) for r in batch], profile, prefs_for_claude, feedback)
            except ai.AIError as e:
                STATE["warning"] = f"Claude couldn't rank these ({e}). Showing a keyword match instead."
                break
            apply_assessments(batch, results, sig)
            claude_count += len(batch)

    m.update(last_run=db.now(), sources=status, found=len(leads), kept=len(kept), claude=claude_count,
             warning=STATE["warning"])
    db.kv_set("discover_meta", m)
    return {"started": True, **m}


def apply_assessments(batch: list[dict], results: list[dict], sig: str) -> None:
    """Guardrails on Claude's answer: only known ids, scores kept in range, missing ones left as they were."""
    by_id = {str(r["id"]): r for r in batch}
    for a in results:
        row = by_id.get(str(a.get("id")))
        if not row:
            continue
        score = max(0, min(100, int(a.get("score") or 0)))
        assessment = {
            "by": "claude", "why": (a.get("why") or "").strip(), "concerns": [c for c in a.get("concerns") or []][:3],
            "workplace": a.get("workplace") or "unknown", "preference_note": a.get("preference_note") or "",
        }
        fields = {"score": score, "assessment": assessment, "score_sig": sig}
        if row["status"] in ("new", "hidden"):
            fields["status"] = "new" if a.get("meets_preferences", True) else "hidden"
        db.update_lead(row["id"], **fields)


def feed() -> dict:
    """What she sees: a short ranked list, plus her saved and passed jobs."""
    has_claude = bool(ai.get_api_key())
    new = db.list_leads(("new",))
    floor = 50 if any((l["assessment"] or {}).get("by") == "claude" for l in new) else 20
    shown = [l for l in new if (l["score"] or 0) >= floor][:FEED_SIZE]
    return {
        "leads": [_public(l) for l in shown],
        "saved": [_public(l) for l in db.list_leads(("saved",))],
        "passed": [_public(l) for l in db.list_leads(("dismissed",))[:50]],
        "more": len(new) - len(shown) + len(db.list_leads(("hidden",))),
        "unseen": sum(1 for l in shown if not l["seen"]),
        "state": dict(STATE),
        "meta": meta(),
        "prefs": get_prefs().model_dump(),
        "has_claude": has_claude,
        "has_adzuna": all(_adzuna_keys()),
        "roles_used": search_roles(get_prefs(), db.kv_get("profile") or {}),
    }


def _public(l: dict) -> dict:
    d = l["data"]
    a = l["assessment"] or {}
    workplace = d["workplace"] if d["workplace"] != "unknown" else a.get("workplace", "unknown")
    return {
        "id": l["id"], "status": l["status"], "score": l["score"], "by": a.get("by", "keywords"),
        "why": a.get("why") or d.get("keyword_why", ""), "concerns": a.get("concerns", []),
        "title": d["title"], "company": d["company"], "location": d["location"], "workplace": workplace,
        "distance_mi": d.get("distance_mi"), "salary": d.get("salary_text", ""), "job_type": d.get("job_type", ""),
        "posted_at": d.get("posted_at", ""), "url": d.get("extra", {}).get("view_url") or d["url"],
        "source": l["source"], "source_label": d.get("source_label", ""), "job_id": l["job_id"],
        "new": not l["seen"], "dismiss_reason": l["dismiss_reason"],
    }


# ---------- proactive: refresh in the background while Tailor is running ----------


def due() -> bool:
    last = meta().get("last_run")
    if not last:
        return True
    return datetime.now(timezone.utc) - datetime.fromisoformat(last) >= AUTO_REFRESH_EVERY


def start_refresh() -> bool:
    if STATE["running"]:
        return False
    threading.Thread(target=_safe_refresh, daemon=True).start()
    return True


def _safe_refresh():
    try:
        refresh()
    except Exception:
        pass


def background_loop(check_every: float = 1800.0):
    while True:
        try:
            prefs = get_prefs()
            if db.kv_get("search_prefs") and is_ready(prefs, db.kv_get("profile") or {}) and due():
                refresh()
        except Exception:
            pass
        time.sleep(check_every)
