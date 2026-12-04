"""Staff accounts: unique user IDs, password login with lockout, password change/reset,
and self-service "Forgot password?" with an emailed 6-digit code.

User ID formats (unique, never reused):
- employees: ``KZE1001``, ``KZE1002`` … (also their Employee ID)
- HR staff:  ``KZH1001``, ``KZH1002`` …
- admins:    ``KZA1001``, ``KZA1002`` … (payroll, legal & compliance, accounts, logs)
"""
from __future__ import annotations

from datetime import timedelta

from .. import auth, db, notifications
from ..settings import get_settings
from . import ServiceError

PREFIX = {"employee": "KZE", "hr": "KZH", "hr_admin": "KZH", "admin": "KZA"}


def next_user_id(role: str) -> str:
    prefix = PREFIX[role]
    rows = db.fetch_all("SELECT user_id FROM accounts WHERE user_id LIKE ?", (f"{prefix}%",))
    rows += db.fetch_all("SELECT employee_code AS user_id FROM employees WHERE employee_code LIKE ?", (f"{prefix}%",))
    numbers = [int(r["user_id"][len(prefix):]) for r in rows if r["user_id"][len(prefix):].isdigit()]
    return f"{prefix}{max(numbers, default=1000) + 1}"


def create_account(*, email: str, full_name: str, role: str, employee_id: int | None = None,
                   user_id: str = "", password: str = "") -> tuple[dict, str]:
    """Create an account. Returns (account, temporary_password). Retries if a user ID races."""
    if role not in auth.STAFF_ROLES:
        raise ServiceError("Unknown role.")
    email = db.normalize_email(email)
    if db.fetch_one("SELECT id FROM accounts WHERE email = ?", (email,)):
        raise ServiceError("An account with this email already exists.", 409)
    temporary = password or auth.temporary_password()
    for _ in range(5):
        candidate_id = user_id or next_user_id(role)
        stamp = db.now_iso()
        try:
            account_id = db.insert("accounts", {
                "user_id": candidate_id, "email": email, "full_name": full_name.strip(), "role": role,
                "password_hash": auth.hash_password(temporary), "must_change_password": 1, "is_active": 1,
                "session_version": 1, "employee_id": employee_id, "created_at": stamp, "updated_at": stamp,
            })
            return db.fetch_one("SELECT * FROM accounts WHERE id = ?", (account_id,)), temporary  # type: ignore[return-value]
        except Exception:  # unique user_id clash from a parallel request: take the next number
            if user_id:
                raise ServiceError("That user ID is already taken.", 409)
    raise ServiceError("Could not allocate a user ID. Try again.", 503)


def login(user_id: str, password: str) -> dict:
    cfg = get_settings()
    user_id = (user_id or "").strip().upper()
    account = db.fetch_one("SELECT * FROM accounts WHERE UPPER(user_id) = ?", (user_id,))
    generic = ServiceError("User ID or password is incorrect.", 401)
    if not account:
        auth.verify_password(password, auth.hash_password("timing-equaliser"))  # same cost as a real check
        raise generic
    locked_until = db.parse_time(account.get("locked_until"))
    if locked_until and locked_until > db.utcnow():
        minutes = max(1, int((locked_until - db.utcnow()).total_seconds() // 60) + 1)
        raise ServiceError(f"Too many failed attempts. Try again in {minutes} minute(s) or ask HR to reset your password.", 423)
    password = password or ""
    matched = auth.verify_password(password, account["password_hash"])
    if not matched and password != password.strip():
        # Copying the temporary password out of an email often brings a trailing space or newline.
        matched = auth.verify_password(password.strip(), account["password_hash"])
    if not matched:
        failures = int(account["failed_logins"]) + 1
        fields = {"failed_logins": failures}
        if failures >= cfg.login_max_failures:
            fields = {"failed_logins": 0, "locked_until": (db.utcnow() + timedelta(minutes=cfg.login_lock_minutes)).isoformat()}
            db.audit(account["user_id"], "account_locked", "account", account["id"])
        db.update("accounts", account["id"], fields)
        raise generic
    if not account["is_active"]:
        raise ServiceError("This account is deactivated. Contact HR.", 403)
    db.update("accounts", account["id"], {"failed_logins": 0, "locked_until": None, "last_login_at": db.now_iso()})
    db.audit(account["user_id"], "login", "account", account["id"])
    return db.fetch_one("SELECT * FROM accounts WHERE id = ?", (account["id"],))  # type: ignore[return-value]


def change_password(account: dict, current: str, new: str) -> dict:
    if not auth.verify_password(current or "", account["password_hash"]):
        raise ServiceError("Your current password is incorrect.", 400)
    problem = auth.password_problem(new or "", user_id=account["user_id"], email=account["email"])
    if problem:
        raise ServiceError(problem)
    if auth.verify_password(new, account["password_hash"]):
        raise ServiceError("Choose a password different from the current one.")
    db.update("accounts", account["id"], {
        "password_hash": auth.hash_password(new), "must_change_password": 0,
        "session_version": int(account["session_version"]) + 1, "updated_at": db.now_iso(),
    })
    db.audit(account["user_id"], "password_changed", "account", account["id"])
    return db.fetch_one("SELECT * FROM accounts WHERE id = ?", (account["id"],))  # type: ignore[return-value]


def reset_password(target_id: int, *, actor: dict) -> str:
    return reset_and_email(target_id, actor=actor)[0]


def reset_and_email(target_id: int, *, actor: dict, notice: str = "password_reset") -> tuple[str, dict]:
    """New temporary password, emailed to the user. Returns (password, email result).

    Admins can reset anyone. HR can reset employees only (the "Resend credentials" button);
    HR and admin accounts are managed in the Admin portal.
    """
    target = db.fetch_one("SELECT * FROM accounts WHERE id = ?", (target_id,))
    if not target:
        raise ServiceError("Account not found.", 404)
    if actor["role"] != "admin" and target["role"] != "employee":
        raise ServiceError("HR and administrator accounts are managed in the Admin portal.", 403)
    temporary = auth.temporary_password()
    db.update("accounts", target_id, {
        "password_hash": auth.hash_password(temporary), "must_change_password": 1, "failed_logins": 0,
        "locked_until": None, "session_version": int(target["session_version"]) + 1, "updated_at": db.now_iso(),
    })
    db.audit(actor["user_id"], "password_reset", "account", target_id, {"target": target["user_id"]})
    delivery = notifications.deliver_template(
        notice, target["email"], name=target["full_name"].split(" ")[0], user_id=target["user_id"], password=temporary,
        employee_code=target["user_id"])
    return temporary, delivery


# ---- self-service reset ("Forgot password?") --------------------------------------------------
# The code is stored in the same one-time-code table as candidate sign-in codes, under the key
# "reset:<user id>" (never a valid email, so the two cannot collide). It is single use, expires
# after HRM_OTP_TTL_MINUTES and is locked after 5 wrong guesses.

def _reset_key(user_id: str) -> str:
    return f"reset:{(user_id or '').strip().upper()}"


def request_reset(user_id: str, *, lang: str | None = None) -> str | None:
    """Email a reset code to the account's address. Returns the code (for dev mode) or None.

    The caller always tells the person the same thing, whether or not the user ID exists, so the
    form cannot be used to find out which user IDs are real.
    """
    user_id = (user_id or "").strip().upper()
    account = db.fetch_one("SELECT * FROM accounts WHERE UPPER(user_id) = ?", (user_id,))
    if not account or not account["is_active"] or not account.get("email"):
        return None
    code = auth.issue_otp(_reset_key(user_id))
    notifications.send(notifications.render(
        "password_reset_code", account["email"], lang=lang or account.get("lang") or None,
        name=account["full_name"].split(" ")[0], user_id=account["user_id"], code=code))
    db.audit(account["user_id"], "password_reset_requested", "account", account["id"])
    return code


def complete_reset(user_id: str, code: str, new_password: str) -> dict:
    """Check the emailed code and set the new password. Signs the person out everywhere."""
    user_id = (user_id or "").strip().upper()
    code = (code or "").strip()
    if not code.isdigit() or len(code) != 6:
        raise ServiceError("Enter the 6-digit code from your email.")
    account = db.fetch_one("SELECT * FROM accounts WHERE UPPER(user_id) = ?", (user_id,))
    if not account or not account["is_active"]:
        raise ServiceError("That code is not correct.")
    # Check the new password first, so a weak password does not use up the code.
    problem = auth.password_problem(new_password or "", user_id=account["user_id"], email=account["email"])
    if problem:
        raise ServiceError(problem)
    result = auth.verify_otp(_reset_key(user_id), code)
    if result != "ok":
        raise ServiceError({"expired": "That code has expired. Request a new one.",
                            "locked": "Too many wrong attempts. Request a new code."}.get(result, "That code is not correct."))
    db.update("accounts", account["id"], {
        "password_hash": auth.hash_password(new_password), "must_change_password": 0, "failed_logins": 0,
        "locked_until": None, "session_version": int(account["session_version"]) + 1, "updated_at": db.now_iso(),
    })
    db.audit(account["user_id"], "password_reset_self", "account", account["id"])
    notifications.send(notifications.render("password_changed", account["email"], lang=account.get("lang") or None,
                                            name=account["full_name"].split(" ")[0], user_id=account["user_id"]))
    return db.fetch_one("SELECT * FROM accounts WHERE id = ?", (account["id"],))  # type: ignore[return-value]


def set_active(target_id: int, active: bool, *, actor: dict) -> None:
    target = db.fetch_one("SELECT * FROM accounts WHERE id = ?", (target_id,))
    if not target:
        raise ServiceError("Account not found.", 404)
    if target["id"] == actor["id"]:
        raise ServiceError("You cannot deactivate your own account.")
    if actor["role"] != "admin" and target["role"] != "employee":
        raise ServiceError("HR and administrator accounts are managed in the Admin portal.", 403)
    db.update("accounts", target_id, {"is_active": int(active), "session_version": int(target["session_version"]) + 1,
                                      "updated_at": db.now_iso()})
    db.audit(actor["user_id"], "account_activated" if active else "account_deactivated", "account", target_id)


def public(account: dict) -> dict:
    return {key: account.get(key) for key in ("id", "user_id", "email", "full_name", "role", "employee_id",
                                              "must_change_password", "is_active", "last_login_at", "lang")}


def bootstrap_admin() -> None:
    """Create the first company administrator from HRM_BOOTSTRAP_ADMIN_* (once, when no admin exists)."""
    cfg = get_settings()
    if not cfg.bootstrap_admin_email or db.fetch_one("SELECT id FROM accounts WHERE role = 'admin'"):
        return
    if cfg.is_production and not cfg.bootstrap_admin_password:
        return
    account, password = create_account(email=cfg.bootstrap_admin_email, full_name=cfg.bootstrap_admin_name, role="admin",
                                       password=cfg.bootstrap_admin_password)
    print(f"\n  First administrator created → user ID {account['user_id']}"
          f"{'' if cfg.bootstrap_admin_password else f', temporary password {password}'} (must be changed at first sign-in)\n", flush=True)


def bootstrap_hr_admin() -> None:
    """Create the first HR administrator from HRM_BOOTSTRAP_HR_* settings (once, when no HR exists)."""
    cfg = get_settings()
    if not cfg.bootstrap_hr_email or db.fetch_one("SELECT id FROM accounts WHERE role = 'hr_admin'"):
        return
    if cfg.is_production and not cfg.bootstrap_hr_password:
        return  # never invent a password nobody can see in production; use the CLI instead
    account, password = create_account(email=cfg.bootstrap_hr_email, full_name=cfg.bootstrap_hr_name, role="hr_admin",
                                       password=cfg.bootstrap_hr_password)
    print(f"\n  First HR administrator created → user ID {account['user_id']}"
          f"{'' if cfg.bootstrap_hr_password else f', temporary password {password}'} (must be changed at first sign-in)\n", flush=True)
