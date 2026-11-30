"""Reading uploaded resumes and writing ATS-friendly resume / cover letter files."""

from __future__ import annotations

import io
import re

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Pt
from pypdf import PdfReader


def extract_text(filename: str, data: bytes) -> str:
    name = filename.lower()
    if name.endswith(".pdf"):
        reader = PdfReader(io.BytesIO(data))
        return "\n".join((p.extract_text() or "") for p in reader.pages).strip()
    if name.endswith(".docx"):
        doc = Document(io.BytesIO(data))
        parts = [p.text for p in doc.paragraphs]
        for table in doc.tables:
            for row in table.rows:
                parts.append(" | ".join(c.text for c in row.cells))
        return "\n".join(parts).strip()
    return data.decode("utf-8", errors="replace").strip()


def safe_filename(*parts: str) -> str:
    joined = "_".join(p for p in parts if p)
    return re.sub(r"[^A-Za-z0-9_-]+", "_", joined).strip("_")[:80] or "document"


def _base_doc() -> Document:
    doc = Document()
    style = doc.styles["Normal"]
    style.font.name = "Calibri"
    style.font.size = Pt(10.5)
    for section in doc.sections:
        section.top_margin = section.bottom_margin = Pt(42)
        section.left_margin = section.right_margin = Pt(50)
    return doc


def _para(doc, text="", bold=False, size=None, align=None, space_after=2, italic=False):
    p = doc.add_paragraph()
    run = p.add_run(text)
    run.bold = bold
    run.italic = italic
    if size:
        run.font.size = Pt(size)
    if align:
        p.alignment = align
    p.paragraph_format.space_after = Pt(space_after)
    p.paragraph_format.space_before = Pt(0)
    return p


def _heading(doc, text):
    p = _para(doc, text.upper(), bold=True, size=11, space_after=3)
    p.paragraph_format.space_before = Pt(8)
    return p


def contact_line(profile: dict) -> str:
    bits = [profile.get("location"), profile.get("phone"), profile.get("email")]
    bits += [l.get("url") for l in profile.get("links", [])]
    return "  |  ".join(b for b in bits if b)


def resume_docx(profile: dict, resume: dict) -> bytes:
    """Single column, standard headings, no tables or graphics: parses cleanly in Workday, Greenhouse, etc."""
    doc = _base_doc()
    _para(doc, profile.get("name", ""), bold=True, size=18, align=WD_ALIGN_PARAGRAPH.CENTER)
    _para(doc, contact_line(profile), size=9.5, align=WD_ALIGN_PARAGRAPH.CENTER, space_after=6)
    if resume.get("headline"):
        _para(doc, resume["headline"], bold=True, align=WD_ALIGN_PARAGRAPH.CENTER, space_after=6)

    if resume.get("summary"):
        _heading(doc, "Summary")
        _para(doc, resume["summary"], space_after=4)

    _heading(doc, "Experience")
    for role in resume.get("roles", []):
        p = _para(doc, "", space_after=0)
        p.paragraph_format.space_before = Pt(4)
        r = p.add_run(f"{role.get('title', '')}, {role.get('company', '')}")
        r.bold = True
        dates = " - ".join(x for x in [role.get("start"), role.get("end")] if x)
        meta = "  |  ".join(x for x in [role.get("location"), dates] if x)
        if meta:
            p.add_run(f"  |  {meta}")
        for b in role.get("bullets", []):
            bp = doc.add_paragraph(b.get("text", ""), style="List Bullet")
            bp.paragraph_format.space_after = Pt(1)

    if resume.get("skills"):
        _heading(doc, "Skills")
        _para(doc, ", ".join(resume["skills"]))

    if profile.get("education"):
        _heading(doc, "Education")
        for e in profile["education"]:
            line = ", ".join(x for x in [e.get("degree"), e.get("field")] if x)
            line = f"{line}, {e.get('school', '')}" if line else e.get("school", "")
            if e.get("end"):
                line += f" ({e['end']})"
            _para(doc, line)

    if profile.get("certifications"):
        _heading(doc, "Certifications")
        for c in profile["certifications"]:
            _para(doc, ", ".join(x for x in [c.get("name"), c.get("issuer"), c.get("year")] if x))

    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def cover_letter_docx(profile: dict, text: str) -> bytes:
    doc = _base_doc()
    doc.styles["Normal"].font.size = Pt(11)
    _para(doc, profile.get("name", ""), bold=True, size=14)
    _para(doc, contact_line(profile), size=9.5, space_after=14)
    for block in re.split(r"\n\s*\n", text.strip()):
        _para(doc, block.strip(), space_after=10)
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()
