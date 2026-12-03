"""Endpoints used by the Tailor browser extension. Only reachable from this Mac (see main.py)."""

from __future__ import annotations

import base64
from urllib.parse import urlparse

from fastapi import APIRouter, Body, HTTPException

from . import ai, autofill, db, documents, fetcher

router = APIRouter(prefix="/api/ext")


def _main():
    from . import main  # imported lazily: main includes this router

    return main


@router.get("/status")
def status():
    profile = db.kv_get("profile") or {}
    return {"ok": True, "app": "Tailor", "has_api_key": bool(ai.get_api_key()), "name": profile.get("name", "")}


@router.get("/jobs")
def jobs():
    out = []
    for j in db.list_jobs():
        out.append({k: j[k] for k in ("id", "title", "company", "url", "status")} | {"drafts": j["draft_status"]})
    return {"jobs": out}


def _same_page(a: str, b: str) -> bool:
    pa, pb = urlparse(a or ""), urlparse(b or "")
    if not pa.hostname or pa.hostname != pb.hostname:
        return False
    return pa.path.rstrip("/").split("/apply")[0] == pb.path.rstrip("/").split("/apply")[0]


@router.post("/match")
def match(payload: dict = Body(...)):
    """Which saved job is this tab about? Exact page first, then same site + company name in the page title."""
    url, title = payload.get("url", ""), (payload.get("title") or "").lower()
    all_jobs = db.list_jobs()
    for j in all_jobs:
        if j["url"] and (j["url"] == url or _same_page(j["url"], url)):
            return {"job_id": j["id"]}
    host = urlparse(url).hostname or ""
    for j in all_jobs:
        if j["url"] and urlparse(j["url"]).hostname == host and j["company"] and j["company"].lower() in title:
            return {"job_id": j["id"]}
    return {"job_id": None}


def _merge_questions(old: str, new: str) -> str:
    seen = {line.split("  [")[0].strip().lower() for line in old.splitlines() if line.strip()}
    added = [line for line in new.splitlines() if line.strip() and line.split("  [")[0].strip().lower() not in seen]
    return "\n".join([x for x in old.splitlines() if x.strip()] + added)


@router.post("/import")
def import_page(payload: dict = Body(...)):
    """Save the job she's looking at, or add the questions she has reached (e.g. after signing in to Workday)."""
    url = (payload.get("url") or "").strip()
    text = (payload.get("text") or "").strip()
    digest = (payload.get("digest") or text)[:80000]
    if len(text) < 100:
        raise HTTPException(400, "This page has almost no text to read.")
    main = _main()
    reading = None
    if ai.get_api_key():
        reading = ai.read_job_page(url, digest)
    questions = fetcher.questions_from_reading(reading) if reading else []
    questions_text = "\n".join(q.as_line() for q in questions)

    job_id = payload.get("job_id")
    if job_id:
        job = main._job_or_404(int(job_id))
        fields = {"questions_text": _merge_questions(job["questions_text"], questions_text)}
        if reading and reading.get("is_job_posting") and len(job["posting_text"]) < 200 and reading.get("posting_text"):
            fields["posting_text"] = reading["posting_text"]
        db.update_job(job["id"], fields)
        added = len(fields["questions_text"].splitlines()) - len([x for x in job["questions_text"].splitlines() if x.strip()])
        return {"job_id": job["id"], "created": False, "questions_added": added, "has_api_key": bool(reading is not None)}

    if reading is not None and not reading.get("is_job_posting"):
        raise HTTPException(400, "This page doesn't look like a job posting.")
    new_id = db.create_job(
        {
            "url": url,
            "ats": main.detect_ats(url),
            "company": (reading or {}).get("company", ""),
            "title": (reading or {}).get("title") or payload.get("title", ""),
            "posting_text": (reading or {}).get("posting_text") or text[:30000],
            "questions_text": questions_text,
        }
    )
    return {"job_id": new_id, "created": True, "questions_added": len(questions), "has_api_key": reading is not None}


@router.post("/fill-plan")
def fill_plan(payload: dict = Body(...)):
    job_id = int(payload.get("job_id") or 0)
    fields = payload.get("fields") or []
    if not fields:
        raise HTTPException(400, "No form fields found on this page.")
    if len(fields) > 400:
        fields = fields[:400]
    packet = _main().packet(job_id)
    if not any(packet["ready"].values()):
        raise HTTPException(400, "Approve this job's resume, letter or answers in Tailor first. Only approved content is used.")
    for f in fields:
        f["fid"] = str(f.get("fid", ""))
    # Her own answer bank counts as approved: she wrote those answers herself.
    packet["answer_bank"] = [b for b in _main()._answer_bank() if b.get("answer", "").strip()]
    plan = autofill.build_plan(fields, packet, use_ai=bool(ai.get_api_key()))
    files = []
    if packet["ready"]["resume"]:
        files.append({"kind": "resume", "label": "Resume (.docx)"})
    if packet["ready"]["cover_letter"]:
        files.append({"kind": "cover_letter", "label": "Cover letter (.docx)"})
    return {"plan": plan, "files": files, "job": packet["job"]}


@router.post("/remember")
def remember(payload: dict = Body(...)):
    """She answered a new question on a form: keep it for next time."""
    _main().remember_answer(payload.get("question", ""), payload.get("answer", ""))
    return {"ok": True}


@router.get("/jobs/{job_id}/file/{kind}")
def file(job_id: int, kind: str):
    """The approved resume or cover letter, for attaching to an upload field."""
    main = _main()
    job = main._job_or_404(job_id)
    profile = main._profile()
    if kind == "resume":
        data = documents.resume_docx(profile, main._approved(job_id, "resume"))
        name = documents.safe_filename(profile.get("name", ""), "Resume", job.get("company", "")) + ".docx"
    elif kind == "cover_letter":
        data = documents.cover_letter_docx(profile, main._approved(job_id, "cover_letter")["text"])
        name = documents.safe_filename(profile.get("name", ""), "Cover_Letter", job.get("company", "")) + ".docx"
    else:
        raise HTTPException(404, "Unknown file")
    return {"name": name, "mime": main.DOCX, "base64": base64.b64encode(data).decode()}
