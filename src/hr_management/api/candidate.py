"""Careers portal API (candidates): open roles, applications, mock test, interview, onboarding."""
from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Body, Depends, File, Form, HTTPException, UploadFile

from .. import auth, db, notifications, pipeline
from ..roles import all_roles
from ..services import Notice, ServiceError, assessment, interview, onboarding, proctor, screening, views

router = APIRouter(prefix="/api", tags=["careers"])


def queue_email(background: BackgroundTasks, notice: Notice | None) -> None:
    """Emails go out after the response, so a slow mail server never delays the candidate."""
    if notice is None:
        return
    app = db.application(notice.application_id)
    if app:
        background.add_task(notifications.send_stage_email, notice.kind, app,
                            score=notice.score, threshold=notice.threshold, next_threshold=notice.next_threshold)


def owned_application(application_id: int, email: str) -> dict:
    app = db.application(application_id, email)
    if not app:
        raise HTTPException(status_code=404, detail="Application not found.")
    return app


@router.get("/roles")
def roles(email: str = Depends(auth.require_candidate)) -> dict:
    applied = {app["role_key"] for app in db.applications_for_user(email)}
    return {"roles": [{**role.public(), "applied": role.key in applied, "pass_marks": pipeline.thresholds(role.key)} for role in all_roles()],
            "thresholds": pipeline.thresholds(), "proctoring": proctor.enabled()}


@router.get("/applications")
def my_applications(background: BackgroundTasks, email: str = Depends(auth.require_candidate)) -> dict:
    for app in db.applications_for_user(email):
        queue_email(background, assessment.finalize_if_expired(app))
        queue_email(background, interview.finalize_if_monitoring_ended(app))
    return {"applications": [views.candidate_application(app) for app in db.applications_for_user(email)]}


@router.post("/applications")
async def apply(
    background: BackgroundTasks,
    role_key: Annotated[str, Form()],
    full_name: Annotated[str, Form()],
    experience_years: Annotated[float, Form()] = 0,
    phone: Annotated[str, Form()] = "",
    resume: UploadFile = File(...),
    email: str = Depends(auth.require_candidate),
) -> dict:
    content = await resume.read()
    app, notice = screening.submit_application(email=email, role_key=role_key, full_name=full_name, phone=phone,
                                               experience_years=experience_years, filename=resume.filename or "", content=content)
    queue_email(background, notice)
    return {"application": views.candidate_application(app)}


@router.get("/applications/{application_id}")
def application_detail(application_id: int, background: BackgroundTasks, email: str = Depends(auth.require_candidate)) -> dict:
    queue_email(background, assessment.finalize_if_expired(owned_application(application_id, email)))
    return {"application": views.candidate_application(owned_application(application_id, email))}


# ---- mock test ---------------------------------------------------------------------------

@router.post("/applications/{application_id}/test/start")
def test_start(application_id: int, background: BackgroundTasks, payload: Annotated[dict | None, Body()] = None,
               email: str = Depends(auth.require_candidate)) -> dict:
    app = owned_application(application_id, email)
    expired = assessment.finalize_if_expired(app)
    if expired:
        queue_email(background, expired)
        raise HTTPException(status_code=409, detail="Time is up for this test. Your autosaved answers were submitted.")
    return {"test": assessment.start_test(app, proctor_ready=bool((payload or {}).get("proctor_ready")))}


@router.post("/applications/{application_id}/test/autosave")
def test_autosave(application_id: int, payload: Annotated[dict, Body()], background: BackgroundTasks,
                  email: str = Depends(auth.require_candidate)) -> dict:
    result, notice = assessment.autosave(owned_application(application_id, email), payload.get("answers"), payload.get("integrity"))
    queue_email(background, notice)
    return result


@router.post("/applications/{application_id}/test/submit")
def test_submit(application_id: int, payload: Annotated[dict, Body()], background: BackgroundTasks,
                email: str = Depends(auth.require_candidate)) -> dict:
    _, notice = assessment.submit(owned_application(application_id, email), payload.get("answers"), payload.get("integrity"))
    queue_email(background, notice)
    return {"application": views.candidate_application(owned_application(application_id, email))}


# ---- interview ---------------------------------------------------------------------------

@router.post("/applications/{application_id}/interview/start")
def interview_start(application_id: int, payload: Annotated[dict | None, Body()] = None,
                    email: str = Depends(auth.require_candidate)) -> dict:
    return {"interview": interview.start(owned_application(application_id, email),
                                         proctor_ready=bool((payload or {}).get("proctor_ready")))}


@router.post("/applications/{application_id}/interview/autosave")
def interview_autosave(application_id: int, payload: Annotated[dict, Body()], email: str = Depends(auth.require_candidate)) -> dict:
    return interview.autosave(owned_application(application_id, email), payload.get("answers"), payload.get("integrity"))


@router.post("/applications/{application_id}/interview/run")
def interview_run_code(application_id: int, payload: Annotated[dict, Body()], email: str = Depends(auth.require_candidate)) -> dict:
    """Run a coding answer against the sample tests (the hidden tests run on submit)."""
    return {"result": interview.run_code(owned_application(application_id, email), str(payload.get("question_id") or ""),
                                         str(payload.get("code") or ""))}


# ---- camera monitoring (mock test and interview) -------------------------------------------

def _monitored(app: dict, kind: str) -> None:
    stage = app["stage"]
    if kind == "mock_test" and stage != pipeline.TEST_IN_PROGRESS or kind == "mock_interview" and stage != pipeline.INTERVIEW_IN_PROGRESS:
        raise HTTPException(status_code=409, detail="This assessment is not running.")


@router.post("/applications/{application_id}/proctor/heartbeat")
def proctor_heartbeat(application_id: int, payload: Annotated[dict, Body()], email: str = Depends(auth.require_candidate)) -> dict:
    app = owned_application(application_id, email)
    kind = str(payload.get("kind") or "")
    _monitored(app, kind)
    result = proctor.heartbeat(app["id"], kind)
    if result is None:
        raise HTTPException(status_code=409, detail="Monitoring was not started for this assessment.")
    return result


@router.post("/applications/{application_id}/proctor/event")
def proctor_event(application_id: int, payload: Annotated[dict, Body()], email: str = Depends(auth.require_candidate)) -> dict:
    from ..engines.guardrails import enforce as enforce_limit

    app = owned_application(application_id, email)
    kind = str(payload.get("kind") or "")
    _monitored(app, kind)
    enforce_limit("proctor_event", f"app:{app['id']}")
    confidence = payload.get("confidence")
    try:
        result = proctor.report(app["id"], kind, event_id=str(payload.get("event_id") or ""), signal=str(payload.get("signal") or ""),
                                confidence=float(confidence) if isinstance(confidence, (int, float)) else None)
    except ServiceError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if result is None:
        raise HTTPException(status_code=409, detail="Monitoring was not started for this assessment.")
    return result


@router.post("/applications/{application_id}/interview/complete")
def interview_complete(application_id: int, payload: Annotated[dict, Body()], background: BackgroundTasks,
                       email: str = Depends(auth.require_candidate)) -> dict:
    _, notice = interview.complete(owned_application(application_id, email), payload.get("answers"), payload.get("integrity"))
    queue_email(background, notice)
    return {"application": views.candidate_application(owned_application(application_id, email))}


# ---- onboarding --------------------------------------------------------------------------

@router.get("/applications/{application_id}/onboarding")
def onboarding_form(application_id: int, email: str = Depends(auth.require_candidate)) -> dict:
    return onboarding.form_for_candidate(owned_application(application_id, email))


@router.post("/applications/{application_id}/onboarding/save")
def onboarding_save(application_id: int, payload: Annotated[dict, Body()], email: str = Depends(auth.require_candidate)) -> dict:
    return onboarding.save_draft(owned_application(application_id, email), payload.get("form") or {})


@router.post("/applications/{application_id}/onboarding/submit")
def onboarding_submit(application_id: int, payload: Annotated[dict, Body()], email: str = Depends(auth.require_candidate)) -> dict:
    result = onboarding.submit(owned_application(application_id, email), payload.get("form") or {}, confirmed=bool(payload.get("confirmed")))
    return {**result, "application": views.candidate_application(owned_application(application_id, email))}
