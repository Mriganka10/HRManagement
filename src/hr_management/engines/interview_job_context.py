"""Job-fit interview questions grounded in the opening itself (ported from Job-Hunting-Agent).

Every interview reserves a few slots for questions built from the job opening HR wrote:
its responsibilities, required skills, experience level and work location. Nothing is
invented about the company; questions only quote the opening.
"""
from __future__ import annotations

import re
from typing import Any

from .interview_questions import select_question_sequence

JOB_FIT_SLOTS = {"quick": 2, "standard": 3, "deep": 4}
_RESPONSIBILITY_VERBS = re.compile(
    r"\b(?:build|design|develop|own|lead|implement|deploy|maintain|analy[sz]e|create|optimi[sz]e|collaborate|"
    r"manage|drive|deliver|automate|monitor|improve|write|test|research|integrate|scale|support|handle|coordinate|"
    r"recruit|prepare|review|conduct|plan|negotiate|reconcile|track|report)\w*\b",
    re.I,
)
_BOILERPLATE = re.compile(
    r"\b(?:equal opportunity|apply now|benefits|salary|perks|about us|our company|we are an?|click|privacy|cookie|"
    r"diversity|inclusive|insurance|holidays?)\b",
    re.I,
)


def role_focus(*, title: str, skills: tuple[str, ...], description: str, min_years: float, location: str = "",
               company: str = "") -> dict[str, Any]:
    return {
        "title": title or "this role", "company": company, "location": location,
        "skills": list(dict.fromkeys(skills))[:10], "responsibilities": _responsibilities(description)[:4],
        "required_experience": float(min_years or 0),
    }


def build_job_fit_group(focus: dict[str, Any]) -> dict[str, Any]:
    title, company = focus["title"], focus["company"]
    at_company = f" at {company}" if company else ""
    questions: list[str] = [
        f"Why are you interested in the {title} role{at_company}, and what about your background makes you a strong fit for it?",
    ]
    for responsibility in focus["responsibilities"]:
        questions.append(f'The job description says the role will "{responsibility}". Describe a time you did something similar, '
                         "what you did yourself, and how you measured the result.")
    skills = focus["skills"]
    if skills:
        questions.append(f"This role relies on {_join(skills[:3])}. Pick the one you are strongest in and walk me through the most "
                         "demanding problem you solved with it.")
    years = focus["required_experience"]
    if years > 0:
        questions.append(f"This position asks for about {years:g}+ years of experience. Which of your projects best show you can "
                         "work at that level, and where would you still need support?")
    else:
        questions.append(f"This is an entry-level {title} role. What have you already done that shows you can contribute from "
                         "your first weeks?")
    questions.append(f"Imagine your first 90 days as a {title}{at_company}. What would you aim to learn, deliver, and improve?")
    return {"title": f"Job Fit: {title}", "tag": title, "topic": "job_fit", "questions": list(dict.fromkeys(questions))}


def select_job_interview_sequence(job_group: dict[str, Any], generic_groups: list[dict[str, Any]], limit: int, mode: str, *,
                                  seed: str | None = None) -> list[dict[str, Any]]:
    """Reserve job-fit slots, fill the rest from the general bank, interleave."""
    slots = min(JOB_FIT_SLOTS.get(mode, 3), len(job_group.get("questions") or []), limit)
    job_questions = select_question_sequence([job_group], slots, mode, seed=seed)
    opener = job_group["questions"][0]
    job_questions.sort(key=lambda item: item["question"] != opener)
    general = select_question_sequence(generic_groups, limit - len(job_questions), mode, seed=seed)
    combined: list[dict[str, Any]] = []
    if job_questions:
        combined.append(job_questions.pop(0))
    gap = max(1, round(len(general) / (len(job_questions) + 1))) if job_questions else len(general) + 1
    for index, item in enumerate(general, start=1):
        combined.append(item)
        if job_questions and index % gap == 0:
            combined.append(job_questions.pop(0))
    combined.extend(job_questions)
    return [{**item, "id": f"q{index}"} for index, item in enumerate(combined[:limit], start=1)]


def _responsibilities(description: str) -> list[str]:
    if not (description or "").strip():
        return []
    sentences = re.split(r"(?<=[.!?;])\s+|\s*[•▪●]\s*|\n+", description)
    picked: list[str] = []
    for sentence in sentences:
        cleaned = re.sub(r"\s+", " ", sentence).strip(" -:;.")
        # Drop a leading label such as "Responsibilities:" or "Key duties -".
        cleaned = re.sub(r"^(?:key |main |your |core )?(?:responsibilities|duties|role|what you(?:'ll| will) do)\s*[:\-–]\s*",
                         "", cleaned, flags=re.I).strip(" -:;.")
        words = cleaned.split()
        if not (5 <= len(words) <= 26) or _BOILERPLATE.search(cleaned):
            continue
        if not _RESPONSIBILITY_VERBS.search(" ".join(words[:4])):
            continue
        if re.search(r"\b\d+\+?\s*(?:years?|yrs?)\b", cleaned, re.I):
            continue
        text = cleaned[0].lower() + cleaned[1:] if cleaned[:2] != cleaned[:2].upper() else cleaned
        if text not in picked:
            picked.append(text)
    return picked


def _join(items: list[str]) -> str:
    if len(items) <= 1:
        return "".join(items)
    return ", ".join(items[:-1]) + f" and {items[-1]}"
