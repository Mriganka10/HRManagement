"""Stage 1 — resume upload and ATS screening against the chosen role.

The ATS engine is the deterministic scorer from Job-Hunting-Agent. Here the job
description comes from the role catalogue (the opening the candidate applied to),
so every candidate for a role is scored against the same requirements.

For the hiring decision the engine's evidence is re-weighted towards skills and
experience (``engines/ats_employer``), so resume formatting cannot sink a good candidate.
Scanned PDFs and photos of a resume are read with OCR (``engines/ocr``) and two-column
PDFs are read column by column.
"""
from __future__ import annotations

from dataclasses import asdict
from pathlib import Path

from .. import db, pipeline, storage
from ..engines.ats import score_resume
from ..engines.ats_employer import employer_fit, recover_resume
from ..engines.models import CandidateProfile
from ..engines.resume import parse_resume
from ..roles import Role, get_role
from ..settings import get_settings
from . import Notice, ServiceError

ALLOWED_EXTENSIONS = {".pdf", ".docx", ".txt", ".md", ".png", ".jpg", ".jpeg"}
IMAGE_SIGNATURES = (b"\x89PNG\r\n\x1a\n", b"\xff\xd8\xff")
MIN_RESUME_CHARS = 200


def ats_report_dict(report) -> dict:
    data = asdict(report)
    data["score_breakdown"] = [
        {"name": name, "points": points, "max": maximum} for name, points, maximum in report.score_breakdown
    ]
    return data


def score_text_for_role(resume, role: Role, *, experience_years: float, full_name: str = "", email: str = "") -> dict:
    """Score an already-parsed resume against an opening (hiring score + extraction method)."""
    profile = CandidateProfile(
        name=full_name, email=email, target_roles=(role.title,), skills=role.skills,
        experience_years=float(experience_years or 0), job_description=role.description,
    )
    report = ats_report_dict(score_resume(resume, profile))
    report["extraction"] = getattr(resume, "extraction", "text")
    if get_settings().ats_scoring != "employer":
        return report
    report = employer_fit(report)
    recovered = recover_resume(resume)
    if recovered is not None:
        # No Experience/Projects heading was found: score the content read without headings,
        # and keep the advice to add them (the format score shows what an ATS would do).
        second = employer_fit(ats_report_dict(score_resume(recovered, profile)))
        if second["score"] > report["score"]:
            advice = "Your resume has no standard section headings (for example Experience, Skills, Education), so we read it without them. Many ATS tools cannot."
            second.update(extraction=report["extraction"], sections_recovered=True,
                          ats_format_score=report["ats_format_score"], ats_format_breakdown=report["ats_format_breakdown"],
                          improvements=[advice, *[i for i in second.get("improvements") or [] if "standard ATS sections" not in i]])
            report = second
    return report


def score_for_role(resume_path: Path, role: Role, *, experience_years: float, full_name: str, email: str) -> dict:
    try:
        resume = parse_resume(resume_path)
    except ValueError as exc:
        raise ServiceError(str(exc)) from exc
    except Exception as exc:  # unreadable/corrupt file
        raise ServiceError("We could not read this resume. Please upload a PDF, DOCX or a clear photo of it.") from exc
    if len(resume.text) < MIN_RESUME_CHARS:
        raise ServiceError("We could not read enough text from this resume. If it is a scan or photo, upload a clearer "
                           "copy, or the original PDF/DOCX.")
    return score_text_for_role(resume, role, experience_years=experience_years, full_name=full_name, email=email)


def submit_application(
    *, email: str, role_key: str, full_name: str, phone: str, experience_years: float,
    filename: str, content: bytes,
) -> tuple[dict, Notice]:
    cfg = get_settings()
    role = get_role(role_key)
    if role is None:
        raise ServiceError("Please choose a valid role.")
    full_name = (full_name or "").strip()[:120]
    if len(full_name) < 2:
        raise ServiceError("Please enter your full name.")
    if not 0 <= float(experience_years) <= 50:
        raise ServiceError("Experience must be between 0 and 50 years.")
    suffix = Path(filename or "").suffix.lower()
    if suffix not in ALLOWED_EXTENSIONS:
        raise ServiceError("Upload a PDF, DOCX, TXT, MD, PNG or JPG resume.")
    if not content:
        raise ServiceError("The uploaded file is empty.")
    if len(content) > cfg.max_upload_mb * 1024 * 1024:
        raise ServiceError(f"Resume must be {cfg.max_upload_mb} MB or smaller.")
    # Check the bytes, not just the extension.
    if suffix == ".pdf" and not content.startswith(b"%PDF"):
        raise ServiceError("This file is not a valid PDF.")
    if suffix == ".docx" and not content.startswith(b"PK"):
        raise ServiceError("This file is not a valid DOCX.")
    if suffix in {".png", ".jpg", ".jpeg"} and not content.startswith(IMAGE_SIGNATURES):
        raise ServiceError("This file is not a valid PNG or JPG image.")
    if role.status != "open":
        raise ServiceError("This role is no longer accepting applications.", 410)
    if db.application_for_role(email, role.key):
        raise ServiceError(f"You have already applied for {role.title}.", 409)

    import tempfile

    with tempfile.TemporaryDirectory() as tmp:
        local = Path(tmp) / f"resume{suffix}"
        local.write_bytes(content)
        report = score_for_role(local, role, experience_years=experience_years, full_name=full_name, email=email)
    resume_key = storage.put(storage.new_key("resumes", f"resume{suffix}"), content)

    try:
        application_id = db.create_application(
            email=email, role_key=role.key, role_title=role.title, full_name=full_name, phone=(phone or "").strip()[:30],
            experience_years=float(experience_years), resume_name=Path(filename).name[:200], resume_path=resume_key,
            stage=pipeline.SCREENING,
        )
    except Exception as exc:  # unique (email, role) raced by a double submit
        storage.delete(resume_key)
        raise ServiceError(f"You have already applied for {role.title}.", 409) from exc

    db.add_event(application_id, "applied", actor=email, to_stage=pipeline.SCREENING, detail={"resume": Path(filename).name})
    decision = pipeline.decide_ats(float(report["score"]), role.key)
    db.transition_stage(application_id, (pipeline.SCREENING,), decision.next_stage, ats_score=decision.score, ats_report=report)
    db.add_event(
        application_id, "ats_scored", actor="system", from_stage=pipeline.SCREENING, to_stage=decision.next_stage,
        detail={"score": decision.score, "threshold": decision.threshold, "passed": decision.passed},
    )
    notice = Notice(
        kind=decision.email_kind, application_id=application_id, score=decision.score, threshold=decision.threshold,
        next_threshold=pipeline.pass_marks(role.key)["test"] if decision.passed else None,
    )
    return db.application(application_id), notice  # type: ignore[return-value]
