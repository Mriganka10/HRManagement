"""Self-service "Forgot password?": emailed code, new password, everyone signed out, no user-ID probing."""
from __future__ import annotations

from fastapi.testclient import TestClient

from conftest import staff_client


def _employee(password: str = "Start2026abc"):
    from hr_management import db
    from hr_management.services.accounts import create_account

    account, _ = create_account(email="asha@kairoz.test", full_name="Asha Rao", role="employee", password=password)
    db.update("accounts", account["id"], {"must_change_password": 0})
    return account


def test_reset_with_emailed_code_changes_password_and_signs_out(app):
    from hr_management import db

    account = _employee()
    old_session = staff_client(app, account["user_id"], "Start2026abc")
    client = TestClient(app)
    r = client.post("/api/auth/password-reset/request", json={"user_id": account["user_id"].lower()})
    assert r.status_code == 200 and r.json()["sent"] is True
    code = r.json()["dev_otp"]
    mail = db.fetch_one("SELECT * FROM email_log WHERE recipient = ? AND kind = 'password_reset_code'", ("asha@kairoz.test",))
    assert mail is not None

    # A weak password is refused without using up the code.
    weak = client.post("/api/auth/password-reset/confirm", json={"user_id": account["user_id"], "code": code, "new_password": "short1"})
    assert weak.status_code == 400
    ok = client.post("/api/auth/password-reset/confirm", json={"user_id": account["user_id"], "code": code, "new_password": "Fresh2026pass"})
    assert ok.status_code == 200, ok.text

    # The code works once, the old password is gone, the new one works, other sessions are signed out.
    again = client.post("/api/auth/password-reset/confirm", json={"user_id": account["user_id"], "code": code, "new_password": "Other2026pass"})
    assert again.status_code == 400
    assert client.post("/api/auth/login", json={"user_id": account["user_id"], "password": "Start2026abc"}).status_code == 401
    staff_client(app, account["user_id"], "Fresh2026pass")
    assert old_session.get("/api/auth/me").status_code == 401
    assert db.fetch_one("SELECT * FROM email_log WHERE recipient = ? AND kind = 'password_changed'", ("asha@kairoz.test",))


def test_unknown_or_inactive_user_gets_the_same_answer_and_no_code(app):
    from hr_management import db

    account = _employee()
    client = TestClient(app)
    unknown = client.post("/api/auth/password-reset/request", json={"user_id": "KZE9999"})
    assert unknown.status_code == 200 and unknown.json()["sent"] is True and "dev_otp" not in unknown.json()
    db.update("accounts", account["id"], {"is_active": 0})
    inactive = client.post("/api/auth/password-reset/request", json={"user_id": account["user_id"]})
    assert inactive.status_code == 200 and "dev_otp" not in inactive.json()
    assert client.post("/api/auth/password-reset/request", json={"user_id": " "}).status_code == 400


def test_wrong_codes_lock_the_code(app):
    account = _employee()
    client = TestClient(app)
    code = client.post("/api/auth/password-reset/request", json={"user_id": account["user_id"]}).json()["dev_otp"]
    wrong = f"{(int(code) + 1) % 1_000_000:06d}"
    for _ in range(5):
        r = client.post("/api/auth/password-reset/confirm", json={"user_id": account["user_id"], "code": wrong, "new_password": "Fresh2026pass"})
        assert r.status_code == 400
    locked = client.post("/api/auth/password-reset/confirm", json={"user_id": account["user_id"], "code": code, "new_password": "Fresh2026pass"})
    assert locked.status_code == 400 and "Too many" in locked.json()["detail"]


def test_reset_unlocks_a_locked_account(app):
    from hr_management import db

    account = _employee()
    client = TestClient(app)
    for _ in range(6):
        client.post("/api/auth/login", json={"user_id": account["user_id"], "password": "wrong-password-1"})
    assert db.fetch_one("SELECT locked_until FROM accounts WHERE id = ?", (account["id"],))["locked_until"]
    code = client.post("/api/auth/password-reset/request", json={"user_id": account["user_id"]}).json()["dev_otp"]
    assert client.post("/api/auth/password-reset/confirm", json={"user_id": account["user_id"], "code": code,
                                                                  "new_password": "Fresh2026pass"}).status_code == 200
    staff_client(app, account["user_id"], "Fresh2026pass")


def test_sign_in_pages_have_the_new_controls(app):
    client = TestClient(app)
    login = client.get("/login").text
    for needle in ('placeholder="e.g. KZE1001"', 'class="pw-toggle"', 'id="forgot-link"', "auth_ui.js"):
        assert needle in login
    # The ID format is explained only in the error for a wrong format, not as permanent text.
    assert "Employee IDs start with KZE" not in login and "same sign-in" not in login
    assert "#7fa3a2" not in login
    careers = client.get("/careers/login").text
    assert "auth_ui.js" in careers and "#7fa3a2" not in careers
