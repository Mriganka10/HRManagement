"""How applications are shown to candidates and to HR (what each audience may see)."""
from __future__ import annotations

from .. import db, pipeline
from ..roles import get_role
from . import assessment, evaluation, interview, proctor


def _ats_summary(report: dict | None) -> dict | None:
    if not report:
        return None
    return {
        key: report.get(key)
        for key in ("score", "score_breakdown", "strengths", "improvements", "matched_keywords", "missing_keywords",
                    "role_profile", "confidence_label", "score_range", "extraction", "ats_format_score", "scoring", "sections_recovered")
    }


def candidate_application(app: dict) -> dict:
    test = db.mock_test_for_application(app["id"])
    iv = db.interview_for_application(app["id"])
    role = get_role(app["role_key"])
    return {
        "id": app["id"],
        "role": role.public() if role else {"key": app["role_key"], "title": app["role_title"]},
        "role_title": app["role_title"],
        "full_name": app["full_name"],
        "source": app.get("source") or "portal",
        "stage": pipeline.stage_view(app["stage"], app.get("source")),
        "thresholds": pipeline.thresholds(app["role_key"]),
        "created_at": app["created_at"],
        "updated_at": app["updated_at"],
        "resume_name": app["resume_name"],
        "ats": _ats_summary(app.get("ats_report")),
        "test": (
            {"status": test["status"], "percent": test.get("percent"),
             "summary": assessment.candidate_summary(test.get("scorecard") or {}) if test["status"] == "completed" else None}
            if test else None
        ),
        "interview": (
            {"status": iv["status"], "score": iv.get("score"),
             "summary": interview.candidate_summary(iv.get("report") or {}) if iv["status"] == "completed" else None}
            if iv else None
        ),
        "onboarding": _onboarding_summary(app),
    }


def _onboarding_summary(app: dict) -> dict | None:
    record = db.fetch_one("SELECT status, submitted_at, employee_id FROM onboarding WHERE application_id = ?", (app["id"],))
    if not record:
        # Candidates onboarded from HR's onboarding list (resume drive) have an onboarding case instead.
        record = db.fetch_one("SELECT status, completed_at AS submitted_at, employee_id FROM onboarding_cases "
                              "WHERE application_id = ? AND status <> 'withdrawn' ORDER BY id DESC", (app["id"],))
    if not record:
        return None
    employee = db.fetch_one("SELECT employee_code, date_of_joining FROM employees WHERE id = ?", (record["employee_id"],)) if record.get("employee_id") else None
    return {"status": record["status"], "submitted_at": record.get("submitted_at"),
            "employee_code": (employee or {}).get("employee_code"), "date_of_joining": (employee or {}).get("date_of_joining")}


def hr_row(app: dict) -> dict:
    return {
        "id": app["id"],
        "email": app["email"],
        "full_name": app["full_name"],
        "phone": app["phone"],
        "role_key": app["role_key"],
        "role_title": app["role_title"],
        "experience_years": app["experience_years"],
        "source": app.get("source") or "portal",
        "stage": pipeline.stage_view(app["stage"], app.get("source")),
        "ats_score": app.get("ats_score"),
        "test_percent": app.get("test_percent"),
        "interview_score": app.get("interview_score"),
        "created_at": app["created_at"],
        "updated_at": app["updated_at"],
    }


def _interview_review(iv: dict) -> dict | None:
    """Per-question evidence for HR: answer, key points (made/missed), AI reason, test results."""
    report = iv.get("report") or {}
    answers = report.get("answers") or []
    if not answers:
        return None
    return {
        "mode": report.get("evaluation_mode") or "",
        "rules_score": report.get("rules_score"), "ai_score": report.get("ai_score"),
        "ai_summary": report.get("ai_summary") or "",
        "reasons": report.get("review_reasons") or [],
        "answers": [{
            "question": a.get("question"), "category": a.get("category"), "answer": a.get("answer"), "answer_type": a.get("answer_type"),
            "code_language": a.get("code_language"), "score": a.get("score"), "rules_score": a.get("rules_score"), "ai_score": a.get("ai_score"),
            "key_points": a.get("key_points") or [], "ai_reason": a.get("ai_reason") or "", "factual_errors": a.get("factual_errors") or [],
            "notes": a.get("improvements") or [], "test_results": a.get("test_results"), "model_solution": a.get("model_solution") or "",
        } for a in answers],
    }


def hr_detail(app: dict) -> dict:
    test = db.mock_test_for_application(app["id"]) or {}
    iv = db.interview_for_application(app["id"]) or {}
    questions = {str(q["id"]): q for q in iv.get("questions") or []}
    transcript = [
        {"question": questions.get(qid, {}).get("question", ""), "category": questions.get(qid, {}).get("category", ""),
         "answer_type": answer.get("answer_type"), "answer": answer.get("answer", "")}
        for qid, answer in (iv.get("answers") or {}).items()
    ]
    return {
        **hr_row(app),
        "resume_name": app["resume_name"],
        "ats_report": app.get("ats_report"),
        "thresholds": pipeline.thresholds(app["role_key"]),
        "test": {
            "status": test.get("status"), "percent": test.get("percent"), "started_at": test.get("started_at"),
            "completed_at": test.get("completed_at"), "integrity": test.get("integrity"),
            "scorecard": {k: v for k, v in (test.get("scorecard") or {}).items() if k != "review"},
            "monitoring": proctor.summary(app["id"], "mock_test"),
        } if test else None,
        "interview": {
            "status": iv.get("status"), "score": iv.get("score"), "started_at": iv.get("started_at"),
            "completed_at": iv.get("completed_at"), "integrity": iv.get("integrity"),
            "report": {k: v for k, v in (iv.get("report") or {}).items() if k != "answers"}, "transcript": transcript,
            "review": _interview_review(iv),
            "monitoring": proctor.summary(app["id"], "mock_interview"),
        } if iv else None,
        "events": db.events_for_application(app["id"]),
        "emails": db.emails(app["id"]),
        "evaluation": _evaluation(app),
        "onboarding": _onboarding_summary(app),
    }


def _evaluation(app: dict) -> dict | None:
    if app.get("test_percent") is None and app.get("interview_score") is None:
        return None
    card = evaluation.scorecard(app)
    return {"scorecard": card, "swot": evaluation.swot(app, card)}
