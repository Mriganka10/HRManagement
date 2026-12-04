"""Weekly timesheets.

An employee fills one sheet per week (Monday to Sunday): rows of project + task with hours
per day. Submitting sends it to their reporting manager (or HR when there is none). The
approver approves or sends it back with a comment; a sheet sent back can be edited and
submitted again. Attendance hours for the same days are shown next to it as a reference.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta

from .. import db, notifications
from . import ServiceError

MAX_ROWS = 20
MAX_DAY_HOURS = 24.0


def week_start(value: str | date | None = None) -> date:
    """Monday of the week containing ``value`` (today when empty)."""
    if isinstance(value, date):
        day = value
    else:
        try:
            day = date.fromisoformat(str(value)) if value else date.today()
        except ValueError as exc:
            raise ServiceError("Choose a valid week.") from exc
    return day - timedelta(days=day.weekday())


def _clean_entries(entries: object) -> list[dict]:
    if not isinstance(entries, list):
        raise ServiceError("Timesheet rows are missing.")
    rows = []
    for raw in entries[:MAX_ROWS]:
        if not isinstance(raw, dict):
            continue
        project = str(raw.get("project") or "").strip()[:80]
        task = str(raw.get("task") or "").strip()[:200]
        values = list(raw.get("hours") or [])[:7]
        values += [0] * (7 - len(values))
        hours = []
        for value in values:
            try:
                h = round(float(value or 0), 2)
            except (TypeError, ValueError) as exc:
                raise ServiceError("Hours must be numbers.") from exc
            if h < 0 or h > MAX_DAY_HOURS:
                raise ServiceError("Hours per day must be between 0 and 24.")
            hours.append(h)
        if not project and not task and not any(hours):
            continue  # empty row
        if not project:
            raise ServiceError("Every row needs a project.")
        rows.append({"project": project, "task": task, "hours": hours})
    for day in range(7):
        if sum(r["hours"][day] for r in rows) > MAX_DAY_HOURS:
            raise ServiceError("A day cannot have more than 24 hours in total.")
    return rows


def _total(rows: list[dict]) -> float:
    return round(sum(sum(r["hours"]) for r in rows), 2)


def get(employee: dict, week: str | date | None = None) -> dict:
    start = week_start(week)
    sheet = db.fetch_one("SELECT * FROM timesheets WHERE employee_id = ? AND week_start = ?", (employee["id"], start.isoformat()))
    days = [(start + timedelta(days=i)).isoformat() for i in range(7)]
    return {
        "week_start": start.isoformat(),
        "days": days,
        "timesheet": sheet or {"id": None, "status": "new", "entries": [], "total_hours": 0, "comment": ""},
        "attendance_hours": _attendance_hours(employee["id"], days),
        "projects": projects(),
    }


def _attendance_hours(employee_id: int, days: list[str]) -> list[float | None]:
    rows = {r["work_date"]: r for r in db.fetch_all(
        "SELECT work_date, check_in, check_out FROM attendance WHERE employee_id = ? AND work_date BETWEEN ? AND ?",
        (employee_id, days[0], days[-1]))}
    out: list[float | None] = []
    for day in days:
        r = rows.get(day)
        if r and r.get("check_in") and r.get("check_out"):
            out.append(round((datetime.fromisoformat(r["check_out"]) - datetime.fromisoformat(r["check_in"])).total_seconds() / 3600, 1))
        else:
            out.append(None)
    return out


def projects(limit: int = 60) -> list[str]:
    """Projects already used in timesheets, for the project field's suggestions."""
    seen: dict[str, None] = {}
    for row in db.fetch_all("SELECT entries FROM timesheets ORDER BY updated_at DESC LIMIT 200"):
        for entry in row["entries"] or []:
            if entry.get("project"):
                seen.setdefault(entry["project"], None)
    return list(seen)[:limit]


def save(employee: dict, week: str, entries: object, *, submit: bool) -> dict:
    start = week_start(week)
    if start > week_start(date.today()) + timedelta(days=7):
        raise ServiceError("You can fill this week, past weeks and next week only.")
    rows = _clean_entries(entries)
    existing = db.fetch_one("SELECT * FROM timesheets WHERE employee_id = ? AND week_start = ?", (employee["id"], start.isoformat()))
    if existing and existing["status"] in {"submitted", "approved"}:
        raise ServiceError("This timesheet is already " + existing["status"] + ".", 409)
    if submit and not _total(rows):
        raise ServiceError("Add your hours before submitting.")
    stamp = db.now_iso()
    fields = {"entries": rows, "total_hours": _total(rows), "updated_at": stamp,
              "status": "submitted" if submit else "draft", "approver_employee_id": employee.get("manager_id")}
    if submit:
        fields |= {"submitted_at": stamp, "comment": ""}
    if existing:
        db.update("timesheets", existing["id"], fields)
        sheet_id = existing["id"]
    else:
        sheet_id = db.insert("timesheets", fields | {"employee_id": employee["id"], "week_start": start.isoformat(), "created_at": stamp})
    if submit:
        title = f"Timesheet from {employee['full_name']}"
        body = f"Week of {start.strftime('%d %b %Y')}: {fields['total_hours']:g} hours."
        manager = db.fetch_one("SELECT account_id FROM employees WHERE id = ?", (employee.get("manager_id"),)) if employee.get("manager_id") else None
        if manager and manager.get("account_id"):
            notifications.notify(manager["account_id"], title, body, "/me#/team")
        else:
            notifications.notify_hr(title, body, "/hr#/timesheets")
        db.audit(employee.get("employee_code", ""), "timesheet_submitted", "timesheet", sheet_id, {"week": start.isoformat()})
    return detail(sheet_id)


def detail(sheet_id: int) -> dict:
    sheet = db.fetch_one(
        """SELECT t.*, e.full_name, e.employee_code, e.designation, e.department FROM timesheets t
           JOIN employees e ON e.id = t.employee_id WHERE t.id = ?""", (sheet_id,))
    if not sheet:
        raise ServiceError("Timesheet not found.", 404)
    return sheet


def history(employee_id: int, limit: int = 8) -> list[dict]:
    return db.fetch_all("SELECT id, week_start, status, total_hours, comment, decided_at FROM timesheets WHERE employee_id = ? "
                        "ORDER BY week_start DESC LIMIT ?", (employee_id, limit))


def queue(*, approver_employee_id: int | None = None, hr: bool = False, status: str = "submitted") -> list[dict]:
    """Sheets waiting for a manager, or for HR (HR sees all; employees without a manager come to HR)."""
    sql = """SELECT t.*, e.full_name, e.employee_code, e.department FROM timesheets t JOIN employees e ON e.id = t.employee_id WHERE 1 = 1"""
    params: list = []
    if status:
        sql += " AND t.status = ?"
        params.append(status)
    if not hr:
        sql += " AND t.approver_employee_id = ?"
        params.append(approver_employee_id)
    return db.fetch_all(sql + " ORDER BY t.week_start DESC, e.full_name LIMIT 300", tuple(params))


def decide(sheet_id: int, approve: bool, comment: str, *, actor: dict, as_manager_of: int | None = None) -> dict:
    sheet = detail(sheet_id)
    if as_manager_of is not None and sheet["approver_employee_id"] != as_manager_of:
        raise ServiceError("This timesheet is not waiting for you.", 403)
    if sheet["status"] != "submitted":
        raise ServiceError("Only submitted timesheets can be approved or sent back.", 409)
    comment = str(comment or "").strip()[:500]
    if not approve and not comment:
        raise ServiceError("Say what needs to change.")
    db.update("timesheets", sheet_id, {"status": "approved" if approve else "rejected", "decided_by": actor["full_name"],
                                       "decided_at": db.now_iso(), "comment": comment, "updated_at": db.now_iso()})
    employee = db.fetch_one("SELECT account_id FROM employees WHERE id = ?", (sheet["employee_id"],))
    if employee and employee.get("account_id"):
        week = date.fromisoformat(sheet["week_start"]).strftime("%d %b %Y")
        notifications.notify(employee["account_id"], f"Timesheet {'approved' if approve else 'sent back'}",
                             f"Week of {week}." + (f" {comment}" if comment else ""), "/me#/timesheet")
    db.audit(actor["user_id"], "timesheet_approved" if approve else "timesheet_sent_back", "timesheet", sheet_id)
    return detail(sheet_id)


def week_summary(employee_id: int) -> dict:
    """This week's sheet for the home page."""
    start = week_start()
    sheet = db.fetch_one("SELECT status, total_hours, entries FROM timesheets WHERE employee_id = ? AND week_start = ?",
                         (employee_id, start.isoformat()))
    per_day = [0.0] * 7
    for entry in (sheet or {}).get("entries") or []:
        for i, h in enumerate(entry.get("hours") or []):
            per_day[i] += float(h or 0)
    return {"week_start": start.isoformat(), "status": (sheet or {}).get("status", "new"),
            "total_hours": float((sheet or {}).get("total_hours") or 0), "per_day": [round(h, 2) for h in per_day]}
