"""Data shapes shared by the database, the API and Claude's structured outputs."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


# ---------- Profile (her single source of truth) ----------


class Link(BaseModel):
    label: str = Field(description="e.g. LinkedIn, Portfolio, GitHub")
    url: str


class Accomplishment(BaseModel):
    id: str = Field(description="Short stable id, e.g. 'a1'")
    text: str = Field(description="What she did and the result, in her words")
    metrics: str = Field(default="", description="Numbers that back it up, if any")
    skills: list[str] = Field(default_factory=list)


class Experience(BaseModel):
    id: str = Field(description="Short stable id, e.g. 'e1'")
    company: str
    title: str
    location: str = ""
    start: str = Field(default="", description="e.g. 'Mar 2019'")
    end: str = Field(default="", description="e.g. 'Present'")
    description: str = Field(default="", description="One-line context about the role/team")
    accomplishments: list[Accomplishment] = Field(default_factory=list)


class Education(BaseModel):
    school: str
    degree: str = ""
    field: str = ""
    start: str = ""
    end: str = ""
    details: str = ""


class Certification(BaseModel):
    name: str
    issuer: str = ""
    year: str = ""


class Profile(BaseModel):
    name: str = ""
    headline: str = ""
    email: str = ""
    phone: str = ""
    location: str = ""
    links: list[Link] = Field(default_factory=list)
    summary: str = ""
    experiences: list[Experience] = Field(default_factory=list)
    skills: list[str] = Field(default_factory=list)
    education: list[Education] = Field(default_factory=list)
    certifications: list[Certification] = Field(default_factory=list)
    extra_notes: str = Field(
        default="",
        description="Anything else true about her that drafts may use: volunteering, awards, preferences",
    )


class AnswerBankItem(BaseModel):
    question: str
    answer: str


DEFAULT_ANSWER_BANK = [
    AnswerBankItem(question="Are you legally authorized to work in the United States?", answer=""),
    AnswerBankItem(question="Will you now or in the future require visa sponsorship?", answer=""),
    AnswerBankItem(question="What are your salary expectations?", answer=""),
    AnswerBankItem(question="When can you start? / What is your notice period?", answer=""),
    AnswerBankItem(question="Are you willing to relocate?", answer=""),
    AnswerBankItem(question="Are you open to remote / hybrid / on-site work?", answer=""),
    AnswerBankItem(question="Why are you looking to leave your current role?", answer=""),
    AnswerBankItem(question="How did you hear about this position?", answer=""),
]


# ---------- Job analysis ----------


class JobAnalysis(BaseModel):
    company: str
    title: str
    location: str = ""
    must_haves: list[str] = Field(description="Hard requirements from the posting")
    nice_to_haves: list[str] = Field(default_factory=list)
    keywords: list[str] = Field(description="Skills/terms an ATS or recruiter will scan for")
    responsibilities: list[str] = Field(default_factory=list)
    culture_notes: str = Field(default="", description="Tone, values, team details worth echoing")
    fit_summary: str = Field(description="2-3 sentences: how her profile lines up, strongest angles")
    gaps: list[str] = Field(
        default_factory=list,
        description="Requirements her profile does not show evidence for. Be honest.",
    )


# ---------- Drafts ----------


class ResumeBullet(BaseModel):
    text: str
    source_ids: list[str] = Field(
        description="Ids of the profile accomplishments this bullet is based on. Empty only if it uses no profile fact."
    )
    flagged: bool = Field(
        description="True if the bullet states anything not directly supported by the cited profile facts"
    )
    note: str = Field(default="", description="Why it is flagged, or what was emphasized for this job")


class ResumeRole(BaseModel):
    experience_id: str
    company: str
    title: str
    location: str = ""
    start: str = ""
    end: str = ""
    bullets: list[ResumeBullet]


class TailoredResume(BaseModel):
    headline: str
    summary: str
    roles: list[ResumeRole]
    skills: list[str] = Field(description="Ordered most-relevant first; only skills from her profile")
    change_notes: str = Field(description="Short explanation to her of what was tailored and why")


class CoverLetter(BaseModel):
    text: str = Field(description="The full letter, plain text with blank lines between paragraphs")
    flagged_claims: list[str] = Field(
        default_factory=list, description="Any sentence that goes beyond her profile facts"
    )
    change_notes: str = ""


class FormAnswer(BaseModel):
    question: str
    answer: str
    source: str = Field(description="'answer bank', 'profile', or 'needs her input'")
    flagged: bool = Field(description="True if she must check or fill this in herself")
    note: str = ""


class FormAnswers(BaseModel):
    answers: list[FormAnswer]


# ---------- Reading an arbitrary job page ----------


class PageQuestion(BaseModel):
    label: str = Field(description="The question exactly as worded on the page")
    required: bool = False
    options: list[str] = Field(default_factory=list, description="Answer choices, if the question offers fixed choices")
    kind: Literal["custom", "eeo"] = Field(
        default="custom", description="'eeo' for voluntary demographic questions (gender, race, veteran, disability)"
    )
    max_length: int | None = Field(default=None, description="Character limit if the page states one")


class PageReading(BaseModel):
    is_job_posting: bool = Field(description="False if this page is not a specific job posting or application")
    company: str = ""
    title: str = ""
    location: str = ""
    posting_text: str = Field(
        default="",
        description="The complete job description copied faithfully as plain text (headings and bullets kept), "
        "without site navigation, cookie banners or footer boilerplate",
    )
    questions: list[PageQuestion] = Field(
        default_factory=list,
        description="Questions this application asks that the candidate must answer, in page order",
    )
    questions_note: str = Field(
        default="",
        description="If the page says the application has questions but does not list them (e.g. shown only after "
        "signing in), one short sentence telling the candidate that and to paste them in when she reaches them. Else empty.",
    )


# ---------- Job discovery ----------

WorkMode = Literal["remote", "hybrid", "onsite"]
JobType = Literal["full_time", "part_time", "contract"]


class FollowedCompany(BaseModel):
    name: str
    ats: Literal["Greenhouse", "Lever", "Ashby"]
    token: str = Field(description="The company's board name in that system, e.g. 'airbnb'")
    url: str = ""


class SearchPrefs(BaseModel):
    roles: list[str] = Field(default_factory=list, description="Job titles or keywords she wants")
    home: str = Field(default="", description="City and state, or ZIP code")
    distance_miles: int = Field(default=25, ge=0, le=500, description="0 means any distance")
    work_modes: list[WorkMode] = Field(default_factory=lambda: ["remote", "hybrid", "onsite"])
    remote_region: str = Field(default="United States", description="Where remote jobs must allow her to live")
    min_salary: int = Field(default=0, ge=0, description="Yearly, in her currency. 0 means no minimum")
    hide_unlisted_salary: bool = False
    job_types: list[JobType] = Field(default_factory=lambda: ["full_time"])
    posted_within_days: int = Field(default=14, ge=1, le=60)
    avoid: list[str] = Field(default_factory=list, description="Words or companies she never wants to see")
    notes: str = Field(default="", description="Anything else, in her words, for Claude to weigh")
    country: str = "us"
    sources: dict[str, bool] = Field(default_factory=lambda: {"muse": True, "remotive": True, "adzuna": True})
    companies: list[FollowedCompany] = Field(default_factory=list)


class LeadAssessment(BaseModel):
    id: str = Field(description="The lead id exactly as given")
    score: int = Field(description="0-100: how well this job fits her experience and wishes. 80+ only for strong fits")
    why: str = Field(description="One or two sentences to her on why it fits, naming real experience from her profile")
    concerns: list[str] = Field(default_factory=list, description="Short honest gaps or doubts, at most 3")
    workplace: Literal["remote", "hybrid", "onsite", "unknown"] = Field(
        description="Where the work happens, judged from the posting"
    )
    meets_preferences: bool = Field(
        description="False if the posting clearly breaks one of her stated preferences (work style, region, pay, job type, avoid list, notes)"
    )
    preference_note: str = Field(default="", description="If it breaks a preference, which one, in a few words")


class LeadAssessments(BaseModel):
    items: list[LeadAssessment]


class RoleSuggestions(BaseModel):
    roles: list[str] = Field(description="3-6 job titles she is a strong candidate for, most fitting first")
