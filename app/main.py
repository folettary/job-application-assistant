"""Local web server. Run with ./run.sh, then open http://localhost:8765"""

from __future__ import annotations

import base64
import os
import re
import threading
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import urlparse

from fastapi import Body, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles

from . import ai, db, discover, documents, extension_api, fetcher
from .models import DEFAULT_ANSWER_BANK, AnswerBankItem, CoverLetter, FormAnswers, Profile, SearchPrefs, TailoredResume

STATIC = Path(__file__).resolve().parent.parent / "static"
DRAFT_SCHEMAS = {"resume": TailoredResume, "cover_letter": CoverLetter, "answers": FormAnswers}

db.init()


@asynccontextmanager
async def lifespan(_app):
    """While Tailor runs, look for new matching jobs about twice a day so suggestions are ready when she opens it."""
    if not os.environ.get("JAA_NO_BACKGROUND"):
        threading.Thread(target=discover.background_loop, daemon=True).start()
    yield


app = FastAPI(title="Job Application Assistant", lifespan=lifespan)

LOCAL_HOSTS = {"localhost", "127.0.0.1", "testserver"}


@app.middleware("http")
async def only_from_this_mac(request: Request, call_next):
    """The app holds her personal data, so only her own browser tab and the Tailor extension may use it.
    Blocks other websites from calling it (Origin check) and DNS-rebinding tricks (Host check)."""
    host = (request.headers.get("host") or "").rsplit(":", 1)[0].strip("[]")
    if host not in LOCAL_HOSTS:
        return JSONResponse(status_code=403, content={"detail": "Tailor only answers on localhost."})
    origin = request.headers.get("origin")
    if origin:
        o = urlparse(origin)
        if not (o.scheme == "chrome-extension" or (o.scheme == "http" and o.hostname in LOCAL_HOSTS)):
            return JSONResponse(status_code=403, content={"detail": "Not allowed from this site."})
    if request.url.path.startswith("/api/ext/") and request.headers.get("x-tailor") != "1":
        return JSONResponse(status_code=403, content={"detail": "Extension header missing."})
    return await call_next(request)


app.include_router(extension_api.router)


@app.exception_handler(ai.AIError)
def _ai_error(_req, exc: ai.AIError):
    return JSONResponse(status_code=502, content={"detail": str(exc)})


@app.exception_handler(fetcher.FetchError)
def _fetch_error(_req, exc: fetcher.FetchError):
    return JSONResponse(status_code=422, content={"detail": str(exc)})


# ---------- helpers ----------


def _profile() -> dict:
    return db.kv_get("profile") or Profile().model_dump()


def _answer_bank() -> list[dict]:
    bank = db.kv_get("answer_bank")
    return bank if bank is not None else [a.model_dump() for a in DEFAULT_ANSWER_BANK]


def remember_answer(question: str, answer: str) -> list[dict]:
    """Save (or update) one of her answers in the answer bank so later applications reuse it."""
    question, answer = (question or "").strip(), (answer or "").strip()
    if not question or not answer:
        raise HTTPException(400, "Both a question and an answer are needed.")
    bank = _answer_bank()
    key = re.sub(r"[^a-z0-9]+", " ", question.lower()).strip()
    for item in bank:
        if re.sub(r"[^a-z0-9]+", " ", item["question"].lower()).strip() == key:
            item["answer"] = answer
            break
    else:
        bank.append({"question": question, "answer": answer})
    db.kv_set("answer_bank", bank)
    return bank


@app.post("/api/answer-bank/remember")
def remember(payload: dict = Body(...)):
    return {"items": remember_answer(payload.get("question", ""), payload.get("answer", ""))}


def _job_or_404(job_id: int) -> dict:
    job = db.get_job(job_id)
    if not job:
        raise HTTPException(404, "Job not found")
    return job


def _check_kind(kind: str) -> None:
    if kind not in db.DRAFT_KINDS:
        raise HTTPException(404, "Unknown draft type")


def _require_profile(profile: dict) -> None:
    if not profile.get("experiences"):
        raise HTTPException(400, "Add your experience on the Profile page first.")


ATS_HOSTS = {
    "myworkdayjobs.com": "Workday",
    "workday.com": "Workday",
    "greenhouse.io": "Greenhouse",
    "lever.co": "Lever",
    "icims.com": "iCIMS",
    "ashbyhq.com": "Ashby",
    "smartrecruiters.com": "SmartRecruiters",
    "taleo.net": "Taleo",
    "successfactors.com": "SuccessFactors",
    "jobvite.com": "Jobvite",
    "bamboohr.com": "BambooHR",
    "governmentjobs.com": "GovernmentJobs",
}


def detect_ats(url: str) -> str:
    host = (urlparse(url).hostname or "").lower()
    for suffix, name in ATS_HOSTS.items():
        if host == suffix or host.endswith("." + suffix):
            return name
    return ""


# ---------- settings ----------


@app.get("/api/settings")
def get_settings():
    key = ai.get_api_key()
    return {
        "has_api_key": bool(key),
        "api_key_hint": f"...{key[-4:]}" if key else "",
        "draft_model": ai.DRAFT_MODEL,
        "extract_model": ai.EXTRACT_MODEL,
        "has_adzuna": all(discover._adzuna_keys()),
        "adzuna_app_id": discover._adzuna_keys()[0],
    }


@app.put("/api/settings")
def put_settings(payload: dict = Body(...)):
    settings = db.kv_get("settings", {})
    if "anthropic_api_key" in payload:
        settings["anthropic_api_key"] = (payload["anthropic_api_key"] or "").strip()
    for k in ("adzuna_app_id", "adzuna_app_key"):
        if k in payload:
            settings[k] = (payload[k] or "").strip()
    db.kv_set("settings", settings)
    return get_settings()


# ---------- profile ----------


@app.get("/api/profile")
def get_profile():
    return {"profile": _profile(), "base_resume_text": db.kv_get("base_resume_text", "")}


@app.put("/api/profile")
def put_profile(profile: Profile):
    db.kv_set("profile", profile.model_dump())
    return {"profile": profile.model_dump()}


@app.post("/api/profile/import")
async def import_resume(file: UploadFile | None = File(None), text: str = Form("")):
    """Parse a resume into a profile. Returned for her review; not saved until she clicks Save."""
    pdf_b64 = None
    if file is not None and file.filename:
        data = await file.read()
        text = documents.extract_text(file.filename, data)
        if file.filename.lower().endswith(".pdf"):
            pdf_b64 = base64.standard_b64encode(data).decode()
    if not text.strip() and not pdf_b64:
        raise HTTPException(400, "Upload a resume file or paste its text.")
    db.kv_set("base_resume_text", text)
    parsed = ai.parse_resume(text, pdf_b64)
    return {"profile": parsed.model_dump(), "base_resume_text": text}


@app.get("/api/answer-bank")
def get_answer_bank():
    return {"items": _answer_bank()}


@app.put("/api/answer-bank")
def put_answer_bank(items: list[AnswerBankItem]):
    db.kv_set("answer_bank", [i.model_dump() for i in items])
    return {"items": _answer_bank()}


# ---------- jobs ----------


@app.get("/api/jobs")
def list_jobs():
    return {"jobs": db.list_jobs(), "statuses": db.JOB_STATUSES}


@app.post("/api/jobs")
def create_job(payload: dict = Body(...)):
    if not (payload.get("posting_text") or "").strip():
        raise HTTPException(400, "Paste the job posting text.")
    payload["ats"] = payload.get("ats") or detect_ats(payload.get("url", ""))
    job_id = db.create_job(payload)
    return {"id": job_id}


def _page_reader():
    """Claude reads unfamiliar job pages when an API key is set; otherwise a rule-based scan is used."""
    return ai.read_job_page if ai.get_api_key() else None


@app.post("/api/fetch-job")
def fetch_job(payload: dict = Body(...)):
    """Read a job link: posting text plus the application's own questions where the system exposes them."""
    url = payload.get("url", "")
    return fetcher.fetch_job(url, detect_ats(url), reader=_page_reader()).to_dict()


@app.post("/api/read-pasted")
def read_pasted(payload: dict = Body(...)):
    """She copied a whole job page (e.g. from Indeed) and pasted it. Claude picks out the details."""
    text = (payload.get("text") or "").strip()
    url = (payload.get("url") or "").strip()
    if len(text) < 100:
        raise HTTPException(400, "That's too short to be a job page. On the listing, press Cmd+A then Cmd+C, and paste here.")
    if not ai.get_api_key():
        return {
            "ats": detect_ats(url), "company": "", "title": "", "location": "",
            "posting_text": text, "questions_text": "", "question_count": 0, "questions_found": False,
            "source": "pasted",
            "message": "Saved the text as the job description. Add an API key in Settings and Claude will pick out the company, title and questions for you.",
        }
    got = ai.read_job_page(url or "(pasted by the candidate)", "PAGE TEXT (copied from the page by the candidate):\n" + text[:80000])
    if not got.get("is_job_posting"):
        raise HTTPException(400, "That doesn't look like a job posting. Copy the whole listing page and try again.")
    job = fetcher.FetchedJob(
        ats=detect_ats(url), company=got.get("company", ""), title=got.get("title", ""),
        location=got.get("location", ""), posting_text=got.get("posting_text") or text, source="Claude",
    )
    job.questions = fetcher.questions_from_reading(got)
    job.questions_found = bool(job.questions)
    job.message = (
        "Claude read the page you pasted. Give the questions a quick check against the real application."
        if job.questions else got.get("questions_note") or "No application questions were in the pasted page. If the application asks its own, paste them in later."
    )
    return job.to_dict()


@app.post("/api/jobs/{job_id}/refetch")
def refetch_job(job_id: int):
    """Re-read the link and update the posting and questions. Existing drafts are kept."""
    job = _job_or_404(job_id)
    got = fetcher.fetch_job(job["url"], job["ats"] or detect_ats(job["url"]), reader=_page_reader()).to_dict()
    fields = {"ats": got["ats"] or job["ats"]}
    if got["posting_text"]:
        fields["posting_text"] = got["posting_text"]
    if got["questions_text"]:
        fields["questions_text"] = got["questions_text"]
    for k in ("company", "title"):
        if not job[k] and got[k]:
            fields[k] = got[k]
    db.update_job(job_id, fields)
    return {**get_job(job_id), "fetch": got}


@app.get("/api/jobs/{job_id}")
def get_job(job_id: int):
    job = _job_or_404(job_id)
    return {"job": job, "drafts": db.get_drafts(job_id), "statuses": db.JOB_STATUSES}


@app.patch("/api/jobs/{job_id}")
def update_job(job_id: int, payload: dict = Body(...)):
    _job_or_404(job_id)
    if "url" in payload and "ats" not in payload:
        payload["ats"] = detect_ats(payload["url"])
    if "status" in payload and payload["status"] not in db.JOB_STATUSES:
        raise HTTPException(400, "Unknown status")
    payload.pop("analysis", None)
    db.update_job(job_id, payload)
    return get_job(job_id)


@app.delete("/api/jobs/{job_id}")
def delete_job(job_id: int):
    db.delete_job(job_id)
    return {"ok": True}


@app.post("/api/jobs/{job_id}/analyze")
def analyze(job_id: int):
    job = _job_or_404(job_id)
    profile = _profile()
    _require_profile(profile)
    analysis = ai.analyze_job(job, profile).model_dump()
    fields = {"analysis": analysis}
    if not job["company"]:
        fields["company"] = analysis["company"]
    if not job["title"]:
        fields["title"] = analysis["title"]
    if job["status"] == "saved":
        fields["status"] = "drafting"
    db.update_job(job_id, fields)
    return get_job(job_id)


# ---------- drafts ----------


@app.post("/api/jobs/{job_id}/drafts/{kind}/generate")
def generate(job_id: int, kind: str, payload: dict = Body(default={})):
    _check_kind(kind)
    job = _job_or_404(job_id)
    profile = _profile()
    _require_profile(profile)
    if not job.get("analysis"):
        analyze(job_id)
        job = _job_or_404(job_id)
    guidance = payload.get("guidance", "")
    if kind == "resume":
        result = ai.draft_resume(job, profile, guidance)
    elif kind == "cover_letter":
        result = ai.draft_cover_letter(job, profile, guidance)
    else:
        result = ai.draft_answers(job, profile, _answer_bank(), guidance)
    db.save_draft(job_id, kind, result.model_dump(), "Drafted by Claude")
    return get_job(job_id)


@app.put("/api/jobs/{job_id}/drafts/{kind}")
def save_edit(job_id: int, kind: str, payload: dict = Body(...)):
    """Her own edits. Saving always returns the item to 'draft' until she approves again."""
    _check_kind(kind)
    _job_or_404(job_id)
    content = DRAFT_SCHEMAS[kind].model_validate(payload["content"]).model_dump()
    db.save_draft(job_id, kind, content, "Edited by you")
    return get_job(job_id)


@app.post("/api/jobs/{job_id}/drafts/{kind}/revise")
def revise(job_id: int, kind: str, payload: dict = Body(...)):
    _check_kind(kind)
    job = _job_or_404(job_id)
    draft = db.get_draft(job_id, kind)
    if not draft:
        raise HTTPException(400, "Generate a draft first.")
    instruction = (payload.get("instruction") or "").strip()
    if not instruction:
        raise HTTPException(400, "Say what you'd like changed.")
    result = ai.revise(kind, draft["content"], instruction, job, _profile(), _answer_bank())
    db.save_draft(job_id, kind, result.model_dump(), f"Revised: {instruction[:80]}")
    return get_job(job_id)


def open_flags(kind: str, content: dict) -> int:
    if kind == "resume":
        return sum(1 for r in content.get("roles", []) for b in r.get("bullets", []) if b.get("flagged"))
    if kind == "cover_letter":
        return len(content.get("flagged_claims", []))
    return sum(1 for a in content.get("answers", []) if a.get("flagged"))


@app.post("/api/jobs/{job_id}/drafts/{kind}/approve")
def approve(job_id: int, kind: str, payload: dict = Body(default={"approved": True})):
    _check_kind(kind)
    _job_or_404(job_id)
    draft = db.get_draft(job_id, kind)
    if not draft:
        raise HTTPException(400, "Nothing to approve yet.")
    approved = bool(payload.get("approved", True))
    if approved:
        flags = open_flags(kind, draft["content"])
        if flags:
            raise HTTPException(
                400,
                f"{flags} item(s) are still flagged. Fix or confirm each one before approving.",
            )
    db.set_draft_status(job_id, kind, approved)
    drafts = db.get_drafts(job_id)
    job = db.get_job(job_id)
    if approved and all(drafts.get(k, {}).get("status") == "approved" for k in db.DRAFT_KINDS):
        if job["status"] in ("saved", "drafting"):
            db.update_job(job_id, {"status": "ready"})
    return get_job(job_id)


@app.get("/api/jobs/{job_id}/drafts/{kind}/history")
def history(job_id: int, kind: str):
    _check_kind(kind)
    return {"versions": db.draft_history(job_id, kind)}


# ---------- export & packet ----------


def _approved(job_id: int, kind: str) -> dict:
    draft = db.get_draft(job_id, kind)
    if not draft or draft["status"] != "approved":
        raise HTTPException(400, "Approve this item before exporting it.")
    return draft["content"]


DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


@app.get("/api/jobs/{job_id}/export/resume.docx")
def export_resume(job_id: int):
    job = _job_or_404(job_id)
    profile = _profile()
    data = documents.resume_docx(profile, _approved(job_id, "resume"))
    name = documents.safe_filename(profile.get("name", ""), "Resume", job.get("company", "")) + ".docx"
    return Response(data, media_type=DOCX, headers={"Content-Disposition": f'attachment; filename="{name}"'})


@app.get("/api/jobs/{job_id}/export/cover_letter.docx")
def export_cover(job_id: int):
    job = _job_or_404(job_id)
    profile = _profile()
    data = documents.cover_letter_docx(profile, _approved(job_id, "cover_letter")["text"])
    name = documents.safe_filename(profile.get("name", ""), "Cover_Letter", job.get("company", "")) + ".docx"
    return Response(data, media_type=DOCX, headers={"Content-Disposition": f'attachment; filename="{name}"'})


@app.get("/api/jobs/{job_id}/packet")
def packet(job_id: int):
    """Everything she needs to fill the application form, field by field. Approved items only."""
    job = _job_or_404(job_id)
    profile = _profile()
    drafts = db.get_drafts(job_id)

    def approved(kind):
        d = drafts.get(kind)
        return d["content"] if d and d["status"] == "approved" else None

    name_parts = (profile.get("name") or "").split()
    contact = [
        {"label": "First name", "value": name_parts[0] if name_parts else ""},
        {"label": "Last name", "value": " ".join(name_parts[1:])},
        {"label": "Email", "value": profile.get("email", "")},
        {"label": "Phone", "value": profile.get("phone", "")},
        {"label": "Location", "value": profile.get("location", "")},
    ] + [{"label": l["label"], "value": l["url"]} for l in profile.get("links", [])]

    resume = approved("resume")
    work = []
    for exp in profile.get("experiences", []):
        bullets = None
        if resume:
            role = next((r for r in resume["roles"] if r["experience_id"] == exp["id"]), None)
            bullets = [b["text"] for b in role["bullets"]] if role else None
        if bullets is None:
            bullets = [a["text"] for a in exp.get("accomplishments", [])]
        work.append(
            {
                "company": exp["company"],
                "title": exp["title"],
                "location": exp.get("location", ""),
                "start": exp.get("start", ""),
                "end": exp.get("end", ""),
                "description": "\n".join(f"- {b}" for b in bullets),
            }
        )

    answers = approved("answers")
    cover = approved("cover_letter")
    return {
        "job": {k: job[k] for k in ("id", "company", "title", "url", "ats", "status")},
        "ready": {k: bool(approved(k)) for k in db.DRAFT_KINDS},
        "contact": contact,
        "work_history": work,
        "education": profile.get("education", []),
        "skills": (resume or {}).get("skills") or profile.get("skills", []),
        "summary": (resume or {}).get("summary", ""),
        "answers": answers["answers"] if answers else [],
        "cover_letter": cover["text"] if cover else "",
    }


# ---------- suggested jobs ----------


@app.exception_handler(discover.SourceError)
def _source_error(_req, exc: discover.SourceError):
    return JSONResponse(status_code=422, content={"detail": str(exc)})


@app.get("/api/discover")
def discover_feed():
    return discover.feed()


@app.get("/api/discover/badge")
def discover_badge():
    f = discover.feed()
    return {"unseen": f["unseen"], "running": f["state"]["running"]}


@app.put("/api/discover/prefs")
def discover_prefs(prefs: SearchPrefs):
    old = db.kv_get("search_prefs")
    prefs.roles = [r.strip() for r in prefs.roles if r.strip()][:8]
    prefs.avoid = [a.strip() for a in prefs.avoid if a.strip()]
    db.kv_set("search_prefs", prefs.model_dump())
    if old != prefs.model_dump() and discover.is_ready(prefs, _profile()):
        discover.start_refresh()
    return discover.feed()


@app.post("/api/discover/refresh")
def discover_refresh():
    if not discover.is_ready(discover.get_prefs(), _profile()):
        raise HTTPException(400, "Tell me what roles you're after first (Search preferences).")
    discover.start_refresh()
    return discover.feed()


@app.post("/api/discover/seen")
def discover_seen():
    db.mark_leads_seen()
    return {"ok": True}


@app.post("/api/discover/suggest-roles")
def discover_suggest_roles():
    profile = _profile()
    _require_profile(profile)
    if ai.get_api_key():
        return {"roles": ai.suggest_roles(profile), "by": "claude"}
    titles, _ = discover.profile_terms(profile)
    return {"roles": list(dict.fromkeys(titles))[:4], "by": "profile"}


@app.post("/api/discover/companies")
def follow_company(payload: dict = Body(...)):
    co, count = discover.resolve_company(payload.get("link", ""), payload.get("name", ""))
    prefs = discover.get_prefs()
    prefs.companies = [c for c in prefs.companies if not (c.ats == co.ats and c.token == co.token)] + [co]
    db.kv_set("search_prefs", prefs.model_dump())
    return {"company": co.model_dump(), "open_jobs": count, "prefs": prefs.model_dump()}


@app.delete("/api/discover/companies/{ats}/{token}")
def unfollow_company(ats: str, token: str):
    prefs = discover.get_prefs()
    prefs.companies = [c for c in prefs.companies if not (c.ats == ats and c.token == token)]
    db.kv_set("search_prefs", prefs.model_dump())
    return {"prefs": prefs.model_dump()}


def _lead_or_404(lead_id: int) -> dict:
    lead = db.get_lead(lead_id)
    if not lead:
        raise HTTPException(404, "That suggestion is gone. It may have closed.")
    return lead


@app.post("/api/leads/{lead_id}/status")
def lead_status(lead_id: int, payload: dict = Body(...)):
    _lead_or_404(lead_id)
    status = payload.get("status")
    if status not in ("new", "saved", "dismissed"):
        raise HTTPException(400, "Unknown status")
    db.update_lead(lead_id, status=status, dismiss_reason=(payload.get("reason") or "")[:200] if status == "dismissed" else "")
    return {"ok": True}


@app.post("/api/leads/{lead_id}/start")
def lead_start(lead_id: int):
    """She picked this one: make it a job, with the full posting and its application questions where possible."""
    lead = _lead_or_404(lead_id)
    if lead["job_id"] and db.get_job(lead["job_id"]):
        return {"id": lead["job_id"], "message": ""}
    d = lead["data"]
    fields = {
        "url": d["url"], "company": d["company"], "title": d["title"], "posting_text": d["description"],
        "ats": detect_ats(d["url"]), "notes": f"Suggested by Tailor from {d.get('source_label') or lead['source']}.",
    }
    message = ""
    try:
        got = fetcher.fetch_job(d["url"], fields["ats"], reader=_page_reader()).to_dict()
        if len(got["posting_text"]) > len(d["description"]) * 0.6:
            fields["posting_text"] = got["posting_text"]
        fields["questions_text"] = got["questions_text"]
        fields["ats"] = got["ats"] or fields["ats"]
        if not got["questions_text"]:
            message = got.get("message") or "No application questions came through. Paste them in when you reach the form."
    except fetcher.FetchError as e:
        message = f"Couldn't open the full posting ({e}) so the summary was saved. Check it on the Overview tab."
    job_id = db.create_job(fields)
    db.update_lead(lead_id, status="added", job_id=job_id)
    return {"id": job_id, "message": message}


# ---------- frontend ----------

app.mount("/static", StaticFiles(directory=STATIC), name="static")


@app.get("/")
def index():
    return FileResponse(STATIC / "index.html")
