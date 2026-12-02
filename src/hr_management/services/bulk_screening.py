"""Resume drive and bulk screening (HR-led hiring).

For one job opening, HR collects resumes in the *resume drive*, from either source:

* the opening's **portal resume folder** — always available. HR uploads files (or a whole
  folder) in the portal; they are kept in the portal's own storage under
  ``resume-folders/<opening key>/`` (Amazon S3 on AWS, ``data/files`` locally);
* the opening's folder in the company **SharePoint** (optional, see ``sharepoint.py``).

Then HR clicks **Initiate screening**. For every new resume the tool:

1. reads it and finds the candidate's email, name and phone;
2. creates an application (``source = 'drive'``) and runs the same ATS screening as the
   careers portal against the opening's requirements;
3. emails the candidate: a mock-test invite with a one-click sign-in link if the resume
   passes, or a rejection that states the main reason if it does not.

From there the normal pipeline runs: test → interview (invites carry one-click links) →
**Selected** (congratulations email) or **Rejected** (email with the reason). HR sees three
boxes — In progress, Selected, Rejected — with the score of every phase, and sends the
selected candidates to the Operation Heads with their resumes attached.

Screening runs after the HTTP response (FastAPI background task); the page polls.
"""
from __future__ import annotations

import hashlib
import html
import logging
import re
import tempfile
import uuid
from datetime import timedelta
from pathlib import Path

from .. import auth, db, notifications, pipeline, storage
from ..engines.resume import parse_resume
from ..roles import get_role
from ..settings import get_settings
from . import ServiceError, sharepoint
from .screening import ALLOWED_EXTENSIONS, IMAGE_SIGNATURES, MIN_RESUME_CHARS, score_text_for_role

EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
PHONE_RE = re.compile(r"(\+?\d[\d\s-]{8,}\d)")
YEARS_RE = re.compile(r"(\d{1,2}(?:\.\d)?)\s*\+?\s*(?:years|yrs)\b", re.I)
NAME_STOP = re.compile(r"resume|curriculum|vitae|profile|summary|contact|email|phone|@|\d|http", re.I)

IN_PROGRESS = (pipeline.SCREENING, pipeline.TEST_PENDING, pipeline.TEST_IN_PROGRESS, pipeline.INTERVIEW_PENDING,
               pipeline.INTERVIEW_IN_PROGRESS, pipeline.INTERVIEW_REVIEW, pipeline.INTERVIEW_PASSED)
SELECTED_STAGES = (pipeline.SELECTED, pipeline.HIRED)
REJECTED_STAGES = (pipeline.ATS_REJECTED, pipeline.TEST_REJECTED, pipeline.INTERVIEW_REJECTED, pipeline.NOT_SELECTED)
REJECTED_AT = {pipeline.ATS_REJECTED: "Resume screening", pipeline.TEST_REJECTED: "Mock test",
               pipeline.INTERVIEW_REJECTED: "Mock interview", pipeline.NOT_SELECTED: "HR decision"}
REASON_KIND = {pipeline.ATS_REJECTED: "ats_rejection", pipeline.TEST_REJECTED: "test_rejection",
               pipeline.INTERVIEW_REJECTED: "interview_rejection"}
FILE_STATUSES = ("new", "queued", "screening", "screened", "needs_email", "duplicate", "failed")
PORTAL_FOLDER = "resume-folders"
log = logging.getLogger(__name__)


def folder_key(role_key: str) -> str:
    """Storage folder of an opening's portal resume folder (an S3 prefix on AWS)."""
    return f"{PORTAL_FOLDER}/{role_key}"


def portal_folder(role_key: str) -> dict:
    """Where the opening's portal resume folder lives, and what is in it."""
    cfg = get_settings()
    rows = db.fetch_all("SELECT size_bytes FROM drive_resumes WHERE role_key = ? AND source = 'upload'", (role_key,))
    if cfg.storage_backend == "s3":
        backend, where = "s3", f"Amazon S3 (private, encrypted) · {'/'.join(p for p in (cfg.s3_prefix, folder_key(role_key)) if p)}/"
    else:
        backend, where = "local", f"This server · data/files/{folder_key(role_key)}/"
    return {"backend": backend, "location": where, "files": len(rows), "bytes": sum(int(r["size_bytes"] or 0) for r in rows)}


# ---- reading a resume ----------------------------------------------------------------------

def extract_contact(text: str) -> dict:
    """Email, name, phone and years of experience from resume text (best effort)."""
    email = next((m.group(0).strip(".") for m in EMAIL_RE.finditer(text or "")), "")
    phone_match = PHONE_RE.search((text or "")[:1500])
    years = [float(m.group(1)) for m in YEARS_RE.finditer((text or "")[:4000]) if float(m.group(1)) <= 45]
    name = ""
    for line in (text or "").splitlines()[:12]:
        candidate = re.sub(r"[|•·,]+.*$", "", line).strip(" -–—\t")
        words = candidate.split()
        if 2 <= len(words) <= 4 and not NAME_STOP.search(candidate) and all(re.fullmatch(r"[A-Za-z.'-]+", w) for w in words):
            name = " ".join(w if w.isupper() and len(w) <= 3 else w.capitalize() for w in words)
            break
    if not name and email:
        local = re.split(r"[._-]+", email.split("@")[0])
        name = " ".join(part.capitalize() for part in local if part.isalpha())[:80]
    return {"email": email.lower(), "full_name": name, "phone": phone_match.group(1).strip() if phone_match else "",
            "experience_years": max(years) if years else 0.0}


def _check_file(name: str, data: bytes) -> str:
    suffix = Path(name or "").suffix.lower()
    if suffix not in ALLOWED_EXTENSIONS:
        raise ServiceError(f"{name}: upload a PDF, DOCX, TXT, MD, PNG or JPG resume.")
    if not data:
        raise ServiceError(f"{name}: the file is empty.")
    if len(data) > get_settings().max_upload_mb * 1024 * 1024:
        raise ServiceError(f"{name}: resumes must be {get_settings().max_upload_mb} MB or smaller.")
    if suffix == ".pdf" and not data.startswith(b"%PDF"):
        raise ServiceError(f"{name}: this file is not a valid PDF.")
    if suffix == ".docx" and not data.startswith(b"PK"):
        raise ServiceError(f"{name}: this file is not a valid DOCX.")
    if suffix in {".png", ".jpg", ".jpeg"} and not data.startswith(IMAGE_SIGNATURES):
        raise ServiceError(f"{name}: this file is not a valid PNG or JPG image.")
    return suffix


def _opening(role_key: str):
    role = get_role(role_key)
    if role is None:
        raise ServiceError("Opening not found.", 404)
    return role


# ---- the drive -----------------------------------------------------------------------------

def add_uploads(role_key: str, files: list[tuple[str, bytes]], *, actor: str) -> dict:
    """HR uploads resumes (or a whole folder) into the opening's portal resume folder.

    The file is always kept in the portal's own storage (S3 on AWS). If SharePoint is connected
    a copy is also put in the opening's SharePoint folder; if that copy fails the upload still
    counts, because the portal folder is the one screening reads from.
    """
    role = _opening(role_key)
    added, skipped, errors = 0, [], []
    known = {r["content_hash"] for r in db.fetch_all("SELECT content_hash FROM drive_resumes WHERE role_key = ? AND content_hash <> ''",
                                                     (role.key,))}
    for name, data in files:
        name = Path((name or "resume").replace("\\", "/")).name[:200]  # folder uploads send "folder/file.pdf"
        try:
            _check_file(name, data)
            digest = hashlib.sha256(data).hexdigest()
            if digest in known:
                skipped.append(name)
                continue
            key = storage.put(storage.new_key(folder_key(role.key), name), data)
            external_id = f"upload:{uuid.uuid4().hex}"
            if sharepoint.configured():
                try:
                    item = sharepoint.upload(sharepoint.folder_for(role.title, role.key), name, data)
                    external_id = item["id"]  # so a later SharePoint sync does not import it twice
                except Exception as exc:  # noqa: BLE001 - the portal copy is enough to screen it
                    log.warning("SharePoint copy of %s failed: %s", name, exc)
            stamp = db.now_iso()
            db.insert("drive_resumes", {"role_key": role.key, "file_name": name, "storage_key": key, "size_bytes": len(data),
                                        "source": "upload", "external_id": external_id, "status": "new", "uploaded_by": actor,
                                        "content_hash": digest, "created_at": stamp, "updated_at": stamp})
            known.add(digest)
            added += 1
        except ServiceError as exc:
            errors.append(exc.message)
    if added:
        db.audit(actor, "drive_upload", "opening", role.id, {"files": added})
    return {"added": added, "skipped": skipped, "errors": errors}


def sync_sharepoint(role_key: str, *, actor: str) -> dict:
    """Import resumes HR dropped into the opening's SharePoint folder (each file once)."""
    role = _opening(role_key)
    if not sharepoint.configured():
        raise ServiceError("SharePoint is not connected. Set the HRM_MS_* settings, or upload resumes in the portal.")
    known = {row["external_id"] for row in db.fetch_all("SELECT external_id FROM drive_resumes WHERE role_key = ?", (role.key,))}
    imported, skipped = 0, []
    for item in sharepoint.list_files(sharepoint.folder_for(role.title, role.key)):
        if item["id"] in known:
            continue
        if Path(item["name"]).suffix.lower() not in ALLOWED_EXTENSIONS or item["size"] > get_settings().max_upload_mb * 1024 * 1024:
            skipped.append(item["name"])
            continue
        data = sharepoint.download(item["id"])
        try:
            _check_file(item["name"], data)
        except ServiceError:
            skipped.append(item["name"])
            continue
        stamp = db.now_iso()
        db.insert("drive_resumes", {"role_key": role.key, "file_name": item["name"][:200],
                                    "storage_key": storage.put(storage.new_key(f"drive/{role.key}", item["name"]), data),
                                    "size_bytes": len(data), "source": "sharepoint", "external_id": item["id"], "status": "new",
                                    "uploaded_by": "sharepoint", "created_at": stamp, "updated_at": stamp})
        imported += 1
    if imported:
        db.audit(actor, "drive_sync", "opening", role.id, {"files": imported})
    return {"imported": imported, "skipped": skipped}


def _file(file_id: int) -> dict:
    row = db.fetch_one("SELECT * FROM drive_resumes WHERE id = ?", (file_id,))
    if not row:
        raise ServiceError("Resume not found.", 404)
    return row


def set_contact(file_id: int, *, email: str, full_name: str = "") -> dict:
    """HR fills in the email when the resume did not contain one; the file is screened next time."""
    row = _file(file_id)
    if row["status"] not in ("needs_email", "new", "failed"):
        raise ServiceError("This resume has already been screened.", 409)
    email = db.normalize_email(email)
    if not auth.valid_email(email):
        raise ServiceError("Enter a valid email address.")
    db.update("drive_resumes", file_id, {"email": email, "full_name": (full_name or row["full_name"]).strip()[:120],
                                         "status": "new", "error": "", "updated_at": db.now_iso()})
    return _file(file_id)


def remove(file_id: int, *, actor: str) -> None:
    row = _file(file_id)
    if row["status"] in ("queued", "screening", "screened"):
        raise ServiceError("Screened resumes stay on record with their application.", 409)
    db.execute("DELETE FROM drive_resumes WHERE id = ?", (file_id,))
    storage.delete(row["storage_key"])
    db.audit(actor, "drive_remove", "drive_resume", file_id)


# ---- screening -----------------------------------------------------------------------------

def initiate(role_key: str, *, actor: str) -> dict:
    """Queue every new resume of the opening for screening. Returns how many were queued."""
    role = _opening(role_key)
    if role.status != "open":
        raise ServiceError("This role is no longer open.", 410)
    synced = None
    if sharepoint.configured():
        synced = sync_sharepoint(role_key, actor=actor)
    # A worker that stopped mid-way leaves rows in "screening": give them another go.
    stale = (db.utcnow() - timedelta(minutes=15)).isoformat()
    db.execute("UPDATE drive_resumes SET status = 'queued' WHERE role_key = ? AND status = 'screening' AND updated_at < ?", (role.key, stale))
    db.execute("UPDATE drive_resumes SET status = 'queued', updated_at = ? WHERE role_key = ? AND status = 'new'", (db.now_iso(), role.key))
    queued = db.fetch_one("SELECT COUNT(*) AS n FROM drive_resumes WHERE role_key = ? AND status = 'queued'", (role.key,))["n"]
    if not queued:
        raise ServiceError("There are no new resumes to screen. Upload resumes or add them to the SharePoint folder first.")
    db.audit(actor, "screening_initiated", "opening", role.id, {"queued": int(queued)})
    return {"queued": int(queued), "synced": synced}


def process_queue(role_key: str) -> int:
    """Screen queued resumes one by one (runs in the background). Returns how many were handled."""
    handled = 0
    while True:
        row = db.fetch_one("SELECT * FROM drive_resumes WHERE role_key = ? AND status = 'queued' ORDER BY id LIMIT 1", (role_key,))
        if not row:
            return handled
        if not db.update("drive_resumes", row["id"], {"status": "screening", "updated_at": db.now_iso()}, where="status = 'queued'"):
            continue  # another worker took it
        try:
            _screen_one(row)
        except ServiceError as exc:
            db.update("drive_resumes", row["id"], {"status": "failed", "error": exc.message[:300], "updated_at": db.now_iso()})
        except Exception as exc:  # noqa: BLE001 - one bad file must not stop the batch
            db.update("drive_resumes", row["id"], {"status": "failed", "error": f"Could not screen this resume ({type(exc).__name__}).",
                                                   "updated_at": db.now_iso()})
        handled += 1


def _screen_one(row: dict) -> None:
    role = _opening(row["role_key"])
    data = storage.get(row["storage_key"])
    suffix = Path(row["file_name"]).suffix.lower() or ".pdf"
    with tempfile.TemporaryDirectory() as tmp:
        local = Path(tmp) / f"resume{suffix}"
        local.write_bytes(data)
        try:
            resume = parse_resume(local)  # read once (OCR for scans and photos is the slow part)
        except Exception as exc:  # noqa: BLE001
            raise ServiceError("We could not read this resume. Upload a PDF, DOCX or a clear photo of it.") from exc
        text = resume.text
        if len(text) < MIN_RESUME_CHARS:
            raise ServiceError("Not enough readable text in this resume. If it is a scan or photo, it may be too blurry.")
        contact = extract_contact(text)
        email = row["email"] or contact["email"]
        full_name = row["full_name"] or contact["full_name"] or email.split("@")[0]
        if not email or not auth.valid_email(email):
            db.update("drive_resumes", row["id"], {"status": "needs_email", "full_name": full_name[:120],
                                                   "error": "No email address found in the resume. Add it to screen this candidate.",
                                                   "updated_at": db.now_iso()})
            return
        existing = db.application_for_role(email, role.key)
        if existing:
            db.update("drive_resumes", row["id"], {"status": "duplicate", "application_id": existing["id"], "email": email,
                                                   "full_name": full_name[:120], "error": "This candidate already has an application for this opening.",
                                                   "updated_at": db.now_iso()})
            return
        report = score_text_for_role(resume, role, experience_years=contact["experience_years"], full_name=full_name, email=email)
    application_id = db.create_application(
        email=email, role_key=role.key, role_title=role.title, full_name=full_name[:120], phone=contact["phone"][:30],
        experience_years=contact["experience_years"], resume_name=row["file_name"], resume_path=row["storage_key"],
        stage=pipeline.SCREENING,
    )
    db.update_application(application_id, source="drive")
    db.ensure_user(email)
    db.add_event(application_id, "added_from_drive", actor=row.get("uploaded_by") or "hr", to_stage=pipeline.SCREENING,
                 detail={"resume": row["file_name"], "source": row["source"]})
    decision = pipeline.decide_ats(float(report["score"]), role.key)
    db.transition_stage(application_id, (pipeline.SCREENING,), decision.next_stage, ats_score=decision.score, ats_report=report)
    db.add_event(application_id, "ats_scored", actor="system", from_stage=pipeline.SCREENING, to_stage=decision.next_stage,
                 detail={"score": decision.score, "threshold": decision.threshold, "passed": decision.passed})
    db.update("drive_resumes", row["id"], {"status": "screened", "application_id": application_id, "email": email,
                                           "full_name": full_name[:120], "error": "", "updated_at": db.now_iso()})
    app = db.application(application_id)
    notifications.send_stage_email(decision.email_kind, app, score=decision.score, threshold=decision.threshold,
                                   next_threshold=pipeline.pass_marks(role.key)["test"] if decision.passed else None)


# ---- why someone was rejected ---------------------------------------------------------------

def rejection_reason(app: dict, kind: str) -> dict:
    """The main reason behind a rejection, in English and Arabic (shown to HR, written in the email)."""
    if kind == "ats_rejection":
        report = app.get("ats_report") or {}
        missing = [str(x) for x in (report.get("missing_keywords") or [])][:5]
        if missing:
            return {"en": f"Main reason: the resume does not show these skills the role requires: {', '.join(missing)}.",
                    "ar": f"السبب الرئيسي: لا تُظهر السيرة الذاتية هذه المهارات التي تتطلبها الوظيفة: {'، '.join(missing)}."}
        return {"en": "Main reason: the resume does not yet show enough relevant experience and measurable results for this role.",
                "ar": "السبب الرئيسي: لا تُظهر السيرة الذاتية بعد خبرة ذات صلة ونتائج قابلة للقياس بما يكفي لهذه الوظيفة."}
    if kind == "test_rejection":
        test = db.mock_test_for_application(int(app["id"])) or {}
        weak = [str(w.get("label")) for w in ((test.get("scorecard") or {}).get("weak_areas") or []) if w.get("label")][:3]
        if weak:
            return {"en": f"Main reason: the mock test showed weaker results in {', '.join(weak)}.",
                    "ar": f"السبب الرئيسي: أظهر الاختبار التجريبي نتائج أضعف في {'، '.join(weak)}."}
        return {"en": "Main reason: the mock test score was below the qualifying score.",
                "ar": "السبب الرئيسي: كانت درجة الاختبار التجريبي أقل من درجة التأهل."}
    if kind == "interview_rejection":
        interview = db.interview_for_application(int(app["id"])) or {}
        areas = [str(a) for a in ((interview.get("report") or {}).get("improvement_areas") or [])][:3]
        if areas:
            return {"en": f"Main reason: the interview showed room to improve in {', '.join(areas)}.",
                    "ar": f"السبب الرئيسي: أظهرت المقابلة مجالًا للتحسن في {'، '.join(areas)}."}
        return {"en": "Main reason: the interview score was below the qualifying score.",
                "ar": "السبب الرئيسي: كانت درجة المقابلة أقل من درجة التأهل."}
    return {"en": "", "ar": ""}


# ---- what HR sees --------------------------------------------------------------------------

def _candidate_row(app: dict) -> dict:
    stage = app["stage"]
    row = {
        "id": app["id"], "full_name": app["full_name"], "email": app["email"], "phone": app["phone"],
        "stage": pipeline.stage_view(stage, "drive"), "ats_score": app.get("ats_score"), "test_percent": app.get("test_percent"),
        "interview_score": app.get("interview_score"), "resume_name": app["resume_name"], "updated_at": app["updated_at"],
        "ops_sent_at": app.get("ops_sent_at"), "ops_sent_to": app.get("ops_sent_to") or "",
        "rejected_at": REJECTED_AT.get(stage, ""), "reason": "",
    }
    if stage in REASON_KIND:
        row["reason"] = rejection_reason(app, REASON_KIND[stage])["en"]
    case = db.fetch_one("SELECT id, status FROM onboarding_cases WHERE application_id = ? AND status <> 'withdrawn' ORDER BY id DESC",
                        (app["id"],))
    if case:
        from .onboarding_cases import STATUS_LABELS

        case["status_label"] = STATUS_LABELS.get(case["status"], case["status"])
    row["onboarding"] = case
    return row


def overview(role_key: str) -> dict:
    role = _opening(role_key)
    opening = db.fetch_one("SELECT ops_head_emails FROM job_openings WHERE key = ?", (role.key,)) or {}
    files = db.fetch_all("SELECT id, file_name, size_bytes, source, status, application_id, email, full_name, error, created_at "
                         "FROM drive_resumes WHERE role_key = ? ORDER BY id DESC", (role.key,))
    apps = db.fetch_all("SELECT * FROM applications WHERE role_key = ? AND source = 'drive' ORDER BY updated_at DESC", (role.key,))
    boxes = {"in_progress": [], "selected": [], "rejected": []}
    for app in apps:
        box = "selected" if app["stage"] in SELECTED_STAGES else "rejected" if app["stage"] in REJECTED_STAGES else "in_progress"
        boxes[box].append(_candidate_row(app))
    counts = {status: sum(1 for f in files if f["status"] == status) for status in FILE_STATUSES}
    return {
        "opening": {"key": role.key, "title": role.title, "status": role.status, "ops_head_emails": opening.get("ops_head_emails") or ""},
        "sharepoint": {**sharepoint.status(), "folder": sharepoint.folder_for(role.title, role.key)},
        "portal_folder": portal_folder(role.key),
        "max_upload_mb": get_settings().max_upload_mb,
        "thresholds": pipeline.thresholds(role_key),
        "files": files, "file_counts": counts, "processing": counts["queued"] + counts["screening"] > 0,
        "boxes": boxes, "counts": {name: len(rows) for name, rows in boxes.items()},
    }


def resume_file(file_id: int) -> tuple[str, bytes]:
    row = _file(file_id)
    return row["file_name"], storage.get(row["storage_key"])


# ---- hand-over to Operation Heads ------------------------------------------------------------

def send_to_operations(role_key: str, application_ids: list[int], emails: str, *, note: str, actor: dict) -> dict:
    role = _opening(role_key)
    recipients = list(dict.fromkeys(db.normalize_email(e) for e in re.split(r"[,;\s]+", emails or "") if e.strip()))
    if not recipients:
        raise ServiceError("Enter at least one Operation Head email.")
    bad = [e for e in recipients if not auth.valid_email(e)]
    if bad:
        raise ServiceError(f"Not a valid email: {', '.join(bad)}")
    ids = sorted({int(i) for i in application_ids or []})
    if not ids:
        raise ServiceError("Choose at least one selected candidate.")
    apps = []
    for app_id in ids:
        app = db.application(app_id)
        if not app or app["role_key"] != role.key or app["stage"] not in SELECTED_STAGES:
            raise ServiceError("Only candidates in the Selected box can be sent to Operation Heads.", 409)
        apps.append(app)
    attachments, total = [], 0
    for app in apps:
        try:
            data = storage.get(app["resume_path"])
        except Exception:  # noqa: BLE001 - send the summary even if one file is missing
            continue
        total += len(data)
        name = f"{re.sub(r'[^A-Za-z0-9]+', '_', app['full_name']).strip('_') or 'candidate'}{Path(app['resume_name']).suffix or '.pdf'}"
        attachments.append((name, data, storage.content_type(app["resume_name"]) or "application/octet-stream"))
    if total > 20 * 1024 * 1024:
        raise ServiceError("The resumes are larger than 20 MB together. Send fewer candidates at a time.")

    def cell(value: object) -> str:
        return f"<td style='padding:6px 10px;border-bottom:1px solid #e3ecec'>{html.escape(str(value))}</td>"

    fmt = notifications.format_score
    header = "".join(f"<th style='text-align:left;padding:6px 10px;background:#e2f1f1'>{h}</th>"
                     for h in ("Candidate", "Email", "Phone", "Resume score", "Mock test", "Interview"))
    rows = "".join("<tr>" + cell(a["full_name"]) + cell(a["email"]) + cell(a["phone"] or "–") + cell(fmt(a.get("ats_score") or 0))
                   + cell(f"{fmt(a.get('test_percent') or 0)}%") + cell(fmt(a.get("interview_score") or 0)) + "</tr>" for a in apps)
    table_html = f"<table style='border-collapse:collapse;font-size:14px;width:100%'><tr>{header}</tr>{rows}</table>"
    sent = 0
    for recipient in recipients:
        email = notifications.render("ops_handover", recipient, attachments=tuple(attachments), role=role.title, count=len(apps),
                                     sender=actor.get("full_name") or actor.get("user_id", "HR"), table_html=table_html,
                                     note=(note or "").strip()[:1000])
        sent += 1 if notifications.send(email) else 0
    stamp = db.now_iso()
    for app in apps:
        db.update_application(app["id"], ops_sent_at=stamp, ops_sent_to=", ".join(recipients)[:500])
        db.add_event(app["id"], "sent_to_operations", actor=actor["user_id"], detail={"to": recipients})
    db.execute("UPDATE job_openings SET ops_head_emails = ? WHERE key = ?", (", ".join(recipients)[:500], role.key))
    db.audit(actor["user_id"], "sent_to_operations", "opening", role.id, {"candidates": ids, "to": recipients})
    return {"sent": sent, "recipients": recipients, "candidates": len(apps)}
