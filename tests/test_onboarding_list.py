"""Onboarding list → onboarding portal (profile, documents, KYC) → document checks → BGV → employee."""
import re
from pathlib import Path

from fastapi.testclient import TestClient

from hr_management import db, pipeline
from hr_management.settings import get_settings

SAMPLES = Path(__file__).resolve().parents[1] / "samples"
RESUME = (SAMPLES / "strong_resume_backend_developer.txt").read_bytes()
PDF = b"%PDF-1.4\n" + b"0" * 2000
JPG = b"\xff\xd8\xff\xe0" + b"0" * 2000
KYC = {
    "date_of_birth": "1996-04-12", "gender": "Male", "blood_group": "B+", "marital_status": "Single", "father_name": "Suresh Verma",
    "nationality": "Indian", "current_address": "12 Lake Road, Kolkata", "permanent_address": "12 Lake Road, Kolkata", "pin_code": "700029",
    "emergency_contact_name": "Suresh Verma", "emergency_contact_relation": "Father", "emergency_contact_phone": "+91 98300 22334",
    "aadhaar_number": "1234 5678 9012", "pan_number": "abcde1234f", "bank_name": "HDFC Bank", "bank_account_name": "Rahul Verma",
    "bank_account_number": "50100123456789", "bank_ifsc": "hdfc0001234", "total_experience_years": "5", "last_employer": "Acme",
    "last_designation": "Backend Engineer", "notice_period_days": "30", "declaration": True,
}


def _outbox(kind: str, to: str) -> str:
    files = sorted(get_settings().outbox_dir.glob(f"*_{kind}_{re.sub(r'[^a-z0-9]+', '_', to)}.html"))
    assert files, f"no {kind} email to {to}"
    return files[-1].read_text(encoding="utf-8")


def _credentials(html: str) -> tuple[str, str]:
    login_id = re.search(r"(KZO\d+)", html).group(1)
    password = re.search(r"Password</td><td[^>]*>([^<]+)<", html).group(1)
    return login_id, password


def _upload(client: TestClient, key: str, name: str, data: bytes):
    return client.post(f"/api/onboarding/documents/{key}", files={"file": (name, data, "application/octet-stream")})


def test_onboarding_list_end_to_end(app, hr_client):
    email = "rahul.verma@example.com"
    # 1. HR adds a candidate manually with the resume, then initiates onboarding.
    added = hr_client.post("/api/hr/onboarding/manual", data={"full_name": "Rahul Verma", "email": email, "role_key": "backend-developer"},
                           files={"resume": ("rahul.txt", RESUME, "text/plain")})
    assert added.status_code == 200, added.text
    case_id = added.json()["case"]["id"]
    assert added.json()["case"]["status"] == "listed"
    # The same person cannot be listed twice.
    assert hr_client.post("/api/hr/onboarding/manual", data={"full_name": "Rahul", "email": email, "role_key": "backend-developer"}).status_code == 409
    started = hr_client.post("/api/hr/onboarding/initiate", json={"case_ids": [case_id]}).json()
    assert started["started"] == 1
    login_id, password = _credentials(_outbox("onboarding_invite", email))
    assert login_id.startswith("KZO")

    # 2. Candidate signs in with the onboarding credentials (wrong password refused).
    cand = TestClient(app)
    assert cand.get("/onboarding", follow_redirects=False).headers["location"] == "/onboarding/login"
    assert cand.post("/api/onboarding/login", json={"user_id": login_id, "password": "nope"}).status_code == 401
    assert cand.post("/api/onboarding/login", json={"user_id": login_id.lower(), "password": password}).status_code == 200
    assert cand.get("/onboarding").status_code == 200
    state = cand.get("/api/onboarding/me").json()
    assert state["step"] == "profile"
    profile = state["profile"]
    assert profile["first_name"] == "Rahul" and profile["last_name"] == "Verma"
    assert profile["skills"] and profile["education"], "profile is prefilled from the resume"
    # The onboarding session is not a staff/candidate session.
    assert cand.get("/api/me/profile").status_code == 401

    # 3. Profile: documents cannot be uploaded before pressing OK.
    assert _upload(cand, "photo", "me.jpg", JPG).status_code == 409
    profile["phone"] = "+91 98300 11223"
    state = cand.put("/api/onboarding/profile", json={"profile": profile, "confirm": True}).json()
    assert state["step"] == "documents"

    # 4. Documents: fixed formats, sizes and real file content.
    assert _upload(cand, "photo", "me.png", JPG).status_code == 400            # JPG only
    assert _upload(cand, "photo", "me.jpg", PDF).status_code == 400            # renamed file
    assert _upload(cand, "photo", "me.jpg", JPG + b"0" * 520_000).status_code == 400  # over 500 KB
    assert _upload(cand, "class10_certificate", "c.jpg", JPG).status_code == 400  # PDF only
    assert cand.post("/api/onboarding/documents/submit").status_code == 422   # not all uploaded yet
    for doc in state["documents"]:
        if doc["required"]:
            ext = "jpg" if doc["formats"] == ["jpg"] else "pdf"
            r = _upload(cand, doc["key"], f"{doc['key']}.{ext}", JPG if ext == "jpg" else PDF)
            assert r.status_code == 200, (doc["key"], r.text)
    state = r.json()
    assert all(d["status"] == "uploaded" for d in state["documents"] if d["required"])
    state = cand.post("/api/onboarding/documents/submit").json()
    assert state["step"] == "kyc"

    # 5. KYC: validation, then submit; only the last 4 Aadhaar digits are kept.
    bad = cand.post("/api/onboarding/kyc", json={"kyc": {**KYC, "pan_number": "123"}})
    assert bad.status_code == 422 and "PAN" in bad.json()["detail"]
    state = cand.post("/api/onboarding/kyc", json={"kyc": KYC}).json()
    assert state["step"] == "done" and state["case"]["status"] == "submitted"
    stored = db.fetch_one("SELECT kyc FROM onboarding_cases WHERE id = ?", (case_id,))["kyc"]
    assert "aadhaar_number" not in stored and stored["aadhaar_masked"] == "XXXX-XXXX-9012"
    assert "Thank you" in _outbox("onboarding_received", email)

    # 6. HR checks documents: BGV is blocked until every document is verified.
    assert hr_client.post(f"/api/hr/onboarding/{case_id}/bgv", json={}).status_code == 409
    rejected = hr_client.post(f"/api/hr/onboarding/{case_id}/documents/pan/reject", json={"reason": "The scan is blurred."}).json()
    assert rejected["status"] == "reupload"
    assert "The scan is blurred." in _outbox("onboarding_reupload", email)
    state = cand.get("/api/onboarding/me").json()
    assert state["step"] == "documents"
    assert _upload(cand, "pan", "pan.pdf", PDF).status_code == 200
    assert cand.post("/api/onboarding/documents/submit").json()["case"]["status"] == "submitted"
    detail = hr_client.post(f"/api/hr/onboarding/{case_id}/documents/verify-all").json()
    assert detail["all_verified"]
    # Verified documents can no longer be replaced by the candidate.
    assert _upload(cand, "photo", "me.jpg", JPG).status_code == 409

    # 7. Background verification (agency gets the documents attached), result, employee creation.
    sent = hr_client.post(f"/api/hr/onboarding/{case_id}/bgv", json={"agency_email": "verify@agency.test", "note": "Urgent"}).json()
    assert sent["status"] == "bgv"
    assert "Rahul Verma" in _outbox("bgv_request", "verify@agency.test")
    assert list(get_settings().outbox_dir.glob("*_bgv_request_verify_agency_test__photo_photo.jpg"))
    assert hr_client.post(f"/api/hr/onboarding/{case_id}/create-employee", json={"offer": {}}).status_code == 409
    assert hr_client.post(f"/api/hr/onboarding/{case_id}/bgv-result", json={"result": "cleared"}).json()["status"] == "bgv_cleared"
    created = hr_client.post(f"/api/hr/onboarding/{case_id}/create-employee",
                             json={"offer": {"annual_ctc": 1200000, "date_of_joining": "2026-12-14", "designation": "Backend Developer"}})
    assert created.status_code == 200, created.text
    body = created.json()
    assert body["status"] == "hired" and body["employee_code"].startswith("KZE")
    employee = db.fetch_one("SELECT * FROM employees WHERE id = ?", (body["employee_id"],))
    assert employee["pan_number"] == "ABCDE1234F" and employee["bank_ifsc"] == "HDFC0001234" and employee["annual_ctc"] == 1200000
    assert len(db.fetch_all("SELECT id FROM documents WHERE employee_id = ? AND kind = 'onboarding'", (employee["id"],))) >= 10
    assert body["employee_code"] in _outbox("welcome_credentials", email)
    # Double click cannot create a second employee; the onboarding login stops working.
    assert hr_client.post(f"/api/hr/onboarding/{case_id}/create-employee", json={"offer": {}}).status_code == 409
    assert cand.get("/api/onboarding/me").status_code == 401
    assert cand.post("/api/onboarding/login", json={"user_id": login_id, "password": password}).status_code == 403


def test_add_from_selected_marks_application_hired(app, hr_client, candidate_client):
    # A careers-portal candidate who reached "Selected".
    cand = candidate_client("priya@example.com")
    applied = cand.post("/api/applications", data={"role_key": "backend-developer", "full_name": "Priya Sen"}, files={"resume": ("r.txt", RESUME, "text/plain")})
    app_id = applied.json()["application"]["id"]
    db.update("applications", app_id, {"stage": pipeline.SELECTED})
    overview = hr_client.get("/api/hr/onboarding").json()
    assert [a["id"] for a in overview["available"]] == [app_id]
    added = hr_client.post("/api/hr/onboarding/from-applications", json={"application_ids": [app_id]}).json()
    assert added["added"] == 1 and added["onboarding"]["available"] == []
    case_id = added["onboarding"]["cases"][0]["id"]
    # Not started yet → removing takes it off the list; it can be added again.
    assert hr_client.delete(f"/api/hr/onboarding/{case_id}").json()["removed"] is True
    case_id = hr_client.post("/api/hr/onboarding/from-applications", json={"application_ids": [app_id]}).json()["onboarding"]["cases"][0]["id"]
    # Fast-forward the candidate's part, then HR finishes.
    hr_client.post("/api/hr/onboarding/initiate", json={"case_ids": [case_id]})
    stamp = db.now_iso()
    db.update("onboarding_cases", case_id, {"status": "bgv_cleared", "profile_confirmed_at": stamp, "kyc_submitted_at": stamp,
                                             "kyc": {k: v for k, v in KYC.items() if k != "declaration"}})
    created = hr_client.post(f"/api/hr/onboarding/{case_id}/create-employee", json={"offer": {"annual_ctc": 900000, "date_of_joining": "2026-12-14"}})
    assert created.status_code == 200, created.text
    assert db.application(app_id)["stage"] == pipeline.HIRED
    mine = cand.get(f"/api/applications/{app_id}").json()["application"]
    assert mine["onboarding"]["employee_code"] == created.json()["employee_code"]
    # Onboarding endpoints are HR-only.
    assert TestClient(app).get("/api/hr/onboarding").status_code == 401
