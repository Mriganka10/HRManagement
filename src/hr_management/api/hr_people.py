"""HR → People: dashboard, employees (directory, profile, edit, add, resend credentials),
talent & skills, performance and recruitment intelligence, generated documents.

Payroll, salary structures, staff accounts, the audit log and the email log are in the
Admin portal (api/admin.py)."""
from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Body, Depends

from .. import auth, db
from ..services import ServiceError, accounts, documents, insights, leave, people, performance, service_desk, talent

router = APIRouter(prefix="/api/hr", tags=["hr-people"])


@router.get("/dashboard")
def dashboard(account: dict = Depends(auth.require_hr)) -> dict:
    return insights.dashboard()


@router.get("/employees")
def employees(q: str = "", department: str = "", status: str = "", account: dict = Depends(auth.require_hr)) -> dict:
    return {"employees": people.directory(q=q, department=department, status=status), "departments": people.departments()}


@router.post("/employees")
def add_employee(payload: Annotated[dict, Body()], account: dict = Depends(auth.require_hr)) -> dict:
    employee, _ = people.create_manual(payload, actor=account)
    delivery = employee.pop("_email", {"sent": False, "error": ""})
    return {"employee": people.view(employee, reveal=True), "email": delivery,
            "message": f"Employee {employee['employee_code']} created. " + _email_line(delivery, employee["email"])}


def _email_line(delivery: dict, address: str) -> str:
    if delivery.get("sent"):
        return f"Credentials emailed to {address}."
    return f"The credentials email to {address} failed: {delivery.get('error') or 'unknown error'}. Use Resend credentials after fixing it."


@router.get("/org")
def org(account: dict = Depends(auth.require_hr)) -> dict:
    return {"people": people.org_chart()}


@router.get("/employees/{employee_id}")
def employee(employee_id: int, account: dict = Depends(auth.require_hr)) -> dict:
    emp = people.get(employee_id)
    db.audit(account["user_id"], "employee_viewed", "employee", employee_id)  # profile contains PAN/bank details
    year = db.utcnow().year
    return {
        "employee": people.view(emp, reveal=True),
        "leave_balances": leave.balances(emp, year),
        "leave_requests": leave.list_requests(employee_id=employee_id, limit=20),
        "requests": service_desk.list_for(employee_id=employee_id)[:20],
        "reviews": performance.reviews_for(employee_id),
        "documents": documents.for_employee(employee_id),
        "skill_gap": talent.gap_for_employee(emp),
        "managers": db.fetch_all("SELECT id, full_name, employee_code FROM employees WHERE status != 'exited' AND id != ? ORDER BY full_name", (employee_id,)),
    }


@router.put("/employees/{employee_id}")
def update_employee(employee_id: int, payload: Annotated[dict, Body()], account: dict = Depends(auth.require_hr)) -> dict:
    return {"employee": people.update_by_hr(employee_id, payload, actor=account)}


@router.post("/employees/{employee_id}/resend-credentials")
def resend_credentials(employee_id: int, account: dict = Depends(auth.require_hr)) -> dict:
    """New temporary password + the welcome email again (e.g. the first email never arrived)."""
    emp = people.get(employee_id)
    if not emp.get("account_id"):
        raise ServiceError("This employee has no portal account.", 404)
    _, delivery = accounts.reset_and_email(int(emp["account_id"]), actor=account, notice="welcome_credentials")
    return {"email": delivery, "message": _email_line(delivery, emp["email"])}


@router.post("/employees/{employee_id}/documents")
def generate_document(employee_id: int, payload: Annotated[dict, Body()], account: dict = Depends(auth.require_hr)) -> dict:
    return {"document": documents.generate(employee_id, str(payload.get("kind") or ""), actor=account["user_id"])}


@router.post("/employees/{employee_id}/reviews")
def save_review(employee_id: int, payload: Annotated[dict, Body()], account: dict = Depends(auth.require_hr)) -> dict:
    return {"review": performance.save_review(employee_id, period=str(payload.get("period") or ""), rating=float(payload.get("rating") or 0),
                                              competencies=payload.get("competencies") or {}, notes=str(payload.get("notes") or ""), actor=account)}


# ---- employee portal access (employee accounts only; staff accounts are in Admin) -----------

@router.post("/accounts/{account_id}/reset-password")
def reset_password(account_id: int, account: dict = Depends(auth.require_hr)) -> dict:
    _, delivery = accounts.reset_and_email(account_id, actor=account)
    target = db.fetch_one("SELECT email FROM accounts WHERE id = ?", (account_id,)) or {"email": ""}
    return {"ok": delivery["sent"], "email": delivery,
            "message": "A temporary password was emailed to the user." if delivery["sent"] else _email_line(delivery, target["email"])}


@router.post("/accounts/{account_id}/active")
def set_active(account_id: int, payload: Annotated[dict, Body()], account: dict = Depends(auth.require_hr)) -> dict:
    accounts.set_active(account_id, bool(payload.get("active")), actor=account)
    return {"ok": True}


# ---- talent, performance, intelligence --------------------------------------------------

@router.get("/talent/skills")
def skill_map(account: dict = Depends(auth.require_hr)) -> dict:
    return talent.skill_map()


@router.post("/talent/search")
def talent_search(payload: Annotated[dict, Body()], account: dict = Depends(auth.require_hr)) -> dict:
    required = payload.get("required") or []
    if isinstance(required, str):
        required = [s.strip() for s in required.split(",")]
    if payload.get("role_key"):
        from ..roles import get_role

        role = get_role(payload["role_key"])
        required = list(role.skills) if role else required
    nice = payload.get("nice_to_have") or []
    if isinstance(nice, str):
        nice = [s.strip() for s in nice.split(",")]
    return talent.search(required, nice_to_have=nice)


@router.get("/performance/due")
def due(account: dict = Depends(auth.require_hr)) -> dict:
    return {"due": performance.due_reviews()}


@router.get("/performance/intelligence")
def intelligence(role: str = "", account: dict = Depends(auth.require_hr)) -> dict:
    return performance.recruitment_intelligence(role)


@router.get("/notifications")
def hr_notifications(account: dict = Depends(auth.require_hr)) -> dict:
    return {"notifications": db.fetch_all("SELECT * FROM notifications WHERE account_id = ? ORDER BY id DESC LIMIT 50", (account["id"],)),
            "unread": int((db.fetch_one("SELECT COUNT(*) AS n FROM notifications WHERE account_id = ? AND is_read = 0", (account["id"],)) or {}).get("n", 0))}


@router.post("/notifications/read")
def hr_notifications_read(account: dict = Depends(auth.require_hr)) -> dict:
    db.execute("UPDATE notifications SET is_read = 1 WHERE account_id = ?", (account["id"],))
    return {"ok": True}
