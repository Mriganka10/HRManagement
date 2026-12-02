"""HR → Recruitment: pipeline board, candidate detail (scorecard, SWOT), HR decisions,
job openings, benchmarking, onboarding tracker, resume download, email log, and the resume
drive (upload / SharePoint sync → Initiate screening → Selected / Rejected → Operation Heads)."""
from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Body, Depends, File, HTTPException, UploadFile
from fastapi.responses import Response

from .. import auth, db, pipeline, roles, storage
from ..services import ServiceError, bulk_screening, calibration, evaluation, interview, onboarding, views

router = APIRouter(prefix="/api/hr/recruitment", tags=["hr-recruitment"])


@router.get("/overview")
def overview(role: str = "", account: dict = Depends(auth.require_hr)) -> dict:
    apps = db.all_applications(limit=2000)
    if role:
        apps = [app for app in apps if app["role_key"] == role]
    return {
        "applications": [views.hr_row(app) for app in apps],
        "stages": [pipeline.stage_view(key) for key in pipeline.STAGES],
        "roles": [{"key": r.key, "title": r.title} for r in roles.all_roles(include_closed=True)],
        "thresholds": pipeline.thresholds(),
    }


@router.get("/applications/{application_id}")
def detail(application_id: int, account: dict = Depends(auth.require_hr)) -> dict:
    app = db.application(application_id)
    if not app:
        raise HTTPException(status_code=404, detail="Application not found.")
    return {"application": views.hr_detail(app)}


@router.post("/applications/{application_id}/decision")
def decision(application_id: int, payload: Annotated[dict, Body()], account: dict = Depends(auth.require_hr)) -> dict:
    app = onboarding.hr_decide(application_id, select=bool(payload.get("select")), actor=account, note=str(payload.get("note") or ""))
    return {"application": views.hr_detail(app)}


@router.post("/applications/{application_id}/interview-review")
def interview_review(application_id: int, payload: Annotated[dict, Body()], account: dict = Depends(auth.require_hr)) -> dict:
    """HR clears or rejects an interview that is under review (the candidate is emailed)."""
    app = interview.hr_review(application_id, clear=bool(payload.get("clear")), actor=account, note=str(payload.get("note") or ""))
    return {"application": views.hr_detail(app)}


@router.get("/applications/{application_id}/resume")
def resume(application_id: int, account: dict = Depends(auth.require_hr)) -> Response:
    app = db.application(application_id)
    if not app or not app.get("resume_path"):
        raise HTTPException(status_code=404, detail="Resume not found.")
    try:
        data = storage.get(app["resume_path"])
    except (OSError, ValueError) as exc:
        raise HTTPException(status_code=404, detail="Resume not found.") from exc
    name = (app["resume_name"] or "resume").replace('"', "")
    return Response(data, media_type=storage.content_type(name), headers={"Content-Disposition": f'attachment; filename="{name}"'})


@router.get("/benchmark/{role_key}")
def benchmark(role_key: str, account: dict = Depends(auth.require_hr)) -> dict:
    return evaluation.benchmark(role_key)


@router.get("/onboarding")
def onboarding_tracker(account: dict = Depends(auth.require_hr)) -> dict:
    rows = db.fetch_all(
        """SELECT o.id, o.status, o.submitted_at, o.created_at, a.id AS application_id, a.full_name, a.email, a.role_title,
                  e.employee_code, e.date_of_joining, e.id AS employee_id
           FROM onboarding o JOIN applications a ON a.id = o.application_id LEFT JOIN employees e ON e.id = o.employee_id
           ORDER BY o.id DESC""")
    return {"onboarding": rows}


@router.get("/emails")
def email_log(account: dict = Depends(auth.require_hr)) -> dict:
    return {"emails": [e for e in db.emails(limit=300) if e["kind"] != "otp"]}


# ---- job openings ------------------------------------------------------------------------

@router.get("/openings")
def openings(account: dict = Depends(auth.require_hr)) -> dict:
    rows = []
    for role in roles.all_roles(include_closed=True):
        counts = db.fetch_one("SELECT COUNT(*) AS n, SUM(CASE WHEN stage = 'hired' THEN 1 ELSE 0 END) AS hired FROM applications WHERE role_key = ?", (role.key,))
        rows.append({**role.public(), "annual_ctc": role.annual_ctc, "applicants": int(counts["n"] or 0), "hired": int(counts["hired"] or 0)})
    return {"openings": rows}


def _opening_fields(payload: dict) -> dict:
    title = str(payload.get("title") or "").strip()
    skills = payload.get("skills") or []
    if isinstance(skills, str):
        skills = [s.strip() for s in skills.split(",")]
    skills = [s for s in (str(x).strip()[:60] for x in skills) if s][:20]
    if len(title) < 3 or not skills:
        raise ServiceError("A title and at least one required skill are needed.")
    try:
        min_years = max(0.0, float(payload.get("min_years") or 0))
        ctc = max(0.0, float(payload.get("annual_ctc") or 0))
        count = max(1, int(payload.get("openings") or 1))
    except (TypeError, ValueError) as exc:
        raise ServiceError("Experience, CTC and openings must be numbers.") from exc
    description = str(payload.get("description") or "").strip()
    if not description or "Required skills:" not in description:
        description = roles.compose_description(str(payload.get("summary") or description or f"Join our team as {title}."),
                                                str(payload.get("responsibilities") or ""), skills, min_years)
    return {"title": title, "department": str(payload.get("department") or "").strip(), "location": str(payload.get("location") or "").strip(),
            "employment_type": str(payload.get("employment_type") or "Full-time"), "experience": str(payload.get("experience") or f"{min_years:g}+ years"),
            "min_years": min_years, "skills": skills, "description": description[:6000], "openings": count, "annual_ctc": ctc}


@router.post("/openings")
def create_opening(payload: Annotated[dict, Body()], account: dict = Depends(auth.require_hr)) -> dict:
    fields = _opening_fields(payload)
    key = roles.slugify(fields["title"])
    if db.fetch_one("SELECT id FROM job_openings WHERE key = ?", (key,)):
        key = f"{key}-{db.utcnow().strftime('%m%d%H%M')}"
    stamp = db.now_iso()
    db.insert("job_openings", {**fields, "key": key, "status": "open", "created_at": stamp, "updated_at": stamp})
    db.audit(account["user_id"], "opening_created", "job_opening", key)
    return {"opening": roles.get_role(key).public()}  # type: ignore[union-attr]


@router.put("/openings/{key}")
def update_opening(key: str, payload: Annotated[dict, Body()], account: dict = Depends(auth.require_hr)) -> dict:
    role = roles.get_role(key)
    if not role:
        raise HTTPException(status_code=404, detail="Opening not found.")
    fields = _opening_fields({**role.public(), "annual_ctc": role.annual_ctc, **payload})
    if payload.get("status") in {"open", "closed"}:
        fields["status"] = payload["status"]
    db.update("job_openings", role.id, {**fields, "updated_at": db.now_iso()})
    db.audit(account["user_id"], "opening_updated", "job_opening", key)
    return {"opening": roles.get_role(key).public()}  # type: ignore[union-attr]


# ---- resume drive & bulk screening ------------------------------------------------------------

@router.get("/drive/{role_key}")
def drive_overview(role_key: str, account: dict = Depends(auth.require_hr)) -> dict:
    return bulk_screening.overview(role_key)


@router.post("/drive/{role_key}/upload")
async def drive_upload(role_key: str, files: list[UploadFile] = File(...), account: dict = Depends(auth.require_hr)) -> dict:
    if len(files) > 100:
        raise ServiceError("Upload up to 100 resumes at a time.")
    batch = [(f.filename or "resume", await f.read()) for f in files]
    result = bulk_screening.add_uploads(role_key, batch, actor=account["user_id"])
    return {**result, "drive": bulk_screening.overview(role_key)}


@router.post("/drive/{role_key}/sync")
def drive_sync(role_key: str, account: dict = Depends(auth.require_hr)) -> dict:
    result = bulk_screening.sync_sharepoint(role_key, actor=account["user_id"])
    return {**result, "drive": bulk_screening.overview(role_key)}


@router.post("/drive/{role_key}/screen")
def drive_screen(role_key: str, background: BackgroundTasks, account: dict = Depends(auth.require_hr)) -> dict:
    """Initiate screening: queue new resumes; they are screened after this response returns."""
    result = bulk_screening.initiate(role_key, actor=account["user_id"])
    background.add_task(bulk_screening.process_queue, role_key)
    return {**result, "drive": bulk_screening.overview(role_key)}


@router.patch("/drive/files/{file_id}")
def drive_set_contact(file_id: int, payload: Annotated[dict, Body()], account: dict = Depends(auth.require_hr)) -> dict:
    return {"file": bulk_screening.set_contact(file_id, email=str(payload.get("email") or ""), full_name=str(payload.get("full_name") or ""))}


@router.delete("/drive/files/{file_id}")
def drive_remove(file_id: int, account: dict = Depends(auth.require_hr)) -> dict:
    bulk_screening.remove(file_id, actor=account["user_id"])
    return {"ok": True}


@router.get("/drive/files/{file_id}/resume")
def drive_resume(file_id: int, account: dict = Depends(auth.require_hr)) -> Response:
    name, data = bulk_screening.resume_file(file_id)
    return Response(data, media_type=storage.content_type(name), headers={"Content-Disposition": f'inline; filename="{name}"',
                                                                         "Cache-Control": "private, no-store"})


@router.post("/drive/{role_key}/send-to-operations")
def drive_send_to_operations(role_key: str, payload: Annotated[dict, Body()], account: dict = Depends(auth.require_hr)) -> dict:
    result = bulk_screening.send_to_operations(role_key, list(payload.get("application_ids") or []), str(payload.get("emails") or ""),
                                               note=str(payload.get("note") or ""), actor=account)
    return {**result, "drive": bulk_screening.overview(role_key)}


# ---- calibration of pass marks (past applicants with known outcomes) -----------------------

@router.get("/calibration/{role_key}")
def calibration_overview(role_key: str, account: dict = Depends(auth.require_hr)) -> dict:
    return calibration.overview(role_key)


@router.post("/calibration/{role_key}/upload")
def calibration_upload(role_key: str, files: list[UploadFile] = File(...), account: dict = Depends(auth.require_hr)) -> dict:
    # A plain (threaded) route: scoring scanned resumes with OCR can take a few seconds each.
    batch = [(f.filename or "resume", f.file.read()) for f in files]
    result = calibration.add_samples(role_key, batch, actor=account["user_id"])
    return {**result, "calibration": calibration.overview(role_key)}


@router.patch("/calibration/samples/{sample_id}")
def calibration_label(sample_id: int, payload: Annotated[dict, Body()], account: dict = Depends(auth.require_hr)) -> dict:
    return {"sample": calibration.public_sample(calibration.set_outcome(sample_id, str(payload.get("outcome") or "")))}


@router.delete("/calibration/samples/{sample_id}")
def calibration_remove(sample_id: int, account: dict = Depends(auth.require_hr)) -> dict:
    calibration.remove(sample_id)
    return {"ok": True}


@router.post("/calibration/{role_key}/rescore")
def calibration_rescore(role_key: str, account: dict = Depends(auth.require_hr)) -> dict:
    return {"rescored": calibration.rescore(role_key), "calibration": calibration.overview(role_key)}


@router.post("/calibration/{role_key}/pass-mark")
def calibration_apply(role_key: str, payload: Annotated[dict, Body()], account: dict = Depends(auth.require_hr_admin)) -> dict:
    """Apply a pass mark for this opening (scope "opening") or for all openings (scope "all"). HR admins only."""
    scope_key = "" if payload.get("scope") == "all" else role_key
    stage = str(payload.get("stage") or "")
    if payload.get("reset"):
        calibration.reset_pass_mark(stage, role_key=scope_key, actor=account)
    else:
        try:
            value = float(payload.get("value"))
        except (TypeError, ValueError) as exc:
            raise ServiceError("Enter a number for the pass mark.") from exc
        calibration.apply_pass_mark(stage, value, role_key=scope_key, actor=account,
                                    detail={"from": "calibration", "opening": role_key})
    return {"calibration": calibration.overview(role_key)}
