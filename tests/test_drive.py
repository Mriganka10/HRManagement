"""Resume drive → bulk screening → Selected / Rejected boxes → Operation Heads."""
import re
from pathlib import Path

from fastapi.testclient import TestClient

from hr_management import db
from hr_management.services import interview as interview_service
from hr_management.settings import get_settings

SAMPLES = Path(__file__).resolve().parents[1] / "samples"
STRONG = (SAMPLES / "strong_resume_backend_developer.txt").read_bytes()
WEAK = (SAMPLES / "weak_resume.txt").read_bytes()
NO_EMAIL = STRONG.replace(b"rahul.verma@example.com | ", b"")
GOOD_ANSWER = ("In my last role I designed a FastAPI service with PostgreSQL and Redis. First I measured the p95 latency, then I added "
               "indexes and caching, and validated the change with load tests. The result was a 45% faster API and fewer incidents.")


def _outbox(kind: str, to: str) -> str:
    files = sorted(get_settings().outbox_dir.glob(f"*_{kind}_{re.sub(r'[^a-z0-9]+', '_', to)}.html"))
    assert files, f"no {kind} email to {to}"
    return files[-1].read_text(encoding="utf-8")


def _link(html: str) -> str:
    return re.search(r"href='[^']*(/careers/continue\?t=[^']+)'", html).group(1)


def test_drive_screening_end_to_end(app, hr_client, monkeypatch):
    # 1. HR uploads three resumes for the opening; a wrong type is refused.
    files = [("files", ("rahul.txt", STRONG, "text/plain")), ("files", ("amit.txt", WEAK, "text/plain")),
             ("files", ("noemail.txt", NO_EMAIL.replace(b"Rahul Verma", b"Kiran Rao"), "text/plain")),
             ("files", ("photo.png", b"\x89PNG....", "image/png"))]
    up = hr_client.post("/api/hr/recruitment/drive/backend-developer/upload", files=files).json()
    assert up["added"] == 3 and len(up["errors"]) == 1
    assert {f["status"] for f in up["drive"]["files"]} == {"new"}

    # 2. Initiate screening (runs as a background task after the response).
    started = hr_client.post("/api/hr/recruitment/drive/backend-developer/screen")
    assert started.status_code == 200 and started.json()["queued"] == 3
    drive = hr_client.get("/api/hr/recruitment/drive/backend-developer").json()
    statuses = {f["file_name"]: f["status"] for f in drive["files"]}
    assert statuses == {"rahul.txt": "screened", "amit.txt": "screened", "noemail.txt": "needs_email"}
    assert drive["counts"] == {"in_progress": 1, "selected": 0, "rejected": 1}
    rejected = drive["boxes"]["rejected"][0]
    assert rejected["email"] == "amit@example.com" and rejected["rejected_at"] == "Resume screening"
    assert rejected["reason"].startswith("Main reason:") and rejected["ats_score"] is not None
    assert "Main reason:" in _outbox("ats_rejection", "amit@example.com")
    # Nothing left to screen until HR adds the missing email.
    assert hr_client.post("/api/hr/recruitment/drive/backend-developer/screen").status_code == 400
    missing = next(f for f in drive["files"] if f["status"] == "needs_email")
    assert hr_client.patch(f"/api/hr/recruitment/drive/files/{missing['id']}", json={"email": "kiran.rao@example.com"}).status_code == 200
    hr_client.post("/api/hr/recruitment/drive/backend-developer/screen")
    drive = hr_client.get("/api/hr/recruitment/drive/backend-developer").json()
    assert drive["counts"]["in_progress"] == 2

    # 3. The candidate never signed up: the invite's one-click link signs them in.
    candidate = TestClient(app)
    assert candidate.get("/careers/continue?t=forged.token", follow_redirects=False).headers["location"].startswith("/careers/login")
    link = _link(_outbox("test_invite", "rahul.verma@example.com"))
    landed = candidate.get(link, follow_redirects=False)
    assert landed.status_code == 303 and landed.headers["location"].startswith("/careers#app-")
    apps = candidate.get("/api/applications").json()["applications"]
    assert apps[0]["source"] == "drive" and apps[0]["stage"]["key"] == "test_pending"
    app_id = apps[0]["id"]

    # 4. Mock test → interview (invite also has a one-click link) → Selected + congratulations email.
    candidate.post(f"/api/applications/{app_id}/test/start")
    key = {q["id"]: q["answer_index"] for q in db.mock_test_for_application(app_id)["questions"]}
    candidate.post(f"/api/applications/{app_id}/test/submit", json={"answers": key, "integrity": {}})
    assert "/careers/continue?t=" in _outbox("interview_invite", "rahul.verma@example.com")
    original = interview_service.evaluate_interview
    monkeypatch.setattr(interview_service, "evaluate_interview", lambda *a, **k: {**original(*a, **k), "score": 88.0})
    questions = candidate.post(f"/api/applications/{app_id}/interview/start").json()["interview"]["questions"]
    done = candidate.post(f"/api/applications/{app_id}/interview/complete", json={"answers": {q["id"]: GOOD_ANSWER for q in questions}})
    assert done.status_code == 200
    assert db.application(app_id)["stage"] == "selected"
    assert "cleared the resume screen, the mock test and the interview" in _outbox("drive_selected", "rahul.verma@example.com")
    assert not db.fetch_one("SELECT id FROM onboarding WHERE application_id = ?", (app_id,))  # HR runs onboarding separately

    drive = hr_client.get("/api/hr/recruitment/drive/backend-developer").json()
    assert drive["counts"]["selected"] == 1
    chosen = drive["boxes"]["selected"][0]
    assert chosen["ats_score"] and chosen["test_percent"] == 100 and chosen["interview_score"] == 88

    # 5. Send the selected candidates to the Operation Heads, resumes attached.
    bad = hr_client.post("/api/hr/recruitment/drive/backend-developer/send-to-operations",
                         json={"application_ids": [rejected["id"]], "emails": "ops@kairoz.example"})
    assert bad.status_code == 409
    sent = hr_client.post("/api/hr/recruitment/drive/backend-developer/send-to-operations",
                          json={"application_ids": [app_id], "emails": "ops.head@kairoz.example, delivery@kairoz.example", "note": "Please review"})
    assert sent.status_code == 200 and sent.json()["sent"] == 2
    handover = _outbox("ops_handover", "ops.head@kairoz.example")
    assert "Rahul Verma" in handover and "100%" in handover
    attachments = list(get_settings().outbox_dir.glob("*_ops_handover_ops_head_kairoz_example__*"))
    assert attachments and attachments[0].read_bytes() == STRONG
    assert sent.json()["drive"]["boxes"]["selected"][0]["ops_sent_at"]
    assert sent.json()["drive"]["opening"]["ops_head_emails"] == "ops.head@kairoz.example, delivery@kairoz.example"


def test_drive_requires_hr(app):
    client = TestClient(app)
    assert client.get("/api/hr/recruitment/drive/backend-developer").status_code == 401


def test_sharepoint_off_by_default(app, hr_client):
    drive = hr_client.get("/api/hr/recruitment/drive/backend-developer").json()
    assert drive["sharepoint"]["configured"] is False
    assert hr_client.post("/api/hr/recruitment/drive/backend-developer/sync").status_code == 400


def test_sharepoint_sync_imports_new_files_once(app, hr_client, monkeypatch):
    from hr_management.services import sharepoint

    monkeypatch.setattr(sharepoint, "configured", lambda: True)
    monkeypatch.setattr(sharepoint, "list_files", lambda folder: [
        {"id": "SP1", "name": "rahul.txt", "size": len(STRONG), "modified": ""},
        {"id": "SP2", "name": "notes.xlsx", "size": 10, "modified": ""}])
    monkeypatch.setattr(sharepoint, "download", lambda item_id: STRONG)
    first = hr_client.post("/api/hr/recruitment/drive/backend-developer/sync").json()
    assert first["imported"] == 1 and first["skipped"] == ["notes.xlsx"]
    assert hr_client.post("/api/hr/recruitment/drive/backend-developer/sync").json()["imported"] == 0
    assert sharepoint.folder_for("Backend Developer", "backend-developer").endswith("/Backend Developer (backend-developer)")
