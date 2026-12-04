"""HR → Operations: leave approvals and setup, holidays, attendance, service desk, policies, announcements.

Payroll lives in the Admin portal (api/admin.py)."""
from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Body, Depends, HTTPException
from fastapi.responses import Response

from .. import auth, db, storage
from ..services import ServiceError, attendance, biometric, checkin, face, leave, policies, service_desk

router = APIRouter(prefix="/api/hr", tags=["hr-operations"])


# ---- leave -------------------------------------------------------------------------------

@router.get("/leave")
def leave_queue(status: str = "pending", account: dict = Depends(auth.require_hr)) -> dict:
    return {"requests": leave.list_requests(status=status if status != "all" else ""), "types": leave.leave_types(active_only=False)}


@router.post("/leave/{request_id}/decision")
def decide_leave(request_id: int, payload: Annotated[dict, Body()], account: dict = Depends(auth.require_hr)) -> dict:
    return {"request": leave.decide(request_id, approve=bool(payload.get("approve")), actor=account, note=str(payload.get("note") or ""))}


@router.put("/leave/types/{type_id}")
def update_leave_type(type_id: int, payload: Annotated[dict, Body()], account: dict = Depends(auth.require_hr)) -> dict:
    fields = {}
    for key in ("annual_quota", "min_notice_days", "max_consecutive_days"):
        if key in payload:
            try:
                fields[key] = max(0.0, float(payload[key]))
            except (TypeError, ValueError) as exc:
                raise ServiceError(f"{key.replace('_', ' ')} must be a number.") from exc
    for key in ("paid", "carry_forward", "allow_half_day", "allowed_in_probation", "active"):
        if key in payload:
            fields[key] = int(bool(payload[key]))
    if "description" in payload:
        fields["description"] = str(payload["description"])[:500]
    if not db.update("leave_types", type_id, fields):
        raise HTTPException(status_code=404, detail="Leave type not found.")
    db.audit(account["user_id"], "leave_type_updated", "leave_type", type_id, fields)
    return {"types": leave.leave_types(active_only=False)}


@router.get("/holidays")
def holidays(account: dict = Depends(auth.require_hr)) -> dict:
    return {"holidays": db.fetch_all("SELECT * FROM holidays ORDER BY holiday_date")}


@router.post("/holidays")
def add_holiday(payload: Annotated[dict, Body()], account: dict = Depends(auth.require_hr)) -> dict:
    from datetime import date

    try:
        day = date.fromisoformat(str(payload.get("date") or "")).isoformat()
    except ValueError as exc:
        raise ServiceError("Choose a valid date.") from exc
    name = str(payload.get("name") or "").strip()[:80]
    if not name:
        raise ServiceError("Give the holiday a name.")
    if db.fetch_one("SELECT id FROM holidays WHERE holiday_date = ?", (day,)):
        raise ServiceError("There is already a holiday on that date.", 409)
    db.insert("holidays", {"holiday_date": day, "name": name})
    db.audit(account["user_id"], "holiday_added", "holiday", day)
    return holidays(account)


@router.delete("/holidays/{holiday_id}")
def delete_holiday(holiday_id: int, account: dict = Depends(auth.require_hr)) -> dict:
    db.execute("DELETE FROM holidays WHERE id = ?", (holiday_id,))
    return holidays(account)


# ---- attendance --------------------------------------------------------------------------

@router.get("/attendance")
def attendance_day(day: str = "", account: dict = Depends(auth.require_hr)) -> dict:
    return attendance.day_overview(day or None)


# ---- check-in setup (face enrolments, fingerprint devices) and check-in photos ------------------

@router.get("/checkin-setup")
def checkin_setup(account: dict = Depends(auth.require_hr)) -> dict:
    return checkin.setup_overview()


@router.post("/checkin-setup/face/{employee_id}/review")
def face_review(employee_id: int, payload: Annotated[dict, Body()], account: dict = Depends(auth.require_hr)) -> dict:
    face.review(employee_id, approve=bool(payload.get("approve")), note=str(payload.get("note") or ""), actor=account["user_id"])
    return checkin.setup_overview()


@router.delete("/checkin-setup/face/{employee_id}")
def face_reset(employee_id: int, account: dict = Depends(auth.require_hr)) -> dict:
    face.reset(employee_id, actor=account["user_id"])
    return checkin.setup_overview()


@router.get("/checkin-setup/face/{employee_id}/photo/{index}")
def face_photo(employee_id: int, index: int, account: dict = Depends(auth.require_hr)) -> Response:
    return Response(face.enrol_photo(employee_id, index), media_type="image/jpeg", headers={"Cache-Control": "no-store"})


@router.delete("/checkin-setup/device/{device_id}")
def device_remove(device_id: int, account: dict = Depends(auth.require_hr)) -> dict:
    row = db.fetch_one("SELECT account_id FROM webauthn_credentials WHERE id = ?", (device_id,))
    if not row:
        raise ServiceError("Device not found.", 404)
    biometric.remove(row["account_id"], device_id, actor=account["user_id"])
    return checkin.setup_overview()


@router.get("/attendance-photo/{attendance_id}")
def attendance_photo(attendance_id: int, account: dict = Depends(auth.require_hr)) -> Response:
    return Response(checkin.selfie(attendance_id), media_type="image/jpeg", headers={"Cache-Control": "no-store"})


@router.get("/attendance/{employee_id}")
def attendance_month(employee_id: int, year: int, month: int, account: dict = Depends(auth.require_hr)) -> dict:
    emp = db.fetch_one("SELECT * FROM employees WHERE id = ?", (employee_id,))
    if not emp:
        raise HTTPException(status_code=404, detail="Employee not found.")
    return attendance.month_view(emp, year, month)


# ---- service desk ------------------------------------------------------------------------

@router.get("/requests")
def requests(status: str = "active", kind: str = "", desk: str = "", account: dict = Depends(auth.require_hr)) -> dict:
    return {"requests": service_desk.list_for(status=status if status != "all" else "", kind=kind, desk=desk),
            "kinds": service_desk.KINDS, "desks": list(service_desk.DESKS), "desk_counts": service_desk.desk_counts()}


@router.get("/requests/{request_id}")
def request_detail(request_id: int, account: dict = Depends(auth.require_hr)) -> dict:
    return {"request": service_desk.get(request_id)}


@router.post("/requests/{request_id}/resolve")
def resolve_request(request_id: int, payload: Annotated[dict, Body()], account: dict = Depends(auth.require_hr)) -> dict:
    return {"request": service_desk.resolve(request_id, status=str(payload.get("status") or ""), resolution=str(payload.get("resolution") or ""), actor=account)}


@router.post("/requests/{request_id}/comments")
def request_comment(request_id: int, payload: Annotated[dict, Body()], account: dict = Depends(auth.require_hr)) -> dict:
    return {"request": service_desk.comment(request_id, author=account["full_name"], author_role="hr", body=str(payload.get("body") or ""))}


@router.get("/requests/{request_id}/attachment")
def request_attachment(request_id: int, account: dict = Depends(auth.require_hr)) -> Response:
    request = service_desk.get(request_id)
    if not request.get("attachment_key"):
        raise HTTPException(status_code=404, detail="No attachment.")
    return Response(storage.get(request["attachment_key"]), media_type=storage.content_type(request["attachment_key"]))


# ---- policies ----------------------------------------------------------------------------

@router.get("/policies")
def policy_list(account: dict = Depends(auth.require_hr)) -> dict:
    return {"policies": policies.all_policies(), "acknowledgements": policies.ack_summary()}


@router.post("/policies")
def policy_create(payload: Annotated[dict, Body()], account: dict = Depends(auth.require_hr)) -> dict:
    return {"policy": policies.save(title=payload.get("title", ""), category=payload.get("category", ""), body=payload.get("body", ""), actor=account["user_id"])}


@router.put("/policies/{policy_id}")
def policy_update(policy_id: int, payload: Annotated[dict, Body()], account: dict = Depends(auth.require_hr)) -> dict:
    return {"policy": policies.save(title=payload.get("title", ""), category=payload.get("category", ""), body=payload.get("body", ""),
                                    actor=account["user_id"], policy_id=policy_id)}


@router.delete("/policies/{policy_id}")
def policy_delete(policy_id: int, account: dict = Depends(auth.require_hr)) -> dict:
    policies.delete(policy_id, account["user_id"])
    return {"ok": True}


# ---- announcements -----------------------------------------------------------------------

@router.get("/announcements")
def announcement_list(account: dict = Depends(auth.require_hr)) -> dict:
    from ..services import announcements

    return {"announcements": announcements.all_items(), "categories": announcements.CATEGORIES}


@router.post("/announcements")
def announcement_post(payload: Annotated[dict, Body()], account: dict = Depends(auth.require_hr)) -> dict:
    from ..services import announcements

    return {"announcement": announcements.post(payload, actor=account)}


@router.post("/announcements/{item_id}/pin")
def announcement_pin(item_id: int, payload: Annotated[dict, Body()], account: dict = Depends(auth.require_hr)) -> dict:
    from ..services import announcements

    announcements.set_pinned(item_id, bool(payload.get("pinned")), actor=account)
    return {"ok": True}


@router.delete("/announcements/{item_id}")
def announcement_delete(item_id: int, account: dict = Depends(auth.require_hr)) -> dict:
    from ..services import announcements

    announcements.delete(item_id, actor=account)
    return {"ok": True}


# ---- timesheets --------------------------------------------------------------------------

@router.get("/timesheets")
def timesheet_queue(status: str = "submitted", account: dict = Depends(auth.require_hr)) -> dict:
    from ..services import timesheets

    return {"timesheets": timesheets.queue(hr=True, status="" if status == "all" else status)}


@router.get("/timesheets/{sheet_id}")
def timesheet_detail(sheet_id: int, account: dict = Depends(auth.require_hr)) -> dict:
    from ..services import timesheets

    return {"timesheet": timesheets.detail(sheet_id)}


@router.post("/timesheets/{sheet_id}/decision")
def timesheet_decide(sheet_id: int, payload: Annotated[dict, Body()], account: dict = Depends(auth.require_hr)) -> dict:
    from ..services import timesheets

    return {"timesheet": timesheets.decide(sheet_id, bool(payload.get("approve")), str(payload.get("comment") or ""), actor=account)}
