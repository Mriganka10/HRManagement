"""Onboarding list → candidate onboarding portal → document checks → background verification → employee.

How it works
1. HR builds the onboarding list: candidates from the Selected box (resume drive or careers
   portal) or added by hand with their resume.
2. "Initiate onboarding" creates a profile for each candidate from the resume (name, surname,
   education, skills, experience, certifications) and emails a temporary onboarding user ID
   (``KZO1001`` …) and password with a link to ``/onboarding``. These credentials only open the
   onboarding portal; the employee user ID is issued at the very end.
3. In the portal the candidate (a) checks and edits the profile and presses OK, (b) uploads
   each document in its fixed format and size (a tile turns green when accepted), (c) fills the
   KYC form. Then the onboarding is complete.
4. HR verifies every document (or rejects one with a reason, which asks the candidate to upload
   it again), sends the profile for background verification, records the result, and when it
   is cleared clicks "Create employee": the employee record, account (``KZE…``) and salary
   structure are created and the employee credentials are emailed.

The careers-portal onboarding form (services/onboarding.py) keeps working unchanged.
"""
from __future__ import annotations

import re
from datetime import date, timedelta
from typing import Any

from .. import auth, db, i18n, notifications, pipeline, storage
from ..roles import get_role
from ..settings import get_settings
from . import ServiceError
from .onboarding import ACCOUNT_RE, IFSC_RE, PAN_RE, offer_details, prefill_from_resume

LOGIN_PREFIX = "KZO"
AADHAAR_RE = re.compile(r"^\d{12}$")
PIN_RE = re.compile(r"^\d{6}$")

# Statuses of an onboarding case, in order.
LISTED, INVITED, SUBMITTED, REUPLOAD, BGV, BGV_CLEARED, BGV_FAILED, HIRED, WITHDRAWN = (
    "listed", "invited", "submitted", "reupload", "bgv", "bgv_cleared", "bgv_failed", "hired", "withdrawn")
STATUS_LABELS = {
    LISTED: "Listed – not started", INVITED: "Onboarding in progress", SUBMITTED: "Submitted – verify documents",
    REUPLOAD: "Waiting for re-upload", BGV: "Background verification", BGV_CLEARED: "BGV cleared – create employee",
    BGV_FAILED: "BGV failed", HIRED: "Employee created", WITHDRAWN: "Withdrawn",
}
CANDIDATE_CAN_SIGN_IN = (INVITED, SUBMITTED, REUPLOAD, BGV, BGV_CLEARED)

KB = 1024
# Every document the candidate uploads: accepted formats and the largest file allowed.
DOCUMENTS: list[dict[str, Any]] = [
    {"key": "photo", "label": "Passport-size photo", "formats": ["jpg"], "max_kb": 500, "required": True,
     "hint": "Recent colour photo on a plain background. JPG only."},
    {"key": "aadhaar", "label": "Aadhaar card", "formats": ["pdf", "jpg"], "max_kb": 2048, "required": True,
     "hint": "Front and back in one file."},
    {"key": "pan", "label": "PAN card", "formats": ["pdf", "jpg"], "max_kb": 2048, "required": True, "hint": "Clear copy of the PAN card."},
    {"key": "bank", "label": "Bank account details", "formats": ["pdf", "jpg"], "max_kb": 2048, "required": True,
     "hint": "Cancelled cheque or passbook / statement page showing your name, account number and IFSC."},
    {"key": "class10_certificate", "label": "10th certificate", "formats": ["pdf"], "max_kb": 2048, "required": True, "hint": "Board pass certificate."},
    {"key": "class10_marksheet", "label": "10th marksheet", "formats": ["pdf"], "max_kb": 2048, "required": True, "hint": "Board marksheet."},
    {"key": "class12_certificate", "label": "12th certificate", "formats": ["pdf"], "max_kb": 2048, "required": True, "hint": "Board pass certificate."},
    {"key": "class12_marksheet", "label": "12th marksheet", "formats": ["pdf"], "max_kb": 2048, "required": True, "hint": "Board marksheet."},
    {"key": "graduation_certificate", "label": "Graduation certificate", "formats": ["pdf"], "max_kb": 2048, "required": True,
     "hint": "Degree or provisional certificate."},
    {"key": "graduation_marksheets", "label": "Graduation marksheets", "formats": ["pdf"], "max_kb": 5120, "required": True,
     "hint": "All semester / year marksheets merged into one PDF."},
    {"key": "employment_certificate", "label": "Employment certificate", "formats": ["pdf"], "max_kb": 5120, "required": "experience",
     "hint": "Experience or relieving letter from your last employer. Needed if you have work experience."},
]
DOC_BY_KEY = {d["key"]: d for d in DOCUMENTS}
# Document names inside Arabic emails (the portal itself is translated by the i18n pack).
DOC_LABELS_AR = {
    "photo": "صورة بحجم جواز السفر", "aadhaar": "بطاقة آدهار", "pan": "بطاقة PAN", "bank": "بيانات الحساب البنكي",
    "class10_certificate": "شهادة الصف العاشر", "class10_marksheet": "كشف درجات الصف العاشر",
    "class12_certificate": "شهادة الصف الثاني عشر", "class12_marksheet": "كشف درجات الصف الثاني عشر",
    "graduation_certificate": "شهادة التخرج", "graduation_marksheets": "كشوف درجات التخرج", "employment_certificate": "شهادة الخبرة",
}
MAGIC = {"pdf": (b"%PDF",), "jpg": (b"\xff\xd8\xff",)}
CONTENT_TYPES = {"pdf": "application/pdf", "jpg": "image/jpeg"}

PROFILE_TEXT = ("first_name", "last_name", "phone")
KYC_FIELDS = {
    # personal
    "date_of_birth": "Date of birth", "gender": "Gender", "blood_group": "Blood group", "marital_status": "Marital status",
    "father_name": "Father's / guardian's name", "nationality": "Nationality",
    "current_address": "Current address", "permanent_address": "Permanent address", "pin_code": "PIN code",
    "emergency_contact_name": "Emergency contact name", "emergency_contact_relation": "Relation",
    "emergency_contact_phone": "Emergency contact phone",
    "aadhaar_number": "Aadhaar number", "pan_number": "PAN", "bank_name": "Bank name",
    "bank_account_name": "Account holder name", "bank_account_number": "Bank account number", "bank_ifsc": "IFSC",
    # professional
    "total_experience_years": "Total experience (years)", "last_employer": "Current / last employer",
    "last_designation": "Current / last designation", "notice_period_days": "Notice period (days)",
    "uan_number": "UAN (PF)", "linkedin": "LinkedIn",
}
KYC_REQUIRED = ("date_of_birth", "gender", "father_name", "nationality", "current_address", "permanent_address", "pin_code",
                "emergency_contact_name", "emergency_contact_relation", "emergency_contact_phone", "aadhaar_number",
                "pan_number", "bank_name", "bank_account_name", "bank_account_number", "bank_ifsc")


# ---- helpers ---------------------------------------------------------------------------------

def _case(case_id: int) -> dict:
    row = db.fetch_one("SELECT * FROM onboarding_cases WHERE id = ?", (case_id,))
    if not row:
        raise ServiceError("Onboarding record not found.", 404)
    return row


def _docs(case_id: int) -> dict[str, dict]:
    rows = db.fetch_all("SELECT * FROM onboarding_documents WHERE case_id = ?", (case_id,))
    return {r["doc_key"]: r for r in rows}


def _split_name(full_name: str) -> tuple[str, str]:
    parts = (full_name or "").strip().split()
    if not parts:
        return "", ""
    return parts[0], " ".join(parts[1:])


def _full_name(profile: dict, fallback: str = "") -> str:
    return " ".join(p for p in (profile.get("first_name", "").strip(), profile.get("last_name", "").strip()) if p) or fallback


def _has_experience(case: dict) -> bool:
    profile = case.get("profile") or {}
    kyc = case.get("kyc") or {}
    try:
        years = float(kyc.get("total_experience_years") or 0)
    except ValueError:
        years = 0
    return bool(profile.get("experience")) or years > 0


def required(case: dict, spec: dict) -> bool:
    return spec["required"] is True or (spec["required"] == "experience" and _has_experience(case))


def _next_login_id() -> str:
    rows = db.fetch_all("SELECT login_id FROM onboarding_cases WHERE login_id LIKE ?", (f"{LOGIN_PREFIX}%",))
    numbers = [int(r["login_id"][3:]) for r in rows if (r["login_id"] or "")[3:].isdigit()]
    return f"{LOGIN_PREFIX}{max(numbers, default=1000) + 1}"


def _mask_aadhaar(number: str) -> str:
    digits = re.sub(r"\D", "", number or "")
    return f"XXXX-XXXX-{digits[-4:]}" if len(digits) >= 4 else ""


def _stamp() -> str:
    return db.now_iso()


# ---- the onboarding list (HR) ---------------------------------------------------------------

def available_candidates() -> list[dict]:
    """Selected candidates who are not on the onboarding list yet and are not employees."""
    rows = db.fetch_all(
        "SELECT a.id, a.full_name, a.email, a.role_key, a.role_title, a.source, a.ats_score, a.test_percent, a.interview_score, a.updated_at "
        "FROM applications a WHERE a.stage = ? AND NOT EXISTS (SELECT 1 FROM onboarding_cases c WHERE c.application_id = a.id AND c.status <> ?) "
        "AND NOT EXISTS (SELECT 1 FROM employees e WHERE e.email = a.email) ORDER BY a.updated_at DESC",
        (pipeline.SELECTED, WITHDRAWN))
    for row in rows:
        old = db.fetch_one("SELECT status FROM onboarding WHERE application_id = ?", (row["id"],))
        row["careers_form"] = old["status"] if old else ""
    return [r for r in rows if r["careers_form"] in ("", "pending")]


def add_from_applications(application_ids: list[int], *, actor: str) -> dict:
    added, skipped = 0, []
    for app_id in dict.fromkeys(int(i) for i in application_ids or []):
        app = db.application(app_id)
        if not app or app["stage"] != pipeline.SELECTED:
            skipped.append(f"#{app_id}: not in the Selected stage")
            continue
        if db.fetch_one("SELECT id FROM onboarding_cases WHERE application_id = ? AND status <> ?", (app_id, WITHDRAWN)):
            skipped.append(f"{app['full_name']}: already on the list")
            continue
        _insert_case(full_name=app["full_name"], email=app["email"], role_key=app["role_key"], role_title=app["role_title"],
                     application_id=app_id, resume_key=app.get("resume_path") or "", resume_name=app.get("resume_name") or "",
                     actor=actor)
        added += 1
    return {"added": added, "skipped": skipped}


def add_manual(*, full_name: str, email: str, role_key: str, resume: tuple[str, bytes] | None, actor: str) -> dict:
    email = db.normalize_email(email)
    full_name = (full_name or "").strip()
    if not full_name:
        raise ServiceError("Enter the candidate's name.")
    if not auth.valid_email(email):
        raise ServiceError("Enter a valid email address.")
    role = get_role(role_key)
    if not role:
        raise ServiceError("Choose the job opening.")
    if db.fetch_one("SELECT id FROM onboarding_cases WHERE email = ? AND status <> ?", (email, WITHDRAWN)):
        raise ServiceError("This candidate is already on the onboarding list.", 409)
    if db.fetch_one("SELECT id FROM employees WHERE email = ?", (email,)):
        raise ServiceError("An employee with this email already exists.", 409)
    resume_key, resume_name = "", ""
    if resume and resume[1]:
        name, data = resume
        ext = name.rsplit(".", 1)[-1].lower() if "." in name else ""
        if ext not in {"pdf", "docx", "txt", "md"}:
            raise ServiceError("Resume must be a PDF, DOCX, TXT or MD file.")
        if len(data) > 5 * 1024 * KB:
            raise ServiceError("Resume must be 5 MB or smaller.")
        resume_key, resume_name = storage.put(storage.new_key("onboarding/resumes", name), data), name
    case_id = _insert_case(full_name=full_name, email=email, role_key=role.key, role_title=role.title, application_id=None,
                           resume_key=resume_key, resume_name=resume_name, actor=actor)
    return detail(case_id)


def _insert_case(*, full_name: str, email: str, role_key: str, role_title: str, application_id: int | None,
                 resume_key: str, resume_name: str, actor: str) -> int:
    stamp = _stamp()
    offer = offer_details({"role_key": role_key, "role_title": role_title})
    case_id = db.insert("onboarding_cases", {
        "application_id": application_id, "role_key": role_key, "role_title": role_title, "email": db.normalize_email(email),
        "full_name": full_name, "status": LISTED, "resume_key": resume_key, "resume_name": resume_name,
        "profile": {}, "kyc": {}, "offer": offer, "created_by": actor, "created_at": stamp, "updated_at": stamp,
    })
    db.audit(actor, "onboarding_listed", "onboarding_case", case_id, {"email": email})
    return case_id


def initiate(case_ids: list[int], *, actor: str) -> dict:
    """Create each candidate's profile from the resume and email the onboarding credentials."""
    started, skipped = [], []
    for case_id in dict.fromkeys(int(i) for i in case_ids or []):
        case = db.fetch_one("SELECT * FROM onboarding_cases WHERE id = ?", (case_id,))
        if not case or case["status"] != LISTED:
            skipped.append(case["full_name"] if case else f"#{case_id}")
            continue
        profile = build_profile(case)
        password = auth.temporary_password()
        for _ in range(5):
            login_id = _next_login_id()
            try:
                changed = db.update("onboarding_cases", case_id, {
                    "status": INVITED, "profile": profile, "login_id": login_id, "password_hash": auth.hash_password(password),
                    "session_version": 1, "failed_logins": 0, "invited_at": _stamp(), "updated_at": _stamp(),
                }, where="status = ?", params=(LISTED,))
                break
            except Exception:  # noqa: BLE001 - login ID taken by a parallel request: take the next one
                changed = 0
                continue
        if not changed:
            skipped.append(case["full_name"])
            continue
        _send_invite(case, login_id, password, profile)
        db.audit(actor, "onboarding_initiated", "onboarding_case", case_id, {"login_id": login_id})
        started.append(case["full_name"])
    return {"started": len(started), "names": started, "skipped": skipped}


def build_profile(case: dict) -> dict:
    """Profile prefilled from the resume: name, surname, contact, education, skills, experience, certifications."""
    source = {"full_name": case["full_name"], "phone": "", "resume_path": case.get("resume_key") or ""}
    if case.get("application_id"):
        app = db.application(int(case["application_id"])) or {}
        source.update({"phone": app.get("phone") or "", "resume_path": app.get("resume_path") or source["resume_path"]})
    data = prefill_from_resume(source)
    first, last = _split_name(data.get("full_name") or case["full_name"])
    return {"first_name": first, "last_name": last, "email": case["email"], "phone": data.get("phone", ""),
            "education": data.get("education", []), "skills": data.get("skills", []),
            "experience": data.get("experience", []), "certifications": data.get("certifications", []),
            "linkedin": data.get("linkedin", "")}


def _send_invite(case: dict, login_id: str, password: str, profile: dict) -> None:
    notifications.send_template("onboarding_invite", case["email"], application_id=case.get("application_id"),
                                name=profile.get("first_name") or case["full_name"].split(" ")[0], role=case["role_title"],
                                login_id=login_id, password=password)


def resend_credentials(case_id: int, *, actor: str) -> dict:
    case = _case(case_id)
    if case["status"] not in CANDIDATE_CAN_SIGN_IN or not case.get("login_id"):
        raise ServiceError("Onboarding is not open for this candidate.", 409)
    password = auth.temporary_password()
    db.update("onboarding_cases", case_id, {"password_hash": auth.hash_password(password), "failed_logins": 0, "locked_until": None,
                                             "session_version": int(case.get("session_version") or 1) + 1, "updated_at": _stamp()})
    _send_invite(case, case["login_id"], password, case.get("profile") or {})
    db.audit(actor, "onboarding_credentials_resent", "onboarding_case", case_id)
    return detail(case_id)


def update_offer(case_id: int, raw: dict, *, actor: str) -> dict:
    case = _case(case_id)
    if case["status"] in (HIRED, WITHDRAWN):
        raise ServiceError("This onboarding is closed.", 409)
    offer = _clean_offer(raw, case.get("offer") or {})
    db.update("onboarding_cases", case_id, {"offer": offer, "updated_at": _stamp()})
    db.audit(actor, "onboarding_offer_updated", "onboarding_case", case_id)
    return detail(case_id)


def _clean_offer(raw: dict, current: dict) -> dict:
    offer = dict(current)
    for key in ("designation", "department", "work_location", "employment_type", "date_of_joining"):
        if key in raw:
            offer[key] = str(raw.get(key) or "").strip()[:120]
    if "annual_ctc" in raw:
        try:
            offer["annual_ctc"] = max(0.0, float(raw.get("annual_ctc") or 0))
        except (TypeError, ValueError):
            raise ServiceError("Annual CTC must be a number.") from None
    if offer.get("date_of_joining"):
        try:
            date.fromisoformat(offer["date_of_joining"])
        except ValueError:
            raise ServiceError("Date of joining must be a date (YYYY-MM-DD).") from None
    return offer


def remove(case_id: int, *, actor: str) -> dict:
    """Not started yet → removed from the list. Started → withdrawn (sign-in stops working)."""
    case = _case(case_id)
    if case["status"] == HIRED:
        raise ServiceError("The employee has already been created.", 409)
    if case["status"] == LISTED:
        db.execute("DELETE FROM onboarding_cases WHERE id = ?", (case_id,))
        db.audit(actor, "onboarding_removed", "onboarding_case", case_id)
        return {"removed": True}
    db.update("onboarding_cases", case_id, {"status": WITHDRAWN, "session_version": int(case.get("session_version") or 1) + 1,
                                             "updated_at": _stamp()})
    db.audit(actor, "onboarding_withdrawn", "onboarding_case", case_id)
    return {"removed": False, "withdrawn": True}


# ---- what HR sees ---------------------------------------------------------------------------

def _doc_rows(case: dict, docs: dict[str, dict], *, for_hr: bool) -> list[dict]:
    rows = []
    for spec in DOCUMENTS:
        doc = docs.get(spec["key"])
        rows.append({
            "key": spec["key"], "label": spec["label"], "formats": spec["formats"], "max_kb": spec["max_kb"], "hint": spec["hint"],
            "required": required(case, spec), "status": doc["status"] if doc else "missing",
            "file_name": doc["file_name"] if doc else "", "size_bytes": doc["size_bytes"] if doc else 0,
            "note": doc["note"] if doc else "", "uploaded_at": doc["uploaded_at"] if doc else None,
            **({"reviewed_by": doc["reviewed_by"], "reviewed_at": doc["reviewed_at"]} if for_hr and doc else {}),
        })
    return rows


def _summary(case: dict, docs: dict[str, dict]) -> dict:
    needed = [d for d in DOCUMENTS if required(case, d)]
    return {
        "id": case["id"], "full_name": _full_name(case.get("profile") or {}, case["full_name"]), "email": case["email"],
        "role_key": case["role_key"], "role_title": case["role_title"], "application_id": case.get("application_id"),
        "status": case["status"], "status_label": STATUS_LABELS.get(case["status"], case["status"]), "login_id": case.get("login_id") or "",
        "step": candidate_step(case, docs) if case["status"] in CANDIDATE_CAN_SIGN_IN else "",
        "documents_uploaded": sum(1 for d in needed if d["key"] in docs and docs[d["key"]]["status"] != "rejected"),
        "documents_verified": sum(1 for d in needed if d["key"] in docs and docs[d["key"]]["status"] == "verified"),
        "documents_required": len(needed), "invited_at": case.get("invited_at"), "kyc_submitted_at": case.get("kyc_submitted_at"),
        "bgv_sent_at": case.get("bgv_sent_at"), "employee_code": case.get("employee_code") or "", "updated_at": case["updated_at"],
        "has_photo": "photo" in docs,
    }


def overview() -> dict:
    cases = db.fetch_all("SELECT * FROM onboarding_cases WHERE status <> ? ORDER BY id DESC", (WITHDRAWN,))
    rows = [_summary(c, _docs(c["id"])) for c in cases]
    counts: dict[str, int] = {}
    for r in rows:
        counts[r["status"]] = counts.get(r["status"], 0) + 1
    from ..roles import all_roles

    return {"cases": rows, "counts": counts, "available": available_candidates(), "documents": DOCUMENTS,
            "statuses": STATUS_LABELS, "roles": [{"key": r.key, "title": r.title} for r in all_roles(include_closed=True)]}


def detail(case_id: int) -> dict:
    case = _case(case_id)
    docs = _docs(case_id)
    kyc = dict(case.get("kyc") or {})
    return {**_summary(case, docs), "profile": case.get("profile") or {}, "kyc": kyc, "offer": case.get("offer") or {},
            "documents": _doc_rows(case, docs, for_hr=True), "resume_name": case.get("resume_name") or "",
            "profile_confirmed_at": case.get("profile_confirmed_at"), "documents_submitted_at": case.get("documents_submitted_at"),
            "bgv_sent_to": case.get("bgv_sent_to") or "", "bgv_note": case.get("bgv_note") or "",
            "bgv_decided_at": case.get("bgv_decided_at"), "completed_at": case.get("completed_at"),
            "all_verified": all(docs.get(d["key"], {}).get("status") == "verified" for d in DOCUMENTS if required(case, d))}


def document_file(case_id: int, doc_key: str) -> tuple[str, bytes, str]:
    doc = db.fetch_one("SELECT * FROM onboarding_documents WHERE case_id = ? AND doc_key = ?", (case_id, doc_key))
    if not doc:
        raise ServiceError("Document not found.", 404)
    return doc["file_name"], storage.get(doc["storage_key"]), doc["content_type"]


# ---- document checks (HR) -------------------------------------------------------------------

def verify_document(case_id: int, doc_key: str, *, actor: str) -> dict:
    case = _case(case_id)
    if case["status"] not in (SUBMITTED, REUPLOAD, BGV):
        raise ServiceError("Documents can be verified after the candidate submits the onboarding forms.", 409)
    doc = db.fetch_one("SELECT * FROM onboarding_documents WHERE case_id = ? AND doc_key = ?", (case_id, doc_key))
    if not doc:
        raise ServiceError("This document has not been uploaded.", 404)
    db.update("onboarding_documents", doc["id"], {"status": "verified", "note": "", "reviewed_by": actor, "reviewed_at": _stamp()})
    db.audit(actor, "onboarding_document_verified", "onboarding_case", case_id, {"document": doc_key})
    return detail(case_id)


def verify_all(case_id: int, *, actor: str) -> dict:
    case = _case(case_id)
    if case["status"] not in (SUBMITTED, REUPLOAD, BGV):
        raise ServiceError("Documents can be verified after the candidate submits the onboarding forms.", 409)
    stamp = _stamp()
    db.execute("UPDATE onboarding_documents SET status = 'verified', note = '', reviewed_by = ?, reviewed_at = ? "
               "WHERE case_id = ? AND status = 'uploaded'", (actor, stamp, case_id))
    db.audit(actor, "onboarding_documents_verified", "onboarding_case", case_id)
    return detail(case_id)


def reject_document(case_id: int, doc_key: str, reason: str, *, actor: str) -> dict:
    case = _case(case_id)
    reason = (reason or "").strip()[:300]
    if not reason:
        raise ServiceError("Tell the candidate what is wrong with the document.")
    if case["status"] not in (SUBMITTED, REUPLOAD, BGV):
        raise ServiceError("Documents can be checked after the candidate submits the onboarding forms.", 409)
    doc = db.fetch_one("SELECT * FROM onboarding_documents WHERE case_id = ? AND doc_key = ?", (case_id, doc_key))
    if not doc:
        raise ServiceError("This document has not been uploaded.", 404)
    db.update("onboarding_documents", doc["id"], {"status": "rejected", "note": reason, "reviewed_by": actor, "reviewed_at": _stamp()})
    if case["status"] in (SUBMITTED, BGV):
        db.update("onboarding_cases", case_id, {"status": REUPLOAD, "updated_at": _stamp()})
    notifications.send_template("onboarding_reupload", case["email"], application_id=case.get("application_id"),
                                name=(case.get("profile") or {}).get("first_name") or case["full_name"].split(" ")[0],
                                document={"en": DOC_BY_KEY[doc_key]["label"], "ar": DOC_LABELS_AR.get(doc_key, DOC_BY_KEY[doc_key]["label"])},
                                reason=reason, login_id=case.get("login_id") or "")
    db.audit(actor, "onboarding_document_rejected", "onboarding_case", case_id, {"document": doc_key, "reason": reason})
    return detail(case_id)


# ---- background verification and employee creation (HR) ----------------------------------

def send_for_bgv(case_id: int, *, agency_email: str, note: str, actor: dict) -> dict:
    case = _case(case_id)
    if case["status"] not in (SUBMITTED, BGV_FAILED):
        raise ServiceError("Background verification can start once the candidate has submitted everything and no re-upload is pending.", 409)
    info = detail(case_id)
    if not info["all_verified"]:
        raise ServiceError("Verify every required document first.", 409)
    agency_email = db.normalize_email(agency_email or "")
    if agency_email and not auth.valid_email(agency_email):
        raise ServiceError("Enter a valid email address for the verification agency.")
    sent_to = ""
    if agency_email:
        attachments, total, too_big = [], 0, False
        for doc in db.fetch_all("SELECT * FROM onboarding_documents WHERE case_id = ? ORDER BY id", (case_id,)):
            data = storage.get(doc["storage_key"])
            total += len(data)
            if total > 9 * 1024 * KB:  # stay under common 10 MB email limits
                too_big = True
                break
            attachments.append((f"{doc['doc_key']}_{doc['file_name']}", data, doc["content_type"]))
        if too_big:
            attachments = []
        notifications.send(notifications.render(
            "bgv_request", agency_email, lang="en", attachments=tuple(attachments), candidate=info["full_name"],
            role=case["role_title"], sender=actor.get("full_name") or "HR", table_html=_bgv_table(info),
            note=(note or "").strip()[:1000],
            attached="The candidate's documents are attached." if attachments else
            "The documents are too large to attach; HR will share them separately."), application_id=case.get("application_id"))
        sent_to = agency_email
    db.update("onboarding_cases", case_id, {"status": BGV, "bgv_sent_at": _stamp(), "bgv_sent_to": sent_to,
                                             "bgv_note": (note or "").strip()[:1000], "updated_at": _stamp()})
    db.audit(actor["user_id"], "onboarding_bgv_sent", "onboarding_case", case_id, {"agency": sent_to})
    return detail(case_id)


def _bgv_table(info: dict) -> str:
    import html as _html

    kyc, profile = info["kyc"], info["profile"]
    rows = [("Name", info["full_name"]), ("Email", info["email"]), ("Phone", profile.get("phone", "")),
            ("Date of birth", kyc.get("date_of_birth", "")), ("Father's / guardian's name", kyc.get("father_name", "")),
            ("Current address", kyc.get("current_address", "")), ("Permanent address", kyc.get("permanent_address", "")),
            ("Aadhaar", kyc.get("aadhaar_masked", "")), ("PAN", kyc.get("pan_number", "")),
            ("Last employer", kyc.get("last_employer", "")), ("Last designation", kyc.get("last_designation", "")),
            ("Education", "; ".join(f"{e.get('degree', '')} {e.get('institution', '')} {e.get('year', '')}".strip()
                                    for e in profile.get("education", [])))]
    cells = "".join(f"<tr><td style='padding:5px 12px 5px 0;color:#5b6b73;vertical-align:top'>{_html.escape(k)}</td>"
                    f"<td style='padding:5px 0'>{_html.escape(str(v or '—'))}</td></tr>" for k, v in rows)
    return f"<table style='border-collapse:collapse;font-size:14px'>{cells}</table>"


def record_bgv(case_id: int, *, cleared: bool, note: str, actor: str) -> dict:
    case = _case(case_id)
    if case["status"] != BGV:
        raise ServiceError("This candidate is not in background verification.", 409)
    if not cleared and not (note or "").strip():
        raise ServiceError("Add a short note on why the verification failed.")
    status = BGV_CLEARED if cleared else BGV_FAILED
    db.update("onboarding_cases", case_id, {"status": status, "bgv_decided_at": _stamp(), "updated_at": _stamp(),
                                             "bgv_note": "\n".join(p for p in (case.get("bgv_note") or "", (note or "").strip()[:1000]) if p)},
              where="status = ?", params=(BGV,))
    db.audit(actor, "onboarding_bgv_cleared" if cleared else "onboarding_bgv_failed", "onboarding_case", case_id)
    return detail(case_id)


def create_employee(case_id: int, raw_offer: dict, *, actor: dict) -> dict:
    """BGV cleared → employee record, employee account (KZE…), salary structure, credentials email."""
    from .onboarding import create_employee_from_onboarding

    case = _case(case_id)
    if case["status"] != BGV_CLEARED:
        raise ServiceError("Create the employee after background verification is cleared.", 409)
    offer = _clean_offer(raw_offer or {}, case.get("offer") or {})
    if not offer.get("date_of_joining"):
        raise ServiceError("Enter the date of joining.")
    if float(offer.get("annual_ctc") or 0) <= 0:
        raise ServiceError("Enter the annual CTC.")
    # Claim the case so a double click cannot create two employees.
    if not db.update("onboarding_cases", case_id, {"status": "processing", "offer": offer, "updated_at": _stamp()},
                     where="status = ?", params=(BGV_CLEARED,)):
        raise ServiceError("This employee is already being created.", 409)
    profile, kyc = case.get("profile") or {}, case.get("kyc") or {}
    form = {
        "full_name": _full_name(profile, case["full_name"]), "phone": profile.get("phone", ""),
        "date_of_birth": kyc.get("date_of_birth", ""), "gender": kyc.get("gender", ""), "blood_group": kyc.get("blood_group", ""),
        "address": kyc.get("current_address", ""), "emergency_contact_name": kyc.get("emergency_contact_name", ""),
        "emergency_contact_relation": kyc.get("emergency_contact_relation", ""), "emergency_contact_phone": kyc.get("emergency_contact_phone", ""),
        "pan_number": kyc.get("pan_number", ""), "bank_account_name": kyc.get("bank_account_name", ""),
        "bank_account_number": kyc.get("bank_account_number", ""), "bank_ifsc": kyc.get("bank_ifsc", ""),
        "linkedin": kyc.get("linkedin") or profile.get("linkedin", ""), "skills": profile.get("skills", []),
        "education": profile.get("education", []), "experience": profile.get("experience", []),
        "certifications": profile.get("certifications", []),
    }
    app = {"id": case.get("application_id"), "email": case["email"], "role_title": case["role_title"], "role_key": case["role_key"]}
    try:
        employee, account, password = create_employee_from_onboarding(app, form, offer)
    except Exception:
        db.update("onboarding_cases", case_id, {"status": BGV_CLEARED})
        raise
    _copy_documents(case_id, employee)
    db.update("onboarding_cases", case_id, {"status": HIRED, "employee_id": employee["id"], "employee_code": employee["employee_code"],
                                             "session_version": int(case.get("session_version") or 1) + 1,
                                             "completed_at": case.get("completed_at") or _stamp(), "updated_at": _stamp()})
    i18n.remember(i18n.lang_for_email(case["email"]), account_id=account["id"])
    if case.get("application_id"):
        app_id = int(case["application_id"])
        if db.transition_stage(app_id, (pipeline.SELECTED,), pipeline.HIRED):
            db.add_event(app_id, "hired", actor=actor["user_id"], from_stage=pipeline.SELECTED, to_stage=pipeline.HIRED,
                         detail={"employee_code": employee["employee_code"], "via": "onboarding_list"})
    delivery = notifications.deliver(notifications.render(
        "welcome_credentials", case["email"], name=form["full_name"].split(" ")[0], employee_code=employee["employee_code"],
        user_id=account["user_id"], password=password), application_id=case.get("application_id"))
    db.audit(actor["user_id"], "onboarding_employee_created", "onboarding_case", case_id,
             {"employee_code": employee["employee_code"], "email_sent": delivery["sent"]})
    return {**detail(case_id), "employee_id": employee["id"], "credentials_email": delivery}


def _copy_documents(case_id: int, employee: dict) -> None:
    """The verified onboarding documents appear under the employee's Documents."""
    for doc in db.fetch_all("SELECT * FROM onboarding_documents WHERE case_id = ? ORDER BY id", (case_id,)):
        spec = DOC_BY_KEY.get(doc["doc_key"], {"label": doc["doc_key"]})
        db.insert("documents", {"employee_id": employee["id"], "kind": "onboarding", "title": spec["label"],
                                "storage_key": doc["storage_key"], "content_type": doc["content_type"], "created_at": db.now_iso()})


# ---- candidate onboarding portal ----------------------------------------------------------

def login(login_id: str, password: str) -> dict:
    cfg = get_settings()
    login_id = (login_id or "").strip().upper()
    case = db.fetch_one("SELECT * FROM onboarding_cases WHERE UPPER(login_id) = ?", (login_id,)) if login_id else None
    generic = ServiceError("Onboarding user ID or password is incorrect.", 401)
    if not case or not case.get("password_hash"):
        auth.verify_password(password or "", auth.hash_password("timing-equaliser"))
        raise generic
    locked_until = db.parse_time(case.get("locked_until"))
    if locked_until and locked_until > db.utcnow():
        raise ServiceError("Too many failed attempts. Try again later or ask HR to resend your login.", 423)
    password = password or ""
    if not (auth.verify_password(password, case["password_hash"]) or auth.verify_password(password.strip(), case["password_hash"])):
        failures = int(case.get("failed_logins") or 0) + 1
        fields: dict[str, Any] = {"failed_logins": failures}
        if failures >= cfg.login_max_failures:
            fields = {"failed_logins": 0, "locked_until": (db.utcnow() + timedelta(minutes=cfg.login_lock_minutes)).isoformat()}
        db.update("onboarding_cases", case["id"], fields)
        raise generic
    if case["status"] == HIRED:
        raise ServiceError("Your onboarding is complete. Sign in to the employee portal with the employee user ID HR emailed you.", 403)
    if case["status"] not in CANDIDATE_CAN_SIGN_IN:
        raise ServiceError("This onboarding login is no longer active. Contact HR.", 403)
    db.update("onboarding_cases", case["id"], {"failed_logins": 0, "locked_until": None, "last_login_at": _stamp()})
    return _case(case["id"])


def session_case(payload: dict | None) -> dict | None:
    if not payload or payload.get("k") != "onb":
        return None
    case = db.fetch_one("SELECT * FROM onboarding_cases WHERE id = ?", (int(payload.get("sub") or 0),))
    if not case or case["status"] not in CANDIDATE_CAN_SIGN_IN or int(case.get("session_version") or 0) != int(payload.get("v") or -1):
        return None
    return case


def candidate_step(case: dict, docs: dict[str, dict] | None = None) -> str:
    docs = _docs(case["id"]) if docs is None else docs
    if not case.get("profile_confirmed_at"):
        return "profile"
    missing = [d for d in DOCUMENTS if required(case, d) and (d["key"] not in docs or docs[d["key"]]["status"] == "rejected")]
    if missing or not case.get("documents_submitted_at") or case["status"] == REUPLOAD:
        return "documents"
    if not case.get("kyc_submitted_at"):
        return "kyc"
    return "done"


def candidate_state(case: dict) -> dict:
    docs = _docs(case["id"])
    kyc = {k: v for k, v in (case.get("kyc") or {}).items() if k != "aadhaar_number"}
    return {
        "case": {"login_id": case["login_id"], "full_name": _full_name(case.get("profile") or {}, case["full_name"]), "email": case["email"],
                 "role_title": case["role_title"], "status": case["status"], "status_label": STATUS_LABELS.get(case["status"], "")},
        "step": candidate_step(case, docs), "profile": case.get("profile") or {}, "kyc": kyc,
        "documents": _doc_rows(case, docs, for_hr=False), "kyc_fields": KYC_FIELDS, "kyc_required": KYC_REQUIRED,
        "profile_confirmed_at": case.get("profile_confirmed_at"), "documents_submitted_at": case.get("documents_submitted_at"),
        "kyc_submitted_at": case.get("kyc_submitted_at"),
    }


def _list(value: Any, limit: int, size: int) -> list[str]:
    if isinstance(value, str):
        value = re.split(r"[,\n]", value)
    return [str(v).strip()[:size] for v in (value or []) if str(v).strip()][:limit]


def _rows(value: Any, fields: tuple[str, ...], limit: int = 10) -> list[dict]:
    rows = []
    for row in (value if isinstance(value, list) else [])[:limit]:
        if not isinstance(row, dict):
            continue
        item = {f: str(row.get(f) or "").strip()[:200] for f in fields}
        if "highlights" in row:
            item["highlights"] = _list(row.get("highlights"), 6, 300)
        if any(item.get(f) for f in fields):
            rows.append(item)
    return rows


def save_profile(case: dict, raw: dict, *, confirm: bool) -> dict:
    if case["status"] not in (INVITED, SUBMITTED, REUPLOAD) or case.get("kyc_submitted_at"):
        raise ServiceError("Your profile is with HR now and can no longer be edited here.", 409)
    profile = dict(case.get("profile") or {})
    for key in PROFILE_TEXT:
        profile[key] = str(raw.get(key) or "").strip()[:120]
    profile["skills"] = _list(raw.get("skills"), 40, 60)
    profile["certifications"] = _list(raw.get("certifications"), 15, 200)
    profile["education"] = _rows(raw.get("education"), ("degree", "institution", "year", "score"))
    profile["experience"] = _rows(raw.get("experience"), ("title", "company", "period"))
    errors = []
    if not profile["first_name"]:
        errors.append("Enter your name.")
    if not profile["last_name"]:
        errors.append("Enter your surname.")
    if len(re.sub(r"\D", "", profile.get("phone") or "")) < 10:
        errors.append("Enter a valid phone number.")
    if confirm and not profile["education"]:
        errors.append("Add at least one education entry.")
    if confirm and not profile["skills"]:
        errors.append("Add at least one skill.")
    if errors:
        raise ServiceError(" ".join(errors), 422)
    fields: dict[str, Any] = {"profile": profile, "updated_at": _stamp()}
    if confirm:
        fields["profile_confirmed_at"] = case.get("profile_confirmed_at") or _stamp()
    db.update("onboarding_cases", case["id"], fields)
    return candidate_state(_case(case["id"]))


def upload_document(case: dict, doc_key: str, file_name: str, data: bytes) -> dict:
    spec = DOC_BY_KEY.get(doc_key)
    if not spec:
        raise ServiceError("Unknown document.", 404)
    if not case.get("profile_confirmed_at"):
        raise ServiceError("Confirm your profile first.", 409)
    if case["status"] not in (INVITED, SUBMITTED, REUPLOAD):
        raise ServiceError("Documents are with HR now and can no longer be changed here.", 409)
    existing = db.fetch_one("SELECT * FROM onboarding_documents WHERE case_id = ? AND doc_key = ?", (case["id"], doc_key))
    if existing and existing["status"] == "verified":
        raise ServiceError(f"{spec['label']} is already verified by HR.", 409)
    if case.get("documents_submitted_at") and case["status"] != REUPLOAD and existing:
        raise ServiceError("Your documents are submitted. HR will ask you if something needs to be uploaded again.", 409)
    ext = check_file(spec, file_name, data)
    clean_name = f"{doc_key}.{ext}"
    key = storage.put(storage.new_key(f"onboarding/{case['id']}", clean_name), data, CONTENT_TYPES[ext])
    stamp = _stamp()
    fields = {"file_name": clean_name, "original_name": (file_name or "")[:200], "storage_key": key, "content_type": CONTENT_TYPES[ext],
              "size_bytes": len(data), "status": "uploaded", "note": "", "uploaded_at": stamp, "reviewed_by": "", "reviewed_at": None}
    if existing:
        db.update("onboarding_documents", existing["id"], fields)
        try:
            storage.delete(existing["storage_key"])
        except Exception:  # noqa: BLE001 - an orphaned old file is harmless
            pass
    else:
        db.insert("onboarding_documents", {"case_id": case["id"], "doc_key": doc_key, **fields})
    db.update("onboarding_cases", case["id"], {"updated_at": stamp})
    return candidate_state(_case(case["id"]))


def check_file(spec: dict, file_name: str, data: bytes) -> str:
    """The document's format (by extension *and* content) and size. Returns 'pdf' or 'jpg'."""
    ext = (file_name or "").rsplit(".", 1)[-1].lower() if "." in (file_name or "") else ""
    ext = "jpg" if ext == "jpeg" else ext
    allowed = " or ".join(f.upper() for f in spec["formats"])
    if ext not in spec["formats"]:
        raise ServiceError(f"{spec['label']} must be a {allowed} file.")
    if not data:
        raise ServiceError("The file is empty.")
    if len(data) > spec["max_kb"] * KB:
        limit = f"{spec['max_kb'] // 1024} MB" if spec["max_kb"] >= 1024 else f"{spec['max_kb']} KB"
        raise ServiceError(f"{spec['label']} must be {limit} or smaller.")
    if not any(data.startswith(m) for m in MAGIC[ext]):
        raise ServiceError(f"This file is not a real {ext.upper()} (it may have been renamed). Upload the original {allowed}.")
    return ext


def submit_documents(case: dict) -> dict:
    if not case.get("profile_confirmed_at"):
        raise ServiceError("Confirm your profile first.", 409)
    docs = _docs(case["id"])
    missing = [d["label"] for d in DOCUMENTS if required(case, d) and (d["key"] not in docs or docs[d["key"]]["status"] == "rejected")]
    if missing:
        raise ServiceError("Upload these documents first: " + ", ".join(missing) + ".", 422)
    fields: dict[str, Any] = {"documents_submitted_at": case.get("documents_submitted_at") or _stamp(), "updated_at": _stamp()}
    if case["status"] == REUPLOAD:
        fields["status"] = SUBMITTED  # every re-upload is in: back to HR for checking
        notifications.notify_hr("Documents re-uploaded", f"{_full_name(case.get('profile') or {}, case['full_name'])} uploaded the requested document(s) again.",
                                "/hr#/onboarding")
    db.update("onboarding_cases", case["id"], fields)
    return candidate_state(_case(case["id"]))


def submit_kyc(case: dict, raw: dict) -> dict:
    if candidate_step(case) != "kyc":
        raise ServiceError("Finish the earlier steps first." if not case.get("kyc_submitted_at") else "Your KYC form is already submitted.", 409)
    if not raw.get("declaration"):
        raise ServiceError("Please confirm the declaration.")
    kyc = {key: str(raw.get(key) or "").strip()[:300] for key in KYC_FIELDS}
    kyc["pan_number"] = kyc["pan_number"].upper().replace(" ", "")
    kyc["bank_ifsc"] = kyc["bank_ifsc"].upper().replace(" ", "")
    kyc["bank_account_number"] = re.sub(r"\s", "", kyc["bank_account_number"])
    kyc["aadhaar_number"] = re.sub(r"\D", "", kyc["aadhaar_number"])
    errors = {k: f"{KYC_FIELDS[k]} is required." for k in KYC_REQUIRED if not kyc.get(k)}
    checks = (("aadhaar_number", AADHAAR_RE, "Aadhaar number has 12 digits."), ("pan_number", PAN_RE, "PAN looks like ABCDE1234F."),
              ("bank_ifsc", IFSC_RE, "IFSC looks like HDFC0001234."), ("bank_account_number", ACCOUNT_RE, "Account number is 9–18 digits."),
              ("pin_code", PIN_RE, "PIN code has 6 digits."))
    for key, pattern, message in checks:
        if kyc.get(key) and not pattern.match(kyc[key]):
            errors[key] = message
    if kyc.get("emergency_contact_phone") and len(re.sub(r"\D", "", kyc["emergency_contact_phone"])) < 10:
        errors["emergency_contact_phone"] = "Enter a valid emergency contact phone."
    if kyc.get("date_of_birth"):
        try:
            age = (date.today() - date.fromisoformat(kyc["date_of_birth"])).days / 365.25
            if not 18 <= age <= 70:
                errors["date_of_birth"] = "Age must be between 18 and 70."
        except ValueError:
            errors["date_of_birth"] = "Use the date picker (YYYY-MM-DD)."
    for key in ("total_experience_years", "notice_period_days"):
        if kyc.get(key):
            try:
                if float(kyc[key]) < 0:
                    raise ValueError
            except ValueError:
                errors[key] = f"{KYC_FIELDS[key]} must be a number."
    if errors:
        raise ServiceError("Please fix: " + " ".join(errors.values()), 422)
    # Only the last 4 Aadhaar digits are kept; the full number is on the uploaded card.
    kyc["aadhaar_masked"] = _mask_aadhaar(kyc.pop("aadhaar_number"))
    stamp = _stamp()
    updated = {**case, "kyc": kyc}
    if any(required(updated, d) and d["key"] not in _docs(case["id"]) for d in DOCUMENTS):
        raise ServiceError("You entered work experience, so please upload your Employment certificate first.", 409)
    if not db.update("onboarding_cases", case["id"], {"kyc": kyc, "kyc_submitted_at": stamp, "completed_at": stamp, "status": SUBMITTED,
                                                       "updated_at": stamp}, where="kyc_submitted_at IS NULL"):
        raise ServiceError("Your KYC form is already submitted.", 409)
    name = _full_name(case.get("profile") or {}, case["full_name"])
    notifications.send_template("onboarding_received", case["email"], application_id=case.get("application_id"),
                                name=(case.get("profile") or {}).get("first_name") or name.split(" ")[0], role=case["role_title"])
    notifications.notify_hr("Onboarding forms submitted", f"{name} completed the onboarding forms for {case['role_title']}. Verify the documents.",
                            "/hr#/onboarding")
    return candidate_state(_case(case["id"]))
