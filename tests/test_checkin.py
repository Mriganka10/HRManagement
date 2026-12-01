"""Check-in by face (camera) and by fingerprint (WebAuthn), with the location at that moment;
and the per-opening portal resume folder of the resume drive."""
import base64
import hashlib
import json
import os
from datetime import datetime

import cbor2
import pytest
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec

from hr_management import db
from hr_management.services import attendance, face
from hr_management.settings import company_tz, get_settings
from test_people import _employee, _login_new

GPS = {"latitude": "22.5726", "longitude": "88.3639", "accuracy": "18", "place": ""}


@pytest.fixture(autouse=True)
def working_morning(monkeypatch):
    """A fixed weekday morning, so check-in tests do not depend on today's date."""
    monkeypatch.setattr(attendance, "now_local", lambda: datetime(2026, 12, 1, 9, 40, tzinfo=company_tz()))


@pytest.fixture
def fake_faces(monkeypatch):
    """Stand-in for the face models: the image bytes say whose face it is and the head angle."""
    people = {b"ASHA": [1.0, 0.0, 0.0], b"ASHA2": [0.97, 0.243, 0.0], b"OTHER": [0.0, 1.0, 0.0]}

    def analyse(data):
        who, _, yaw = data.partition(b":")
        if who == b"NOFACE":
            raise face.ServiceError("No face found. Look straight at the camera, in good light.")
        return {"embedding": people[who], "yaw": float(yaw or 0), "box": [0, 0, 200, 200], "confidence": 0.99}

    monkeypatch.setattr(face, "analyse", analyse)
    monkeypatch.setattr(face, "status", lambda: {"available": True, "reason": ""})


def _jpeg(tag: str) -> tuple:
    return ("frame.jpg", tag.encode(), "image/jpeg")


def test_face_check_in_with_location(app, hr_client, fake_faces):
    emp = _employee(hr_client, "Asha Rao", "asha@kairoz.test")
    client = _login_new(app, emp)
    opts = client.get("/api/me/check-in/options").json()
    assert opts["methods"] == ["face", "biometric"] and opts["face"]["profile"]["status"] == "none"
    # The old one-click check-in is off by default.
    assert client.post("/api/me/attendance/check-in", json={"location": GPS}).status_code == 403

    # Enrolment: 3 photos of the same person → waiting for HR.
    mixed = client.post("/api/me/face/enroll", files={"photo1": _jpeg("ASHA"), "photo2": _jpeg("ASHA"), "photo3": _jpeg("OTHER")})
    assert mixed.status_code == 400 and "same person" in mixed.json()["detail"]
    enrolled = client.post("/api/me/face/enroll", files={"photo1": _jpeg("ASHA"), "photo2": _jpeg("ASHA2"), "photo3": _jpeg("ASHA")})
    assert enrolled.json()["profile"]["status"] == "pending"
    early = client.post("/api/me/check-in/face", files={"straight": _jpeg("ASHA:0.0"), "turned": _jpeg("ASHA:0.3")}, data=GPS)
    assert early.status_code == 409 and "approved" in early.json()["detail"]

    # HR sees the photos and approves.
    setup = hr_client.get("/api/hr/checkin-setup").json()
    assert setup["pending"] == 1
    assert hr_client.get(f"/api/hr/checkin-setup/face/{emp['id']}/photo/0").content == b"ASHA"
    hr_client.post(f"/api/hr/checkin-setup/face/{emp['id']}/review", json={"approve": True})

    # Location is needed: GPS, or a typed place.
    no_place = client.post("/api/me/check-in/face", files={"straight": _jpeg("ASHA:0.0"), "turned": _jpeg("ASHA:0.3")})
    assert no_place.status_code == 422
    bad_gps = client.post("/api/me/check-in/face", files={"straight": _jpeg("ASHA:0.0")}, data={**GPS, "latitude": "123"})
    assert bad_gps.status_code == 400
    # Someone else, and a still photo (no head turn), are refused.
    other = client.post("/api/me/check-in/face", files={"straight": _jpeg("OTHER:0.0"), "turned": _jpeg("OTHER:0.3")}, data=GPS)
    assert other.status_code == 403
    still = client.post("/api/me/check-in/face", files={"straight": _jpeg("ASHA:0.02"), "turned": _jpeg("ASHA:0.04")}, data=GPS)
    assert still.status_code == 403 and "turn" in still.json()["detail"]

    ok = client.post("/api/me/check-in/face", files={"straight": _jpeg("ASHA:0.0"), "turned": _jpeg("ASHA:0.25")}, data=GPS)
    assert ok.status_code == 200, ok.text
    today = ok.json()["today"]
    assert today["check_in_method"] == "face" and today["status"] == "present"
    assert today["check_in_lat"] == pytest.approx(22.5726) and today["check_in_lon"] == pytest.approx(88.3639)
    assert today["check_in_score"] == 1.0
    assert client.post("/api/me/check-in/face", files={"straight": _jpeg("ASHA:0.0")}, data=GPS).status_code == 400  # already in

    # HR day view shows how and where; the check-in photo is kept.
    row = next(r for r in hr_client.get("/api/hr/attendance?day=2026-12-01").json()["rows"] if r["id"] == emp["id"])
    assert row["method"] == "face" and row["latitude"] == pytest.approx(22.5726) and row["has_photo"]
    assert hr_client.get(f"/api/hr/attendance-photo/{row['attendance_id']}").content == b"ASHA:0.0"
    # The employee cannot open HR endpoints.
    assert client.get("/api/hr/checkin-setup").status_code in (401, 403)


def test_face_enrolment_rejected_and_reset(app, hr_client, fake_faces):
    emp = _employee(hr_client, "Bala K", "bala@kairoz.test")
    client = _login_new(app, emp)
    client.post("/api/me/face/enroll", files={"photo1": _jpeg("ASHA"), "photo2": _jpeg("ASHA"), "photo3": _jpeg("ASHA")})
    assert hr_client.post(f"/api/hr/checkin-setup/face/{emp['id']}/review", json={"approve": False}).status_code == 400  # needs a reason
    hr_client.post(f"/api/hr/checkin-setup/face/{emp['id']}/review", json={"approve": False, "note": "Photo too dark"})
    profile = client.get("/api/me/check-in/options").json()["face"]["profile"]
    assert profile["status"] == "rejected" and profile["note"] == "Photo too dark"
    hr_client.delete(f"/api/hr/checkin-setup/face/{emp['id']}")
    assert client.get("/api/me/check-in/options").json()["face"]["profile"]["status"] == "none"


# ---- fingerprint (WebAuthn) with a software authenticator --------------------------------------

def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


class SoftAuthenticator:
    """A phone's fingerprint sensor, in software: P-256 key, user verified."""

    def __init__(self, rp_id="testserver", origin="http://testserver"):
        self.key = ec.generate_private_key(ec.SECP256R1())
        self.cred_id = os.urandom(16)
        self.rp_id, self.origin, self.count = rp_id, origin, 0

    def _client_data(self, kind, challenge):
        return json.dumps({"type": kind, "challenge": challenge, "origin": self.origin, "crossOrigin": False}).encode()

    def create(self, options):
        numbers = self.key.public_key().public_numbers()
        cose = cbor2.dumps({1: 2, 3: -7, -1: 1, -2: numbers.x.to_bytes(32, "big"), -3: numbers.y.to_bytes(32, "big")})
        auth_data = (hashlib.sha256(options["rp"]["id"].encode()).digest() + bytes([0x45]) + (0).to_bytes(4, "big")
                     + b"\0" * 16 + len(self.cred_id).to_bytes(2, "big") + self.cred_id + cose)
        attestation = cbor2.dumps({"fmt": "none", "attStmt": {}, "authData": auth_data})
        return {"id": _b64(self.cred_id), "rawId": _b64(self.cred_id), "type": "public-key",
                "response": {"clientDataJSON": _b64(self._client_data("webauthn.create", options["challenge"])),
                             "attestationObject": _b64(attestation), "transports": ["internal"]}}

    def get(self, options, user_verified=True):
        self.count += 1
        flags = 0x05 if user_verified else 0x01
        auth_data = hashlib.sha256(options["rpId"].encode()).digest() + bytes([flags]) + self.count.to_bytes(4, "big")
        client_data = self._client_data("webauthn.get", options["challenge"])
        signature = self.key.sign(auth_data + hashlib.sha256(client_data).digest(), ec.ECDSA(hashes.SHA256()))
        return {"id": _b64(self.cred_id), "rawId": _b64(self.cred_id), "type": "public-key",
                "response": {"clientDataJSON": _b64(client_data), "authenticatorData": _b64(auth_data),
                             "signature": _b64(signature), "userHandle": None}}


def test_fingerprint_check_in(app, hr_client):
    emp = _employee(hr_client, "Chitra M", "chitra@kairoz.test")
    client = _login_new(app, emp)
    phone = SoftAuthenticator()
    assert client.post("/api/me/check-in/biometric/options").status_code == 409  # no device yet

    options = client.post("/api/me/biometric/register/options").json()["publicKey"]
    assert options["authenticatorSelection"]["userVerification"] == "required" and options["rp"]["id"] == "testserver"
    devices = client.post("/api/me/biometric/register", json={"credential": phone.create(options), "label": "Chitra's phone"}).json()["devices"]
    assert [d["label"] for d in devices] == ["Chitra's phone"]

    # The fingerprint was not verified on the device → refused, and that challenge is used up.
    request = client.post("/api/me/check-in/biometric/options").json()["publicKey"]
    refused = client.post("/api/me/check-in/biometric", json={"credential": phone.get(request, user_verified=False), "location": GPS})
    assert refused.status_code == 403
    replay = client.post("/api/me/check-in/biometric", json={"credential": phone.get(request), "location": GPS})
    assert replay.status_code == 400  # a challenge works once
    # No GPS and no typed place → asked for the location (the fingerprint can be reused for the retry).
    request = client.post("/api/me/check-in/biometric/options").json()["publicKey"]
    assertion = phone.get(request)
    assert client.post("/api/me/check-in/biometric", json={"credential": assertion, "location": {}}).status_code == 422
    ok = client.post("/api/me/check-in/biometric", json={"credential": assertion, "location": {"place": "Home – Salt Lake, Kolkata"}})
    assert ok.status_code == 200, ok.text
    today = ok.json()["today"]
    assert today["check_in_method"] == "biometric" and today["check_in_place"] == "Home – Salt Lake, Kolkata"
    assert today["check_in_lat"] is None and today["check_in_device"] == "Chitra's phone"

    # Another employee cannot use Chitra's device.
    other = _login_new(app, _employee(hr_client, "Dev N", "dev@kairoz.test"))
    other.post("/api/me/biometric/register", json={"credential": SoftAuthenticator().create(
        other.post("/api/me/biometric/register/options").json()["publicKey"]), "label": "Dev laptop"})
    request = other.post("/api/me/check-in/biometric/options").json()["publicKey"]
    assert other.post("/api/me/check-in/biometric", json={"credential": phone.get(request), "location": GPS}).status_code == 403

    # HR sees the devices and can remove one.
    setup = hr_client.get("/api/hr/checkin-setup").json()
    chitra = next(r for r in setup["rows"] if r["id"] == emp["id"])
    assert [d["label"] for d in chitra["devices"]] == ["Chitra's phone"]
    hr_client.delete(f"/api/hr/checkin-setup/device/{chitra['devices'][0]['id']}")
    assert client.get("/api/me/check-in/options").json()["biometric"]["devices"] == []


def test_button_check_in_when_enabled(app, hr_client, monkeypatch):
    monkeypatch.setenv("HRM_CHECKIN_METHODS", "face,biometric,button")
    from hr_management import settings

    settings.reload_settings()
    client = _login_new(app, _employee(hr_client, "Esha P", "esha@kairoz.test"))
    r = client.post("/api/me/attendance/check-in", json={"location": GPS})
    assert r.status_code == 200 and r.json()["today"]["check_in_method"] == "web"


# ---- resume drive: per-opening portal resume folder --------------------------------------------

def test_portal_resume_folder(app, hr_client):
    resume = (open(os.path.join(os.path.dirname(__file__), "..", "samples", "strong_resume_backend_developer.txt"), "rb").read())
    files = [("files", ("a/one.txt", resume, "text/plain")), ("files", ("a/same-again.txt", resume, "text/plain"))]
    r = hr_client.post("/api/hr/recruitment/drive/backend-developer/upload", files=files).json()
    assert r["added"] == 1 and r["skipped"] == ["same-again.txt"]  # the same file is not added twice
    folder = r["drive"]["portal_folder"]
    assert folder["files"] == 1 and folder["backend"] == "local" and "resume-folders/backend-developer/" in folder["location"]
    key = db.fetch_one("SELECT storage_key FROM drive_resumes WHERE role_key = 'backend-developer'")["storage_key"]
    assert key.startswith("resume-folders/backend-developer/") and key.endswith("/one.txt")
    assert (get_settings().files_dir / key).is_file()
