"""Attendance: web check-in/check-out, monthly calendar, HR day view, corrections, unplanned leave.

Times are recorded in the company time zone (HRM_TIMEZONE, default Asia/Kolkata).
A check-in later than HRM_OFFICE_START_TIME + HRM_LATE_GRACE_MINUTES is marked ``late``.
Corrections are raised as service requests (kind ``attendance_correction``); when HR
resolves one as approved, ``apply_correction`` writes the corrected record.

Day categories shown to people:
- **Planned Leave**  approved paid leave (applied for and approved).
- **Unplanned Leave** a past working day with no check-in and no approved leave. It is
  deducted from Casual Leave, then Earned Leave (``settle_unplanned`` records it once).
- **LWP** (leave without pay) an unplanned day when both balances are used up, or approved
  Leave Without Pay. LWP days are cut from salary in payroll.
An approved attendance correction, or leave approved later for that day, removes the
unplanned record and gives the balance back.
"""
from __future__ import annotations

import calendar
from datetime import date, datetime, timedelta

from .. import db
from ..settings import company_tz, get_settings
from . import ServiceError


def now_local() -> datetime:
    return datetime.now(company_tz())


def _late_cutoff(day: date) -> datetime:
    cfg = get_settings()
    hour, minute = (int(x) for x in cfg.office_start_time.split(":"))
    return datetime(day.year, day.month, day.day, hour, minute, tzinfo=company_tz(cfg.timezone)) + timedelta(minutes=cfg.late_grace_minutes)


def today_record(employee_id: int) -> dict | None:
    return db.fetch_one("SELECT * FROM attendance WHERE employee_id = ? AND work_date = ?", (employee_id, now_local().date().isoformat()))


def can_check_in(employee: dict) -> dict | None:
    """Raise if the employee cannot check in now; returns today's record (if any)."""
    now = now_local()
    if now.weekday() >= get_settings().work_week_days:
        raise ServiceError("Today is not a working day.")
    record = today_record(employee["id"])
    if record and record.get("check_in"):
        raise ServiceError(f"You already checked in at {record['check_in'][11:16]}.")
    if record and record["status"] == "on_leave":
        raise ServiceError("You are on approved leave today.")
    return record


def clean_location(raw: dict | None) -> dict:
    """Location at the moment of check-in: GPS (latitude, longitude, accuracy) or a typed place.

    Only this one reading is stored; nothing is tracked afterwards.
    """
    raw = raw or {}

    def number(key: str, low: float, high: float) -> float | None:
        value = raw.get(key)
        if value in (None, ""):
            return None
        try:
            number_value = float(value)
        except (TypeError, ValueError):
            raise ServiceError("The location from your device could not be read.") from None
        if not low <= number_value <= high:
            raise ServiceError("The location from your device could not be read.")
        return number_value

    lat, lon = number("latitude", -90, 90), number("longitude", -180, 180)
    accuracy = number("accuracy", 0, 1_000_000)
    place = str(raw.get("place") or "").strip()[:200]
    if (lat is None) != (lon is None):
        raise ServiceError("The location from your device could not be read.")
    if lat is None and get_settings().checkin_require_location and len(place) < 3:
        raise ServiceError("Your location is needed to check in. Allow location access, or type where you are working from.", 422)
    return {"check_in_lat": lat, "check_in_lon": lon, "check_in_accuracy": accuracy, "check_in_place": place}


def check_in(employee: dict, *, method: str = "web", evidence: dict | None = None) -> dict:
    """Record today's check-in. ``evidence``: location fields, photo key, face score, device, IP."""
    record = can_check_in(employee)
    now = now_local()
    status = "late" if now > _late_cutoff(now.date()) else "present"
    fields = {"check_in": now.isoformat(timespec="seconds"), "status": status, "source": "web", "check_in_method": method,
              **{k: v for k, v in (evidence or {}).items() if k.startswith("check_in_")}}
    if record:
        db.update("attendance", record["id"], fields)
    else:
        db.insert("attendance", {"employee_id": employee["id"], "work_date": now.date().isoformat(), **fields})
    return today_record(employee["id"])  # type: ignore[return-value]


def check_out(employee: dict) -> dict:
    record = today_record(employee["id"])
    if not record or not record.get("check_in"):
        raise ServiceError("Check in first.")
    if record.get("check_out"):
        raise ServiceError(f"You already checked out at {record['check_out'][11:16]}.")
    now = now_local()
    hours = (now - datetime.fromisoformat(record["check_in"])).total_seconds() / 3600
    fields = {"check_out": now.isoformat(timespec="seconds")}
    if hours < 4:
        fields["status"] = "half_day"
    db.update("attendance", record["id"], fields)
    return today_record(employee["id"])  # type: ignore[return-value]


# Balances unplanned days are taken from, in order. Anything left over is LWP.
UNPLANNED_FROM_CODES = ("CL", "EL")


def tracking_start(employee: dict) -> date:
    """First day a missed check-in can count: joining, portal account creation, HRM_UNPLANNED_LEAVE_FROM."""
    start = date.fromisoformat(employee["date_of_joining"])
    if employee.get("account_id"):
        account = db.fetch_one("SELECT created_at FROM accounts WHERE id = ?", (employee["account_id"],))
        if account and account.get("created_at"):
            start = max(start, date.fromisoformat(str(account["created_at"])[:10]))
    configured = get_settings().unplanned_leave_from
    if configured:
        try:
            start = max(start, date.fromisoformat(configured))
        except ValueError:
            pass
    return start


def settle_unplanned(employee: dict, until: date | None = None) -> int:
    """Record every past missed working day once: Casual → Earned → LWP. Returns days added.

    Idempotent and cheap; called before balances, the calendar and payroll are read.
    """
    from .leave import balances_raw, holiday_set

    if not employee or employee.get("status") == "exited":
        return 0
    yesterday = now_local().date() - timedelta(days=1)
    until = min(until or yesterday, yesterday)
    if employee.get("exit_date"):
        try:
            until = min(until, date.fromisoformat(employee["exit_date"]))
        except ValueError:
            pass
    start = tracking_start(employee)
    if until < start:
        return 0
    lo, hi = start.isoformat(), until.isoformat()
    marked = {row["work_date"] for row in db.fetch_all(
        "SELECT work_date FROM attendance WHERE employee_id = ? AND work_date BETWEEN ? AND ?", (employee["id"], lo, hi))}
    settled = {row["work_date"] for row in db.fetch_all(
        "SELECT work_date FROM unplanned_leave WHERE employee_id = ? AND work_date BETWEEN ? AND ?", (employee["id"], lo, hi))}
    on_leave = _approved_leave_days(employee["id"], lo, hi)
    holidays = holiday_set(start, until)
    week = get_settings().work_week_days
    missed = []
    current = start
    while current <= until:
        key = current.isoformat()
        if (current.weekday() < week and key not in holidays and key not in marked and key not in settled and key not in on_leave):
            missed.append(current)
        current += timedelta(days=1)
    added = 0
    cache: dict[int, dict[str, float]] = {}
    for day in missed:
        year = day.year
        if year not in cache:
            cache[year] = {b["code"]: b["available"] for b in balances_raw(employee, year)}
        available = cache[year]
        code = next((c for c in UNPLANNED_FROM_CODES if available.get(c, 0) >= 1), None)
        leave_type = db.fetch_one("SELECT id FROM leave_types WHERE code = ?", (code,)) if code else None
        try:
            db.insert("unplanned_leave", {"employee_id": employee["id"], "work_date": day.isoformat(),
                                          "leave_type_id": leave_type["id"] if leave_type else None, "days": 1, "created_at": db.now_iso()})
        except Exception:  # another request settled the same day first
            continue
        if code:
            available[code] -= 1
        added += 1
    return added


def release_unplanned(employee_id: int, start: str, end: str | None = None) -> None:
    """Give a settled day back (attendance corrected, or leave approved for it)."""
    db.execute("DELETE FROM unplanned_leave WHERE employee_id = ? AND work_date BETWEEN ? AND ?", (employee_id, start, end or start))


def _approved_leave_days(employee_id: int, lo: str, hi: str) -> dict[str, dict]:
    """Working days covered by approved leave in [lo, hi] → {date: {paid, name, code}}."""
    out: dict[str, dict] = {}
    for row in db.fetch_all(
            """SELECT lr.start_date, lr.end_date, lt.paid, lt.name, lt.code FROM leave_requests lr
               JOIN leave_types lt ON lt.id = lr.leave_type_id
               WHERE lr.employee_id = ? AND lr.status = 'approved' AND lr.start_date <= ? AND lr.end_date >= ?""",
            (employee_id, hi, lo)):
        current = max(date.fromisoformat(row["start_date"]), date.fromisoformat(lo))
        end = min(date.fromisoformat(row["end_date"]), date.fromisoformat(hi))
        while current <= end:
            out[current.isoformat()] = {"paid": bool(row["paid"]), "name": row["name"], "code": row["code"]}
            current += timedelta(days=1)
    return out


def unpaid_unplanned_days(employee_id: int, first: str, last: str) -> float:
    row = db.fetch_one("SELECT COALESCE(SUM(days), 0) AS total FROM unplanned_leave WHERE employee_id = ? AND leave_type_id IS NULL "
                       "AND work_date BETWEEN ? AND ?", (employee_id, first, last))
    return float(row["total"]) if row else 0.0


def month_view(employee: dict, year: int, month: int) -> dict:
    from .leave import holiday_set

    first, last = date(year, month, 1), date(year, month, calendar.monthrange(year, month)[1])
    rows = {row["work_date"]: row for row in db.fetch_all(
        "SELECT * FROM attendance WHERE employee_id = ? AND work_date BETWEEN ? AND ?", (employee["id"], first.isoformat(), last.isoformat()))}
    holidays = {row["holiday_date"]: row["name"] for row in db.fetch_all(
        "SELECT * FROM holidays WHERE holiday_date BETWEEN ? AND ?", (first.isoformat(), last.isoformat()))}
    _ = holiday_set  # same working-day rules as leave
    settle_unplanned(employee, until=last)
    leave_days = _approved_leave_days(employee["id"], first.isoformat(), last.isoformat())
    unplanned = {row["work_date"]: row for row in db.fetch_all(
        """SELECT ul.work_date, ul.leave_type_id, lt.name AS leave_name FROM unplanned_leave ul
           LEFT JOIN leave_types lt ON lt.id = ul.leave_type_id
           WHERE ul.employee_id = ? AND ul.work_date BETWEEN ? AND ?""", (employee["id"], first.isoformat(), last.isoformat()))}
    joined = employee["date_of_joining"]
    today = now_local().date()
    week = get_settings().work_week_days
    days = []
    summary = {"present": 0, "late": 0, "half_day": 0, "planned_leave": 0, "unplanned_leave": 0, "lwp": 0, "holiday": len(holidays)}
    for day in range(1, last.day + 1):
        current = date(year, month, day)
        key = current.isoformat()
        record = rows.get(key)
        note = (record or {}).get("note", "")
        if key in holidays:
            status = "holiday"
        elif current.weekday() >= week:
            status = "weekend"
        elif record and record["status"] == "on_leave":
            paid = leave_days.get(key, {}).get("paid", True)
            status = "planned_leave" if paid else "lwp"
        elif record:
            status = record["status"]
        elif key in unplanned:
            status = "unplanned_leave" if unplanned[key]["leave_type_id"] else "lwp"
            note = unplanned[key]["leave_name"] or "Leave without pay"
        elif key < joined or current >= today:
            status = "upcoming" if current >= today else "not_joined"
        else:
            status = "not_recorded"  # before attendance was tracked for this person
        if status in summary and status != "holiday":
            summary[status] += 1
        hours = None
        if record and record.get("check_in") and record.get("check_out"):
            hours = round((datetime.fromisoformat(record["check_out"]) - datetime.fromisoformat(record["check_in"])).total_seconds() / 3600, 1)
        days.append({"date": key, "weekday": current.strftime("%a"), "status": status, "holiday": holidays.get(key, ""),
                     "check_in": (record or {}).get("check_in"), "check_out": (record or {}).get("check_out"), "hours": hours,
                     "note": note})
    # Older keys kept for anything still reading them.
    summary["on_leave"] = summary["planned_leave"]
    summary["absent"] = summary["unplanned_leave"] + sum(1 for d in days if d["status"] == "lwp" and d["note"] == "Leave without pay")
    return {"year": year, "month": month, "days": days, "summary": summary}


def day_overview(day: str | None = None) -> dict:
    day = day or now_local().date().isoformat()
    employees = db.fetch_all("SELECT id, employee_code, full_name, department, designation, date_of_joining, account_id, status, exit_date "
                             "FROM employees WHERE status != 'exited' AND date_of_joining <= ? ORDER BY full_name", (day,))
    if day < now_local().date().isoformat():  # a past day: record missed days before showing it
        for employee in employees:
            settle_unplanned(employee, until=date.fromisoformat(day))
    records = {row["employee_id"]: row for row in db.fetch_all("SELECT * FROM attendance WHERE work_date = ?", (day,))}
    rows, counts = [], {"present": 0, "late": 0, "half_day": 0, "planned_leave": 0, "unplanned_leave": 0, "lwp": 0, "not_marked": 0}
    leave_paid = {row["employee_id"]: bool(row["paid"]) for row in db.fetch_all(
        """SELECT lr.employee_id, lt.paid FROM leave_requests lr JOIN leave_types lt ON lt.id = lr.leave_type_id
           WHERE lr.status = 'approved' AND lr.start_date <= ? AND lr.end_date >= ?""", (day, day))}
    unplanned = {row["employee_id"]: row["leave_type_id"] for row in db.fetch_all(
        "SELECT employee_id, leave_type_id FROM unplanned_leave WHERE work_date = ?", (day,))}
    for employee in employees:
        record = records.get(employee["id"])
        status = record["status"] if record else "not_marked"
        if status == "on_leave":
            status = "planned_leave" if leave_paid.get(employee["id"], True) else "lwp"
        elif not record and employee["id"] in unplanned:
            status = "unplanned_leave" if unplanned[employee["id"]] else "lwp"
        counts[status] = counts.get(status, 0) + 1
        rec = record or {}
        rows.append({**employee, "status": status, "check_in": rec.get("check_in"), "check_out": rec.get("check_out"),
                     "attendance_id": rec.get("id"), "method": "correction" if rec.get("source") == "correction" else rec.get("check_in_method") or ("web" if rec.get("check_in") else ""),
                     "latitude": rec.get("check_in_lat"), "longitude": rec.get("check_in_lon"), "accuracy": rec.get("check_in_accuracy"),
                     "place": rec.get("check_in_place") or "", "has_photo": bool(rec.get("check_in_photo_key")),
                     "face_score": rec.get("check_in_score"), "device": rec.get("check_in_device") or ""})
    counts["on_leave"] = counts["planned_leave"]  # older key
    return {"date": day, "counts": counts, "rows": rows}


def apply_correction(employee_id: int, payload: dict, *, actor: str) -> None:
    """Write the corrected attendance for an approved correction request."""
    work_date = str(payload.get("date") or "")
    try:
        day = date.fromisoformat(work_date)
    except ValueError as exc:
        raise ServiceError("The correction has an invalid date.") from exc
    tz = company_tz()

    def at(value: str) -> str | None:
        if not value:
            return None
        hour, minute = (int(x) for x in value.split(":")[:2])
        return datetime(day.year, day.month, day.day, hour, minute, tzinfo=tz).isoformat(timespec="seconds")

    fields = {"check_in": at(payload.get("check_in", "")), "check_out": at(payload.get("check_out", "")),
              "status": "present", "source": "correction", "note": f"Corrected by {actor}"}
    release_unplanned(employee_id, day.isoformat())  # the day was worked after all: balance back
    existing = db.fetch_one("SELECT id FROM attendance WHERE employee_id = ? AND work_date = ?", (employee_id, day.isoformat()))
    if existing:
        db.update("attendance", existing["id"], fields)
    else:
        db.insert("attendance", {"employee_id": employee_id, "work_date": day.isoformat(), **fields})
