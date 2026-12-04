"""Stage 3 — role-based interview, scored for a hiring decision.

- Questions: job-fit questions built from the opening (its responsibilities and skills),
  then the interview bank at the candidate's level. Technical roles get coding problems;
  non-technical roles (HR, sales, finance, BA) get role-knowledge questions instead of
  system design and code.
- Answers are typed or dictated in the browser and autosaved after every question. Coding
  answers can run against the *sample* tests while answering ("Run sample tests").
- Scoring (``engines/interview_judge``): every answer is judged against model key points,
  by the AI judge when configured (80%) cross-checked by key-point rules (20%). Coding
  answers are graded by running hidden tests in the sandbox (``engines/code_runner``).
- Camera monitoring (``proctor``) runs during the interview when ``HRM_PROCTORING=camera``.
- No automatic rejection: an interview below the pass mark, or with a flag (monitoring
  warnings, AI/rules disagreement, code not executed...) goes to **HR review**. HR reads the
  transcript with the key points and either clears or rejects it (``hr_review``).
"""
from __future__ import annotations

import copy
import secrets
from typing import Any

from .. import db, notifications, pipeline
from ..engines import code_runner
from ..engines.guardrails import enforce as enforce_limit
from ..engines.interview_coding import add_coding_questions
from ..engines.interview_job_context import build_job_fit_group, role_focus, select_job_interview_sequence
from ..engines.interview_judge import evaluate_interview, review_reasons
from ..engines.interview_questions import build_question_groups, interview_level, select_question_sequence
from ..engines.interview_role_bank import TECHNICAL_TOPICS, family_for, role_group
from ..roles import get_role
from ..settings import get_settings
from . import Notice, ServiceError, proctor

MODE_LIMITS = {"quick": 5, "standard": 8, "deep": 10}
MAX_ANSWER_CHARS = 8000
KIND = "mock_interview"


def _mode() -> str:
    return get_settings().interview_mode if get_settings().interview_mode in MODE_LIMITS else "standard"


def _public_questions(questions: list[dict]) -> list[dict]:
    """Strip hidden tests and answers before sending questions to the browser."""
    public = []
    for item in questions:
        item = copy.deepcopy(item)
        item.pop("previously_asked", None)
        coding = item.get("coding")
        if isinstance(coding, dict):
            coding.pop("tests", None)
            coding.pop("expected_rows", None)  # the SQL answer
            coding["runnable"] = code_runner.runnable(str(coding.get("language") or ""))
        public.append(item)
    return public


def _clean_integrity(raw: Any, previous: dict | None = None) -> dict[str, int]:
    previous = previous or {}
    raw = raw if isinstance(raw, dict) else {}
    out = {}
    for key in ("tab_switches", "paste_events"):
        try:
            value = max(0, min(10_000, int(raw.get(key, 0))))
        except (TypeError, ValueError):
            value = 0
        out[key] = max(value, int(previous.get(key, 0) or 0))
    return out


def public_interview(interview: dict) -> dict:
    return {
        "interview_id": interview["id"],
        "status": interview["status"],
        "questions": _public_questions(interview.get("questions") or []),
        "answers": interview.get("answers") or {},
        "proctoring": proctor.enabled(),
        "monitoring": proctor.state(interview["application_id"], KIND) if proctor.enabled() else None,
    }


def build_questions(app: dict) -> list[dict]:
    role = get_role(app["role_key"])
    if role is None:
        raise ServiceError("This role is no longer open.", 410)
    mode = _mode()
    roles, skills = (role.title,), tuple(role.skills)
    level = interview_level(float(app.get("experience_years") or 0), role.title)
    groups = build_question_groups(roles, skills, level)
    family = family_for(role.title)
    if family:
        # Non-technical opening: role-knowledge questions replace design/code/troubleshooting.
        groups = [g for g in groups if g.get("topic") not in TECHNICAL_TOPICS]
        groups.insert(1, role_group(family))
    focus = role_focus(title=role.title, skills=skills, description=role.description, min_years=role.min_years,
                       location=role.location, company=get_settings().company_name)
    seed = secrets.token_hex(8)
    questions = select_job_interview_sequence(build_job_fit_group(focus), groups, MODE_LIMITS[mode], mode, seed=seed) \
        if MODE_LIMITS[mode] >= 4 else select_question_sequence(groups, MODE_LIMITS[mode], mode, seed=seed)
    if family:
        # General wording must not turn a non-technical interview into a code task.
        return [{**question, "answer_mode": "text", "editor_language": ""} for question in questions]
    return add_coding_questions(questions, roles=roles, skills=skills, level=level, mode=mode, previous_questions=[],
                                seed=secrets.token_hex(8))


def start(app: dict, *, proctor_ready: bool = False) -> dict:
    if app["stage"] == pipeline.INTERVIEW_PENDING:
        if proctor.enabled() and not proctor_ready:
            raise ServiceError("Turn on your camera and microphone to start the interview.", 409)
        if db.transition_stage(app["id"], (pipeline.INTERVIEW_PENDING,), pipeline.INTERVIEW_IN_PROGRESS):
            db.add_event(app["id"], "interview_started", actor=app["email"], from_stage=pipeline.INTERVIEW_PENDING,
                         to_stage=pipeline.INTERVIEW_IN_PROGRESS)
    elif app["stage"] != pipeline.INTERVIEW_IN_PROGRESS:
        raise ServiceError("The interview is not available for this application.", 409)
    interview = db.interview_for_application(app["id"])
    if interview is None:
        try:
            db.create_interview(application_id=app["id"], email=app["email"], questions=build_questions(app))
        except ServiceError:
            raise
        except Exception:  # created by a parallel request (UNIQUE application_id)
            pass
        interview = db.interview_for_application(app["id"])
    if proctor.enabled():
        if not proctor_ready:
            raise ServiceError("Turn on your camera and microphone to continue the interview.", 409)
        proctor.start(app["id"], KIND)
    return public_interview(interview)  # type: ignore[arg-type]


def _clean_answers(raw: Any, questions: list[dict]) -> dict[str, dict]:
    by_id = {str(item["id"]): item for item in questions}
    cleaned: dict[str, dict] = {}
    if isinstance(raw, dict):
        for key, value in raw.items():
            question = by_id.get(str(key))
            if question is None:
                continue
            text = value.get("answer") if isinstance(value, dict) else value
            cleaned[str(key)] = {
                "question_id": str(key),
                "answer": str(text or "")[:MAX_ANSWER_CHARS],
                "answer_type": "code" if question.get("answer_mode") == "code" else "text",
                "code_language": str(question.get("editor_language") or ""),
            }
    return cleaned


def _monitoring_ended(app: dict) -> bool:
    item = proctor.require_active(app["id"], KIND)
    return bool(item and item["status"] != "active")


def autosave(app: dict, answers: Any, integrity: Any) -> dict:
    interview = db.interview_for_application(app["id"])
    if not interview or interview["status"] != "in_progress":
        raise ServiceError("No running interview to save.", 409)
    merged = {**(interview.get("answers") or {}), **_clean_answers(answers, interview["questions"])}
    db.save_interview_answers(interview["id"], merged, _clean_integrity(integrity, interview.get("integrity")))
    ended = _monitoring_ended(app)
    return {"saved": True, "answered": sum(1 for item in merged.values() if item.get("answer", "").strip()), "monitoring_ended": ended}


def run_code(app: dict, question_id: str, code: str) -> dict:
    """The candidate's "Run sample tests" button (visible cases only)."""
    interview = db.interview_for_application(app["id"])
    if not interview or interview["status"] != "in_progress":
        raise ServiceError("No running interview.", 409)
    question = next((q for q in interview["questions"] if str(q.get("id")) == str(question_id)), None)
    coding = (question or {}).get("coding")
    if not isinstance(coding, dict):
        raise ServiceError("This question has no tests to run.")
    if len(code or "") > 20_000:
        raise ServiceError("The code is too long.")
    enforce_limit("code_run", f"app:{app['id']}")
    result = code_runner.run_samples(str(coding.get("problem_id")), str(coding.get("language") or "python"), code or "")
    # Keep the latest code too, as a free autosave.
    merged = {**(interview.get("answers") or {}), **_clean_answers({question_id: code}, interview["questions"])}
    db.save_interview_answers(interview["id"], merged, interview.get("integrity") or {})
    return result


def _code_results(questions: list[dict], answers: dict[str, dict]) -> dict[str, dict]:
    jobs: list[tuple[str, tuple[str, str, str]]] = []
    for question in questions:
        coding = question.get("coding")
        if not isinstance(coding, dict):
            continue
        code = str((answers.get(str(question["id"])) or {}).get("answer") or "")
        if code.strip() and code.strip() != str(coding.get("starter_code") or "").strip():
            jobs.append((str(question["id"]), (str(coding.get("problem_id")), str(coding.get("language") or "python"), code)))
    results = code_runner.grade_many([job for _, job in jobs])
    return {qid: result for (qid, _), result in zip(jobs, results)}


def complete(app: dict, answers: Any, integrity: Any) -> tuple[dict, Notice | None]:
    interview = db.interview_for_application(app["id"])
    if not interview:
        raise ServiceError("Start the interview first.", 409)
    if interview["status"] == "completed":
        return interview.get("report") or {}, None
    role = get_role(app["role_key"])
    questions = interview["questions"]
    merged = {**(interview.get("answers") or {}), **_clean_answers(answers, questions)}
    integrity_data: dict[str, Any] = {**_clean_integrity(integrity, interview.get("integrity")),
                                      **proctor.integrity_fields(app["id"], KIND)}
    report = evaluate_interview(
        list(merged.values()), questions,
        roles=(app["role_title"],), skills=tuple(role.skills) if role else (), interview_mode=_mode(),
        code_results=_code_results(questions, merged),
    )
    score = float(report.get("score") or 0)
    marks = pipeline.pass_marks(app["role_key"])
    reasons = review_reasons(report, pass_mark=marks["interview"], integrity=integrity_data,
                             require_ai=get_settings().interview_require_ai)
    report["review_reasons"] = reasons
    if not db.complete_interview(interview["id"], answers=merged, report=report, score=score, integrity=integrity_data):
        fresh = db.interview_for_application(app["id"]) or {}
        return fresh.get("report") or report, None
    proctor.finish(app["id"], KIND)
    decision = pipeline.decide_interview(score, app.get("source"), role_key=app["role_key"], review=bool(reasons))
    db.transition_stage(app["id"], (pipeline.INTERVIEW_IN_PROGRESS,), decision.next_stage, interview_score=decision.score)
    db.add_event(
        app["id"], "interview_scored", actor="system", from_stage=pipeline.INTERVIEW_IN_PROGRESS, to_stage=decision.next_stage,
        detail={"score": decision.score, "threshold": decision.threshold, "passed": decision.passed, "review": reasons,
                "evaluation": report.get("evaluation_mode"), **integrity_data},
    )
    if decision.next_stage == pipeline.INTERVIEW_REVIEW:
        _notify_hr(app, reasons)
    if decision.next_stage == pipeline.SELECTED and app.get("source") != "drive":
        from .onboarding import open_onboarding  # selection opens the prefilled onboarding form

        open_onboarding(app["id"])
    return report, Notice(kind=decision.email_kind, application_id=app["id"], score=decision.score, threshold=decision.threshold)


def finalize_if_monitoring_ended(app: dict) -> Notice | None:
    """An interview stopped by camera monitoring is scored on its saved answers."""
    if app["stage"] != pipeline.INTERVIEW_IN_PROGRESS or not proctor.enabled():
        return None
    record = proctor.state(app["id"], KIND)
    if record and record["status"] == "terminated":
        return complete(app, None, None)[1]
    return None


def _notify_hr(app: dict, reasons: list[str]) -> None:
    try:
        notifications.notify_hr(f"Interview to review: {app['full_name'] or app['email']}",
                                f"{app['role_title']} – {reasons[0] if reasons else 'needs review'}", f"/hr#/recruitment/{app['id']}")
    except Exception:  # notifications must never block scoring
        pass


def hr_review(application_id: int, *, clear: bool, actor: dict, note: str = "") -> dict:
    """HR's decision on an interview under review: clear it or reject it (emails the candidate)."""
    app = db.application(application_id)
    if not app:
        raise ServiceError("Application not found.", 404)
    if app["stage"] != pipeline.INTERVIEW_REVIEW:
        raise ServiceError(f"This candidate is '{pipeline.stage_view(app['stage'])['label']}', so there is no interview to review.", 409)
    score = float(app.get("interview_score") or 0)
    decision = pipeline.decide_after_review(score, app.get("source"), clear=clear, role_key=app["role_key"])
    if not db.transition_stage(application_id, (pipeline.INTERVIEW_REVIEW,), decision.next_stage):
        raise ServiceError("This interview was already reviewed.", 409)
    db.add_event(application_id, "interview_cleared" if clear else "interview_rejected_by_hr", actor=actor["user_id"],
                 from_stage=pipeline.INTERVIEW_REVIEW, to_stage=decision.next_stage, detail={"note": note[:500], "score": score})
    db.audit(actor["user_id"], "interview_review_cleared" if clear else "interview_review_rejected", "application", application_id,
             {"note": note[:500]})
    if decision.next_stage == pipeline.SELECTED and app.get("source") != "drive":
        from .onboarding import open_onboarding

        open_onboarding(application_id)
    fresh = db.application(application_id) or app
    notifications.send_stage_email(decision.email_kind, fresh, score=score, threshold=decision.threshold)
    return fresh


def candidate_summary(report: dict) -> dict:
    return {
        key: report.get(key)
        for key in ("score", "summary", "strengths", "improvements", "improvement_areas", "rubric", "answered", "question_count")
    }
