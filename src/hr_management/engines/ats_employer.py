"""Employer fit score: the ATS engine's evidence re-weighted for a hiring decision.

The ATS engine (from Job-Hunting-Agent) is built to coach job seekers, so about a third of
its score rewards an "ATS-friendly" format: standard section headings, bullet style and
writing polish. That is useful feedback, but it is the wrong basis for rejecting someone:
the same candidate scored 83 with headings and 71 without them.

For screening, the same four measured categories are combined with employer weights:

    category                job-seeker ATS   employer fit
    Skills & Keywords             30              40
    Experience & Projects         35              45
    Structure                     20              10
    Writing Quality               15               5

Required skills, years of experience and degree checks are inside the Skills and
Experience categories, so they keep their full effect. The format-based score is kept in
the report (``ats_format_score``) as feedback for the candidate.

Missing headings must not hide experience either. When a resume has no recognisable
Experience/Projects heading (or lost its line breaks in the PDF), ``recover_resume`` rebuilds
the sections from the content itself (date ranges, role lines, bullets, inline headings) and
the resume is scored on that; the candidate still gets the advice to add standard headings.

``HRM_ATS_SCORING=ats`` switches back to the job-seeker score.
"""
from __future__ import annotations

import re
from dataclasses import replace
from typing import Any

from .models import Resume
from .resume import SECTION_ALIASES, extract_roles, extract_sections, extract_skills, normalize_text

DATE_RANGE = re.compile(
    r"\b(?:(?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\.?\s+)?(?:19|20)\d{2}\s*(?:-|–|—|to)\s*"
    r"(?:present|current|now|till date|(?:(?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\.?\s+)?(?:19|20)\d{2})\b",
    re.I,
)
EDUCATION_LINE = re.compile(r"\b(?:b\.?\s?tech|b\.?e\.?|bachelor|master|m\.?\s?tech|mba|bsc|b\.sc|msc|m\.sc|ph\.?d|diploma|"
                            r"university|college|institute|cgpa|gpa|class x|class xii|12th|10th)\b", re.I)
HEADINGS = sorted({alias for names in SECTION_ALIASES.values() for alias in names if len(alias) > 5}, key=len, reverse=True)

EMPLOYER_WEIGHTS = {"Skills & Keywords": 40, "Experience & Projects": 45, "Structure": 10, "Writing Quality": 5}
ORDER = ("Skills & Keywords", "Experience & Projects", "Structure", "Writing Quality")


def employer_fit(report: dict[str, Any]) -> dict[str, Any]:
    """Return ``report`` re-scored for hiring (the original score is kept as ``ats_format_score``)."""
    rows = {row["name"]: row for row in report.get("score_breakdown") or [] if row.get("max")}
    if not all(name in rows for name in EMPLOYER_WEIGHTS):
        return report
    breakdown = []
    total = 0.0
    for name in ORDER:
        ratio = max(0.0, min(1.0, float(rows[name]["points"]) / float(rows[name]["max"])))
        points = round(ratio * EMPLOYER_WEIGHTS[name], 1)
        total += points
        breakdown.append({"name": name, "points": points, "max": EMPLOYER_WEIGHTS[name]})
    score = int(round(total))
    low, high = (report.get("score_range") or (report.get("score", 0), report.get("score", 0)))[:2]
    spread = max(3, round((float(high) - float(low)) / 2))
    return {
        **report,
        "score": score,
        "ats_format_score": report.get("score"),
        "ats_format_breakdown": report.get("score_breakdown"),
        "score_breakdown": breakdown,
        "score_range": [max(0, score - spread), min(100, score + spread)],
        "scoring": "employer",
    }


def _reflow(text: str) -> str:
    """Put back line breaks a PDF lost: before inline headings, bullets and date-range role lines."""
    if text.count("\n") >= 15:
        return text
    out = text
    for heading in HEADINGS:
        out = re.sub(rf"(?<!\n)\s+({re.escape(heading.upper())})\s+", r"\n\1\n", out)
    out = re.sub(r"\s+(?=[-•▪●]\s+[A-Z])", "\n", out)
    out = re.sub(r"\s+(?=(?:[A-Z][\w&.()/]*\s+){1,6}\|\s)", "\n", out)
    return out


def recover_resume(resume: Resume) -> Resume | None:
    """A copy of ``resume`` with Experience/Skills/Summary rebuilt from content, or None if not needed."""
    sections = resume.sections or {}
    if (sections.get("experience") or "").strip() or (sections.get("projects") or "").strip():
        return None
    text = normalize_text(_reflow(resume.text))
    rebuilt = dict(extract_sections(text))
    if (rebuilt.get("experience") or "").strip() or (rebuilt.get("projects") or "").strip():
        return replace(resume, text=text, sections=rebuilt, inferred_skills=extract_skills(text), inferred_roles=extract_roles(text))
    lines = [line for line in text.splitlines() if line.strip()]
    dated = [i for i, line in enumerate(lines) if DATE_RANGE.search(line) and not EDUCATION_LINE.search(line)]
    if not dated:
        return None
    start = dated[0]
    end = next((i for i in range(start + 1, len(lines)) if EDUCATION_LINE.search(lines[i]) and not DATE_RANGE.search(lines[i])
                and i > dated[-1]), len(lines))
    rebuilt["experience"] = "\n".join(lines[start:end])
    if not (rebuilt.get("skills") or "").strip():
        skill_lines = [line for line in lines[:start] if len(re.findall(r",", line)) >= 2]
        if skill_lines:
            rebuilt["skills"] = "\n".join(skill_lines)
    if not (rebuilt.get("education") or "").strip():
        education = [line for line in lines[end:] if EDUCATION_LINE.search(line)]
        if education:
            rebuilt["education"] = "\n".join(education)
    if not (rebuilt.get("summary") or "").strip():
        summary = next((line for line in lines[:start] if len(line.split()) >= 15 and line.count(",") < 6), "")
        if summary:
            rebuilt["summary"] = summary
    return replace(resume, text=text, sections=rebuilt)
