"""Employee check-in: by face (camera) or by fingerprint (the device's sensor).

Both ways record the time and the location *at that moment only* — GPS from the browser, or a
typed location when GPS is not available (for example a desktop without location, or someone
working from home who prefers to type it). Nothing is tracked after check-in.

``HRM_CHECKIN_METHODS`` chooses the ways offered (default ``face,biometric``; add ``button`` to
keep the old one-click check-in, e.g. for a kiosk-less office during roll-out).
"""
from __future__ import annotations

from .. import db, storage
from ..engines.guardrails import enforce as enforce_limit
from ..settings import get_settings
from . import ServiceError, attendance, biometric, face


def options(employee: dict, account: dict) -> dict:
    cfg = get_settings()
    today = attendance.today_record(employee["id"])
    face_status = face.status() if "face" in cfg.checkin_methods else {"available": False, "reason": ""}
    return {
        "methods": list(cfg.checkin_methods),
        "location_required": cfg.checkin_require_location,
        "liveness": cfg.face_liveness,
        "face": {**face_status, "profile": face.public_profile(employee["id"]), "photos": face.ENROL_PHOTOS},
        "biometric": {"available": biometric.available(), "devices": biometric.devices(account["id"])},
        "today": today,
        "working_day": attendance.now_local().weekday() < cfg.work_week_days,
    }


def _require(method: str) -> None:
    if method not in get_settings().checkin_methods:
        raise ServiceError("This way of checking in is turned off. Use one of the options shown.", 403)


def _evidence(location: dict | None, ip: str) -> dict:
    return {**attendance.clean_location(location), "check_in_ip": (ip or "")[:64]}


def by_button(employee: dict, location: dict | None, ip: str) -> dict:
    _require("button")
    attendance.can_check_in(employee)
    return attendance.check_in(employee, method="web", evidence=_evidence(location, ip))


def by_face(employee: dict, straight: bytes, turned: bytes | None, location: dict | None, ip: str) -> dict:
    _require("face")
    attendance.can_check_in(employee)
    evidence = _evidence(location, ip)       # check the location before the (slower) face match
    enforce_limit("checkin_attempt", f"emp:{employee['id']}")
    result = face.verify(employee, straight, turned)
    day = attendance.now_local().date().isoformat()
    evidence["check_in_photo_key"] = storage.put(storage.new_key(f"checkins/{day}/{employee['id']}", "selfie.jpg"), straight, "image/jpeg")
    evidence["check_in_score"] = result["score"]
    return attendance.check_in(employee, method="face", evidence=evidence)


def biometric_options(employee: dict, account: dict, origin: str) -> dict:
    _require("biometric")
    attendance.can_check_in(employee)
    return biometric.authentication_options(account, origin)


def by_biometric(employee: dict, account: dict, credential: dict, location: dict | None, origin: str, ip: str) -> dict:
    _require("biometric")
    attendance.can_check_in(employee)
    evidence = _evidence(location, ip)
    enforce_limit("checkin_attempt", f"emp:{employee['id']}")
    device = biometric.verify(account, credential, origin)
    evidence["check_in_device"] = device["label"]
    return attendance.check_in(employee, method="biometric", evidence=evidence)


def selfie(attendance_id: int) -> bytes:
    row = db.fetch_one("SELECT check_in_photo_key FROM attendance WHERE id = ?", (attendance_id,))
    if not row or not row.get("check_in_photo_key"):
        raise ServiceError("No check-in photo.", 404)
    return storage.get(row["check_in_photo_key"])


def setup_overview() -> dict:
    """HR: who has set up face / fingerprint check-in."""
    people = db.fetch_all("SELECT id, employee_code, full_name, department, account_id FROM employees WHERE status != 'exited' ORDER BY full_name")
    faces = {r["employee_id"]: r for r in db.fetch_all("SELECT employee_id, status, note, created_at, reviewed_at FROM face_profiles")}
    devices: dict[int, list] = {}
    for row in db.fetch_all("SELECT id, account_id, label, created_at, last_used_at FROM webauthn_credentials ORDER BY id"):
        devices.setdefault(row["account_id"], []).append(row)
    rows = []
    for p in people:
        f = faces.get(p["id"])
        rows.append({**p, "face": f["status"] if f else "none", "face_note": (f or {}).get("note") or "",
                     "face_updated": (f or {}).get("reviewed_at") or (f or {}).get("created_at"),
                     "devices": devices.get(p["account_id"], []) if p.get("account_id") else []})
    pending = sum(1 for r in rows if r["face"] == "pending")
    cfg = get_settings()
    return {"rows": rows, "pending": pending, "methods": list(cfg.checkin_methods), "face": face.status(),
            "approval": cfg.face_enroll_approval}
