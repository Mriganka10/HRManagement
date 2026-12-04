"""Admin portal API (/api/admin): payroll, legal & compliance, staff accounts, email log,
audit log. Only accounts with the ``admin`` role (KZA… user IDs) can use it; HR cannot.
"""
from __future__ import annotations

from datetime import date, timedelta
from typing import Annotated

from fastapi import APIRouter, Body, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import HTMLResponse, Response

from .. import auth, db, notifications, storage
from ..settings import get_settings
from ..services import ServiceError, accounts, compliance, documents, payroll, people, policies

router = APIRouter(prefix="/api/admin", tags=["admin"])
Admin = Depends(auth.require_admin)


# ---- dashboard ---------------------------------------------------------------------------

@router.get("/dashboard")
def dashboard(account: dict = Admin) -> dict:
    last_period = (db.fetch_one("SELECT MAX(period) AS p FROM payslips") or {}).get("p")
    last_run = db.fetch_one("SELECT COUNT(*) AS n, SUM(net_pay) AS net FROM payslips WHERE period = ?", (last_period,)) if last_period else None
    since = (db.utcnow() - timedelta(days=7)).isoformat()
    without_salary = db.fetch_all(
        """SELECT e.id, e.employee_code, e.full_name FROM employees e WHERE e.status != 'exited'
           AND NOT EXISTS (SELECT 1 FROM salary_structures s WHERE s.employee_id = e.id) ORDER BY e.full_name""")
    return {
        "employees": int((db.fetch_one("SELECT COUNT(*) AS n FROM employees WHERE status != 'exited'") or {}).get("n", 0)),
        "payroll": {"period": last_period, "payslips": int((last_run or {}).get("n") or 0), "net": float((last_run or {}).get("net") or 0),
                    "this_month": date.today().strftime("%Y-%m"), "without_salary": without_salary},
        "compliance": compliance.summary(),
        "emails_failed": db.fetch_all("SELECT * FROM email_log WHERE status = 'failed' AND created_at >= ? ORDER BY id DESC LIMIT 10", (since,)),
        "locked_accounts": db.fetch_all("SELECT user_id, full_name, locked_until FROM accounts WHERE locked_until IS NOT NULL AND locked_until > ?",
                                        (db.now_iso(),)),
        "email_backend": get_settings().email_backend,
    }


# ---- payroll -----------------------------------------------------------------------------

@router.get("/payroll")
def payroll_overview(period: str = "", account: dict = Admin) -> dict:
    periods = [r["period"] for r in db.fetch_all("SELECT DISTINCT period FROM payslips ORDER BY period DESC LIMIT 24")]
    period = period or (periods[0] if periods else "")
    slips = db.fetch_all(
        """SELECT p.id, p.period, p.gross, p.total_deductions, p.net_pay, p.lop_days, p.paid_days, p.working_days,
                  e.full_name, e.employee_code, e.department FROM payslips p JOIN employees e ON e.id = p.employee_id
           WHERE p.period = ? ORDER BY e.full_name""", (period,)) if period else []
    structures = db.fetch_all(
        """SELECT e.id, e.employee_code, e.full_name, e.designation, e.department, e.annual_ctc,
                  (SELECT monthly_tds FROM salary_structures s WHERE s.employee_id = e.id ORDER BY s.effective_from DESC, s.id DESC LIMIT 1) AS monthly_tds,
                  (SELECT effective_from FROM salary_structures s WHERE s.employee_id = e.id ORDER BY s.effective_from DESC, s.id DESC LIMIT 1) AS effective_from
           FROM employees e WHERE e.status != 'exited' ORDER BY e.full_name""")
    totals = {k: round(sum(float(s[k]) for s in slips), 2) for k in ("gross", "total_deductions", "net_pay")}
    return {"period": period, "periods": periods, "payslips": slips, "totals": totals, "structures": structures}


@router.post("/payroll/run")
def run_payroll(payload: Annotated[dict, Body()], account: dict = Admin) -> dict:
    return payroll.run_payroll(str(payload.get("period") or ""), actor=account["user_id"])


@router.get("/payslips/{payslip_id}/view", response_class=HTMLResponse)
def view_payslip(payslip_id: int, account: dict = Admin) -> HTMLResponse:
    slip = db.fetch_one("SELECT * FROM payslips WHERE id = ?", (payslip_id,))
    if not slip:
        raise HTTPException(status_code=404, detail="Payslip not found.")
    employee = db.fetch_one("SELECT * FROM employees WHERE id = ?", (slip["employee_id"],))
    return HTMLResponse(documents.payslip_html(slip, employee), headers={"Cache-Control": "no-store"})


@router.get("/employees/{employee_id}/salary")
def salary(employee_id: int, account: dict = Admin) -> dict:
    emp = people.get(employee_id)
    return {"employee": {k: emp.get(k) for k in ("id", "employee_code", "full_name", "designation", "department")},
            "salary": payroll.current_structure(employee_id),
            "history": db.fetch_all("SELECT * FROM salary_structures WHERE employee_id = ? ORDER BY effective_from DESC, id DESC", (employee_id,)),
            "payslips": db.fetch_all("SELECT id, period, net_pay, gross FROM payslips WHERE employee_id = ? ORDER BY period DESC LIMIT 12", (employee_id,))}


@router.post("/employees/{employee_id}/salary")
def set_salary(employee_id: int, payload: Annotated[dict, Body()], account: dict = Admin) -> dict:
    people.get(employee_id)
    try:
        ctc, tds = float(payload.get("annual_ctc") or 0), float(payload.get("monthly_tds") or 0)
    except (TypeError, ValueError) as exc:
        raise ServiceError("CTC and TDS must be numbers.") from exc
    structure = payroll.save_structure(employee_id, ctc, monthly_tds=tds, effective_from=str(payload.get("effective_from") or ""),
                                       actor=account["user_id"])
    return {"salary": structure}


# ---- legal & compliance ------------------------------------------------------------------

@router.get("/compliance")
def compliance_calendar(status: str = "", fy: int = 0, account: dict = Admin) -> dict:
    year = fy or compliance.financial_year()
    return {"items": compliance.calendar_items(status=status, fy=year), "financial_year": year,
            "categories": compliance.CATEGORIES, "registers": compliance.REGISTERS,
            "periods": [r["period"] for r in db.fetch_all("SELECT DISTINCT period FROM payslips ORDER BY period DESC LIMIT 24")]}


@router.post("/compliance/generate")
def compliance_generate(payload: Annotated[dict, Body()], account: dict = Admin) -> dict:
    return compliance.generate_calendar(int(payload.get("financial_year") or 0) or None, actor=account["user_id"])


@router.post("/compliance")
def compliance_add(payload: Annotated[dict, Body()], account: dict = Admin) -> dict:
    return {"item": compliance.add_item(payload, actor=account["user_id"])}


@router.patch("/compliance/{item_id}")
def compliance_update(item_id: int, payload: Annotated[dict, Body()], account: dict = Admin) -> dict:
    return {"item": compliance.update_item(item_id, payload, actor=account["user_id"])}


@router.delete("/compliance/{item_id}")
def compliance_delete(item_id: int, account: dict = Admin) -> dict:
    compliance.delete_item(item_id, actor=account["user_id"])
    return {"ok": True}


@router.get("/registers/{kind}")
def register(kind: str, period: str, account: dict = Admin) -> Response:
    name, text = compliance.register_csv(kind, period)
    db.audit(account["user_id"], "register_exported", "register", kind, {"period": period})
    return Response(text, media_type="text/csv", headers={"Content-Disposition": f'attachment; filename="{name}"', "Cache-Control": "no-store"})


@router.get("/legal-documents")
def legal_documents(kind: str = "", account: dict = Admin) -> dict:
    return {"documents": compliance.documents(kind=kind), "kinds": compliance.DOC_KINDS}


async def _upload(file: UploadFile | None) -> tuple[str, bytes, str] | None:
    if file is None or not file.filename:
        return None
    data = await file.read(compliance.MAX_FILE_BYTES + 1)
    return file.filename, data, (file.content_type or "").split(";")[0]


@router.post("/legal-documents")
async def legal_document_add(title: str = Form(...), kind: str = Form("Other"), party: str = Form(""), issued_on: str = Form(""),
                             expires_on: str = Form(""), notes: str = Form(""), file: UploadFile | None = File(None),
                             account: dict = Admin) -> dict:
    data = {"title": title, "kind": kind, "party": party, "issued_on": issued_on, "expires_on": expires_on, "notes": notes}
    return {"document": compliance.save_document(data, await _upload(file), actor=account["user_id"])}


@router.post("/legal-documents/{doc_id}")
async def legal_document_update(doc_id: int, title: str = Form(...), kind: str = Form("Other"), party: str = Form(""),
                                issued_on: str = Form(""), expires_on: str = Form(""), notes: str = Form(""),
                                file: UploadFile | None = File(None), account: dict = Admin) -> dict:
    data = {"title": title, "kind": kind, "party": party, "issued_on": issued_on, "expires_on": expires_on, "notes": notes}
    return {"document": compliance.save_document(data, await _upload(file), actor=account["user_id"], doc_id=doc_id)}


@router.delete("/legal-documents/{doc_id}")
def legal_document_delete(doc_id: int, account: dict = Admin) -> dict:
    compliance.delete_document(doc_id, actor=account["user_id"])
    return {"ok": True}


@router.get("/legal-documents/{doc_id}/file")
def legal_document_file(doc_id: int, account: dict = Admin) -> Response:
    doc = db.fetch_one("SELECT * FROM legal_documents WHERE id = ?", (doc_id,))
    if not doc or not doc["storage_key"]:
        raise HTTPException(status_code=404, detail="No file for this document.")
    return Response(storage.get(doc["storage_key"]), media_type=doc["content_type"] or "application/octet-stream",
                    headers={"Content-Disposition": f'inline; filename="{doc["file_name"]}"', "Cache-Control": "no-store"})


@router.get("/policies/acknowledgements")
def policy_acknowledgements(account: dict = Admin) -> dict:
    return {"policies": policies.ack_summary()}


# ---- staff accounts ----------------------------------------------------------------------

@router.get("/accounts")
def account_list(account: dict = Admin) -> dict:
    rows = db.fetch_all("SELECT * FROM accounts ORDER BY role, user_id")
    return {"accounts": [accounts.public(row) | {"locked_until": row.get("locked_until")} for row in rows]}


@router.post("/accounts")
def create_staff_account(payload: Annotated[dict, Body()], account: dict = Admin) -> dict:
    created, _ = people.create_hr_user(payload, actor=account)
    delivery = created.pop("_email", {"sent": False, "error": ""})
    line = (f"Credentials emailed to {created['email']}." if delivery["sent"]
            else f"The credentials email to {created['email']} failed: {delivery['error']}")
    return {"account": accounts.public(created), "email": delivery, "message": f"{created['user_id']} created. {line}"}


@router.post("/accounts/{account_id}/reset-password")
def reset_password(account_id: int, account: dict = Admin) -> dict:
    _, delivery = accounts.reset_and_email(account_id, actor=account)
    return {"ok": delivery["sent"], "email": delivery,
            "message": "A temporary password was emailed to the user." if delivery["sent"] else f"The email failed: {delivery['error']}"}


@router.post("/accounts/{account_id}/active")
def set_active(account_id: int, payload: Annotated[dict, Body()], account: dict = Admin) -> dict:
    accounts.set_active(account_id, bool(payload.get("active")), actor=account)
    return {"ok": True}


# ---- email & audit logs ------------------------------------------------------------------

@router.get("/emails")
def email_log(status: str = "", account: dict = Admin) -> dict:
    rows = [e for e in db.emails(limit=500) if e["kind"] not in {"otp", "password_reset_code"}]
    if status:
        rows = [e for e in rows if e["status"] == status]
    return {"emails": rows[:300], "backend": get_settings().email_backend, "sender": notifications.sender_address()}


@router.post("/emails/test")
def email_test(payload: Annotated[dict, Body()], account: dict = Admin) -> dict:
    """Send a test email and return the exact result, so delivery problems can be checked
    without creating a dummy employee."""
    to = db.normalize_email(str(payload.get("to") or ""))
    if not auth.valid_email(to):
        raise ServiceError("Enter a valid email address.")
    email = notifications.Email(
        kind="test", to=to, subject="Test email from the HR portal",
        html="<p>This is a test email from the HR portal. If you can read this, delivery to this address works.</p>",
        text="This is a test email from the HR portal. If you can read this, delivery to this address works.")
    result = notifications.deliver(email)
    db.audit(account["user_id"], "email_test", "email", to, {"sent": result["sent"]})
    return result | {"to": to, "sender": notifications.sender_address()}


@router.get("/audit")
def audit_log(q: str = "", account: dict = Admin) -> dict:
    if q:
        like = f"%{q.strip()}%"
        rows = db.fetch_all("SELECT * FROM audit_log WHERE actor LIKE ? OR action LIKE ? OR entity LIKE ? ORDER BY id DESC LIMIT 300", (like, like, like))
    else:
        rows = db.fetch_all("SELECT * FROM audit_log ORDER BY id DESC LIMIT 300")
    return {"events": rows}


# ---- notifications -----------------------------------------------------------------------

@router.get("/notifications")
def admin_notifications(account: dict = Admin) -> dict:
    return {"notifications": db.fetch_all("SELECT * FROM notifications WHERE account_id = ? ORDER BY id DESC LIMIT 50", (account["id"],)),
            "unread": int((db.fetch_one("SELECT COUNT(*) AS n FROM notifications WHERE account_id = ? AND is_read = 0", (account["id"],)) or {}).get("n", 0))}


@router.post("/notifications/read")
def admin_notifications_read(account: dict = Admin) -> dict:
    db.execute("UPDATE notifications SET is_read = 1 WHERE account_id = ?", (account["id"],))
    return {"ok": True}
