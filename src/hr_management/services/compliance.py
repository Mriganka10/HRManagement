"""Legal & Compliance (Admin portal).

- Statutory calendar: monthly PF, ESI, Professional Tax and TDS deposits, quarterly TDS
  returns (24Q) and Form 16, with due dates for an Indian financial year (April–March).
  Items are created once per (category, period) and marked filed with a reference number.
- Statutory registers: CSV exports built from the payslips of a month (salary, PF, PT, TDS).
- Legal documents: contracts, NDAs, licences, registrations and certificates with expiry
  dates; anything expiring within 60 days is flagged on the Admin dashboard.

Due dates are the common central defaults. Professional Tax dates differ by state and ESI
applies only when the company is covered — the Admin can edit any due date or delete an
item that does not apply.
"""
from __future__ import annotations

import csv
import io
import re
from datetime import date, timedelta

from .. import db, storage
from . import ServiceError

CATEGORIES = ["PF", "ESI", "Professional Tax", "TDS deposit", "TDS return (24Q)", "Form 16", "Other"]
DOC_KINDS = ["Contract", "NDA", "Licence", "Registration", "Certificate", "Insurance", "Lease", "Other"]
EXPIRY_WARNING_DAYS = 60
MAX_FILE_BYTES = 15 * 1024 * 1024
ALLOWED_TYPES = {"application/pdf", "image/png", "image/jpeg",
                 "application/vnd.openxmlformats-officedocument.wordprocessingml.document"}


def _stamp() -> str:
    return db.now_iso()


def financial_year(today: date | None = None) -> int:
    """Start year of the Indian financial year containing ``today`` (Apr 2026–Mar 2027 → 2026)."""
    today = today or date.today()
    return today.year if today.month >= 4 else today.year - 1


def _month_items(year: int, month: int) -> list[tuple[str, str, str, str]]:
    """(category, period, title, due date) for the dues arising from one payroll month."""
    nxt = date(year + (month == 12), month % 12 + 1, 1)
    period = f"{year}-{month:02d}"
    label = date(year, month, 1).strftime("%b %Y")
    tds_due = date(year, 4, 30) if month == 3 else nxt.replace(day=7)  # March TDS: 30 April
    return [
        ("PF", period, f"PF contribution and ECR – {label}", nxt.replace(day=15).isoformat()),
        ("ESI", period, f"ESI contribution – {label}", nxt.replace(day=15).isoformat()),
        ("Professional Tax", period, f"Professional Tax – {label}", nxt.replace(day=21).isoformat()),
        ("TDS deposit", period, f"TDS on salary deposit – {label}", tds_due.isoformat()),
    ]


def generate_calendar(fy: int | None = None, *, actor: str) -> dict:
    """Create the statutory items for a financial year. Existing items are left as they are."""
    fy = fy or financial_year()
    items: list[tuple[str, str, str, str]] = []
    for offset in range(12):
        month = (3 + offset) % 12 + 1
        items += _month_items(fy + (month < 4), month)
    for quarter, due in (("Q1", f"{fy}-07-31"), ("Q2", f"{fy}-10-31"), ("Q3", f"{fy + 1}-01-31"), ("Q4", f"{fy + 1}-05-31")):
        items.append(("TDS return (24Q)", f"FY{fy}-{quarter}", f"TDS return 24Q – {quarter} FY {fy}-{str(fy + 1)[2:]}", due))
    items.append(("Form 16", f"FY{fy}", f"Issue Form 16 to employees – FY {fy}-{str(fy + 1)[2:]}", f"{fy + 1}-06-15"))
    added = 0
    for category, period, title, due in items:
        if db.fetch_one("SELECT id FROM compliance_items WHERE category = ? AND period = ?", (category, period)):
            continue
        db.insert("compliance_items", {"category": category, "period": period, "title": title, "due_date": due,
                                       "status": "pending", "updated_by": actor, "created_at": _stamp(), "updated_at": _stamp()})
        added += 1
    db.audit(actor, "compliance_calendar_generated", "compliance", f"FY{fy}", {"added": added})
    return {"financial_year": fy, "added": added}


def calendar_items(*, status: str = "", fy: int | None = None) -> list[dict]:
    fy = fy or financial_year()
    start, end = f"{fy}-04-01", f"{fy + 1}-06-30"
    sql = "SELECT * FROM compliance_items WHERE due_date >= ? AND due_date <= ?"
    params: list = [start, end]
    if status:
        sql += " AND status = ?"
        params.append(status)
    rows = db.fetch_all(sql + " ORDER BY due_date, category", tuple(params))
    today = date.today().isoformat()
    for row in rows:
        row["state"] = _state(row, today)
    return rows


def _state(row: dict, today: str) -> str:
    if row["status"] == "filed":
        return "filed"
    if row["status"] == "not_applicable":
        return "not_applicable"
    if row["due_date"] < today:
        return "overdue"
    if row["due_date"] <= (date.fromisoformat(today) + timedelta(days=7)).isoformat():
        return "due_soon"
    return "upcoming"


def add_item(data: dict, *, actor: str) -> dict:
    category = data.get("category") if data.get("category") in CATEGORIES else "Other"
    title = str(data.get("title") or "").strip()[:200]
    due = _date(data.get("due_date"), "due date")
    if len(title) < 3:
        raise ServiceError("Give the item a title.")
    period = str(data.get("period") or "").strip()[:40] or f"custom-{int(db.utcnow().timestamp() * 1000)}"
    if db.fetch_one("SELECT id FROM compliance_items WHERE category = ? AND period = ?", (category, period)):
        raise ServiceError("An item for this category and period already exists.", 409)
    item_id = db.insert("compliance_items", {"category": category, "period": period, "title": title, "due_date": due,
                                             "status": "pending", "notes": str(data.get("notes") or "")[:1000],
                                             "updated_by": actor, "created_at": _stamp(), "updated_at": _stamp()})
    db.audit(actor, "compliance_item_added", "compliance", item_id)
    return db.fetch_one("SELECT * FROM compliance_items WHERE id = ?", (item_id,))  # type: ignore[return-value]


def update_item(item_id: int, data: dict, *, actor: str) -> dict:
    item = db.fetch_one("SELECT * FROM compliance_items WHERE id = ?", (item_id,))
    if not item:
        raise ServiceError("Item not found.", 404)
    fields: dict = {"updated_by": actor, "updated_at": _stamp()}
    status = data.get("status")
    if status in {"pending", "filed", "not_applicable"}:
        fields["status"] = status
        if status == "filed":
            fields["filed_on"] = _date(data.get("filed_on") or date.today().isoformat(), "filed date")
            fields["reference"] = str(data.get("reference") or "").strip()[:120]
        else:
            fields["filed_on"] = None
    if data.get("due_date"):
        fields["due_date"] = _date(data["due_date"], "due date")
    if "notes" in data:
        fields["notes"] = str(data.get("notes") or "")[:1000]
    db.update("compliance_items", item_id, fields)
    db.audit(actor, "compliance_item_updated", "compliance", item_id, {k: v for k, v in fields.items() if k in {"status", "due_date", "reference"}})
    return db.fetch_one("SELECT * FROM compliance_items WHERE id = ?", (item_id,))  # type: ignore[return-value]


def delete_item(item_id: int, *, actor: str) -> None:
    db.execute("DELETE FROM compliance_items WHERE id = ?", (item_id,))
    db.audit(actor, "compliance_item_deleted", "compliance", item_id)


def _date(value: object, what: str) -> str:
    try:
        return date.fromisoformat(str(value or "")).isoformat()
    except ValueError as exc:
        raise ServiceError(f"Choose a valid {what}.") from exc


# ---- statutory registers ---------------------------------------------------------------------

REGISTERS = {
    "salary": "Salary register",
    "pf": "Provident Fund register",
    "pt": "Professional Tax register",
    "tds": "TDS on salary register",
}


def register_csv(kind: str, period: str) -> tuple[str, str]:
    """(file name, CSV text) for one month. Built from the generated payslips."""
    if kind not in REGISTERS:
        raise ServiceError("Unknown register.")
    if not re.fullmatch(r"\d{4}-\d{2}", period or ""):
        raise ServiceError("Choose a month.")
    slips = db.fetch_all(
        """SELECT p.*, e.employee_code, e.full_name, e.pan_number, e.department, e.designation
           FROM payslips p JOIN employees e ON e.id = p.employee_id WHERE p.period = ? ORDER BY e.employee_code""", (period,))
    if not slips:
        raise ServiceError(f"No payslips for {period}. Run payroll for that month first.", 404)
    out = io.StringIO()
    w = csv.writer(out)
    if kind == "salary":
        w.writerow(["Employee ID", "Name", "Department", "Designation", "Working days", "Paid days", "LOP days",
                    "Basic", "HRA", "Special allowance", "Gross", "PF", "Professional Tax", "TDS", "Total deductions", "Net pay"])
        for s in slips:
            e, d = s["earnings"] or {}, s["deductions"] or {}
            w.writerow([s["employee_code"], s["full_name"], s["department"], s["designation"], s["working_days"], s["paid_days"], s["lop_days"],
                        e.get("Basic", 0), e.get("House Rent Allowance", 0), e.get("Special Allowance", 0), s["gross"],
                        d.get("Provident Fund (employee)", 0), d.get("Professional Tax", 0), d.get("Income Tax (TDS)", 0),
                        s["total_deductions"], s["net_pay"]])
    elif kind == "pf":
        w.writerow(["Employee ID", "Name", "Basic (EPF wages)", "EPF wages (capped)", "Employee PF 12%", "Employer PF 12%", "Total"])
        for s in slips:
            basic = float((s["earnings"] or {}).get("Basic", 0))
            capped = min(basic, 15000.0)
            employee_pf = float((s["deductions"] or {}).get("Provident Fund (employee)", 0))
            employer_pf = round(0.12 * capped, 2)
            w.writerow([s["employee_code"], s["full_name"], basic, capped, employee_pf, employer_pf, round(employee_pf + employer_pf, 2)])
    elif kind == "pt":
        w.writerow(["Employee ID", "Name", "Gross", "Professional Tax"])
        for s in slips:
            w.writerow([s["employee_code"], s["full_name"], s["gross"], (s["deductions"] or {}).get("Professional Tax", 0)])
    else:
        w.writerow(["Employee ID", "Name", "PAN", "Gross", "TDS deducted"])
        for s in slips:
            w.writerow([s["employee_code"], s["full_name"], s["pan_number"] or "PAN not on file", s["gross"],
                        (s["deductions"] or {}).get("Income Tax (TDS)", 0)])
    return f"{kind}_register_{period}.csv", out.getvalue()


# ---- legal documents -------------------------------------------------------------------------

def documents(*, kind: str = "") -> list[dict]:
    rows = db.fetch_all("SELECT * FROM legal_documents" + (" WHERE kind = ?" if kind else "") + " ORDER BY COALESCE(expires_on, '9999'), title",
                        (kind,) if kind else ())
    today = date.today()
    for row in rows:
        row["expiry_state"] = _expiry_state(row.get("expires_on"), today)
    return rows


def _expiry_state(expires_on: str | None, today: date) -> str:
    if not expires_on:
        return "no_expiry"
    try:
        when = date.fromisoformat(expires_on)
    except ValueError:
        return "no_expiry"
    if when < today:
        return "expired"
    if when <= today + timedelta(days=EXPIRY_WARNING_DAYS):
        return "expiring"
    return "valid"


def save_document(data: dict, upload: tuple[str, bytes, str] | None, *, actor: str, doc_id: int | None = None) -> dict:
    title = str(data.get("title") or "").strip()[:200]
    if len(title) < 3:
        raise ServiceError("Give the document a title.")
    kind = data.get("kind") if data.get("kind") in DOC_KINDS else "Other"
    fields: dict = {"title": title, "kind": kind, "party": str(data.get("party") or "").strip()[:200],
                    "issued_on": _date(data["issued_on"], "issue date") if data.get("issued_on") else None,
                    "expires_on": _date(data["expires_on"], "expiry date") if data.get("expires_on") else None,
                    "notes": str(data.get("notes") or "")[:1000], "updated_at": _stamp()}
    if upload:
        name, content, ctype = upload
        if not content:
            raise ServiceError("The file is empty.")
        if len(content) > MAX_FILE_BYTES:
            raise ServiceError("Files up to 15 MB.")
        if ctype not in ALLOWED_TYPES:
            raise ServiceError("Upload a PDF, Word document, PNG or JPG.")
        safe = re.sub(r"[^A-Za-z0-9._-]+", "_", name or "document")[-80:]
        key = f"legal/{int(db.utcnow().timestamp() * 1000)}_{safe}"
        storage.put(key, content, ctype)
        fields |= {"storage_key": key, "file_name": safe, "content_type": ctype}
    if doc_id:
        if not db.fetch_one("SELECT id FROM legal_documents WHERE id = ?", (doc_id,)):
            raise ServiceError("Document not found.", 404)
        db.update("legal_documents", doc_id, fields)
    else:
        doc_id = db.insert("legal_documents", fields | {"uploaded_by": actor, "created_at": _stamp()})
    db.audit(actor, "legal_document_saved", "legal_document", doc_id, {"title": title})
    return db.fetch_one("SELECT * FROM legal_documents WHERE id = ?", (doc_id,))  # type: ignore[return-value]


def delete_document(doc_id: int, *, actor: str) -> None:
    db.execute("DELETE FROM legal_documents WHERE id = ?", (doc_id,))
    db.audit(actor, "legal_document_deleted", "legal_document", doc_id)


def summary() -> dict:
    """Counts for the Admin dashboard."""
    today = date.today()
    items = calendar_items()
    docs = documents()
    return {
        "overdue": [i for i in items if i["state"] == "overdue"],
        "due_soon": [i for i in items if i["state"] == "due_soon"],
        "next": [i for i in items if i["state"] in {"upcoming", "due_soon"}][:5],
        "expiring": [d for d in docs if d["expiry_state"] in {"expiring", "expired"}],
        "has_calendar": bool(items),
        "today": today.isoformat(),
    }
