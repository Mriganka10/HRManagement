"""Fingerprint check-in with the device's own fingerprint sensor (WebAuthn / passkeys).

A browser cannot read a fingerprint image, and the portal never receives one. Instead the
employee registers their phone or laptop once (Android / iPhone fingerprint, Windows Hello,
Touch ID). At check-in the device asks for the fingerprint and, only if it matches, signs a
one-time challenge from the server with a key that never leaves the device. The server checks
that signature against the registered public key. ``userVerification = required`` means the
device must verify the person (fingerprint, or the device's face unlock / PIN as fallback).

Location: the same browser reports GPS at that moment; if the device cannot, the employee
types where they are (attendance.check_in enforces that).
"""
from __future__ import annotations

import ipaddress
import json
from datetime import timedelta
from urllib.parse import urlparse

from .. import db
from ..settings import get_settings
from . import ServiceError

CHALLENGE_MINUTES = 5


def _lib():
    try:
        import webauthn  # noqa: F401
    except ImportError as exc:  # pragma: no cover - installed with the app
        raise ServiceError("Fingerprint check-in is not available on this server (the webauthn package is missing).", 503) from exc
    import webauthn
    from webauthn.helpers import structs

    return webauthn, structs


def available() -> bool:
    try:
        import webauthn  # noqa: F401
        return True
    except ImportError:  # pragma: no cover
        return False


def relying_party(request_origin: str) -> tuple[str, list[str]]:
    """(rp_id, allowed origins). Production: the public domain. Development: the address in use."""
    cfg = get_settings()
    base = urlparse(cfg.public_base_url)
    base_origin = f"{base.scheme}://{base.netloc}"
    if cfg.is_production or cfg.webauthn_rp_id:
        return (cfg.webauthn_rp_id or base.hostname or "").lower(), [base_origin]
    seen = urlparse(request_origin or base_origin)
    host = (seen.hostname or "").lower()
    try:
        ipaddress.ip_address(host)
        raise ServiceError("Fingerprint check-in needs the portal opened by name: use http://localhost:8000 instead of an IP address.", 400)
    except ValueError:
        pass
    return host, list(dict.fromkeys([f"{seen.scheme}://{seen.netloc}", base_origin]))


def devices(account_id: int) -> list[dict]:
    rows = db.fetch_all("SELECT id, label, created_at, last_used_at FROM webauthn_credentials WHERE account_id = ? ORDER BY id", (account_id,))
    return rows


def _store_challenge(account_id: int, purpose: str, challenge: bytes) -> None:
    from webauthn.helpers import bytes_to_base64url

    cutoff = (db.utcnow() - timedelta(minutes=CHALLENGE_MINUTES)).isoformat()
    db.execute("DELETE FROM webauthn_challenges WHERE account_id = ? OR created_at < ?", (account_id, cutoff))
    db.insert("webauthn_challenges", {"account_id": account_id, "purpose": purpose, "challenge": bytes_to_base64url(challenge),
                                      "created_at": db.utcnow().isoformat()})


def _take_challenge(account_id: int, purpose: str) -> bytes:
    """The latest challenge for this account and purpose, used once."""
    from webauthn.helpers import base64url_to_bytes

    row = db.fetch_one("SELECT * FROM webauthn_challenges WHERE account_id = ? AND purpose = ? ORDER BY id DESC", (account_id, purpose))
    if not row:
        raise ServiceError("This fingerprint request has expired. Please try again.", 400)
    db.execute("DELETE FROM webauthn_challenges WHERE id = ?", (row["id"],))
    created = db.parse_time(row["created_at"])
    if not created or created < db.utcnow() - timedelta(minutes=CHALLENGE_MINUTES):
        raise ServiceError("This fingerprint request has expired. Please try again.", 400)
    return base64url_to_bytes(row["challenge"])


# ---- registering a device ----------------------------------------------------------------------

def registration_options(account: dict, employee: dict, request_origin: str) -> dict:
    webauthn, structs = _lib()
    rp_id, _ = relying_party(request_origin)
    existing = db.fetch_all("SELECT credential_id FROM webauthn_credentials WHERE account_id = ?", (account["id"],))
    from webauthn.helpers import base64url_to_bytes

    options = webauthn.generate_registration_options(
        rp_id=rp_id, rp_name=f"{get_settings().company_name} HR",
        user_id=f"acct-{account['id']}".encode(), user_name=account["user_id"], user_display_name=employee["full_name"],
        attestation=structs.AttestationConveyancePreference.NONE,
        authenticator_selection=structs.AuthenticatorSelectionCriteria(
            authenticator_attachment=structs.AuthenticatorAttachment.PLATFORM,
            user_verification=structs.UserVerificationRequirement.REQUIRED,
            resident_key=structs.ResidentKeyRequirement.PREFERRED),
        exclude_credentials=[structs.PublicKeyCredentialDescriptor(id=base64url_to_bytes(r["credential_id"])) for r in existing],
        timeout=120000)
    _store_challenge(account["id"], "register", options.challenge)
    return json.loads(webauthn.options_to_json(options))


def register(account: dict, employee: dict, credential: dict, label: str, request_origin: str) -> list[dict]:
    webauthn, _ = _lib()
    from webauthn.helpers import bytes_to_base64url

    rp_id, origins = relying_party(request_origin)
    challenge = _take_challenge(account["id"], "register")
    try:
        verified = webauthn.verify_registration_response(credential=credential, expected_challenge=challenge, expected_rp_id=rp_id,
                                                         expected_origin=origins, require_user_verification=True)
    except Exception as exc:  # noqa: BLE001 - any verification failure
        raise ServiceError("This device could not be registered. Try again, and use your fingerprint when asked.", 400) from exc
    credential_id = bytes_to_base64url(verified.credential_id)
    if db.fetch_one("SELECT id FROM webauthn_credentials WHERE credential_id = ?", (credential_id,)):
        raise ServiceError("This device is already registered.", 409)
    transports = ((credential.get("response") or {}).get("transports") or [])[:5] if isinstance(credential, dict) else []
    db.insert("webauthn_credentials", {
        "account_id": account["id"], "employee_id": employee["id"], "credential_id": credential_id,
        "public_key": bytes_to_base64url(verified.credential_public_key), "sign_count": int(verified.sign_count or 0),
        "transports": transports, "label": (label or "This device").strip()[:80], "created_at": db.now_iso()})
    db.audit(account["user_id"], "fingerprint_device_added", "employee", employee["id"], {"label": label[:80]})
    return devices(account["id"])


def remove(account_id: int, device_id: int, *, actor: str) -> None:
    row = db.fetch_one("SELECT * FROM webauthn_credentials WHERE id = ? AND account_id = ?", (device_id, account_id))
    if not row:
        raise ServiceError("Device not found.", 404)
    db.execute("DELETE FROM webauthn_credentials WHERE id = ?", (device_id,))
    db.audit(actor, "fingerprint_device_removed", "employee", row.get("employee_id"), {"label": row["label"]})


# ---- checking in -------------------------------------------------------------------------------

def authentication_options(account: dict, request_origin: str) -> dict:
    webauthn, structs = _lib()
    from webauthn.helpers import base64url_to_bytes

    rp_id, _ = relying_party(request_origin)
    creds = db.fetch_all("SELECT credential_id, transports FROM webauthn_credentials WHERE account_id = ?", (account["id"],))
    if not creds:
        raise ServiceError("Set up fingerprint check-in on this device first.", 409)
    allow = []
    for row in creds:
        transports = []
        for t in row.get("transports") or []:
            try:
                transports.append(structs.AuthenticatorTransport(t))
            except ValueError:
                continue
        allow.append(structs.PublicKeyCredentialDescriptor(id=base64url_to_bytes(row["credential_id"]), transports=transports or None))
    options = webauthn.generate_authentication_options(rp_id=rp_id, allow_credentials=allow,
                                                       user_verification=structs.UserVerificationRequirement.REQUIRED, timeout=120000)
    _store_challenge(account["id"], "checkin", options.challenge)
    return json.loads(webauthn.options_to_json(options))


def verify(account: dict, credential: dict, request_origin: str) -> dict:
    """The device verified the fingerprint and signed our challenge → the registered device row."""
    webauthn, _ = _lib()
    from webauthn.helpers import base64url_to_bytes

    rp_id, origins = relying_party(request_origin)
    challenge = _take_challenge(account["id"], "checkin")
    credential_id = str((credential or {}).get("id") or "")
    row = db.fetch_one("SELECT * FROM webauthn_credentials WHERE credential_id = ? AND account_id = ?", (credential_id, account["id"]))
    if not row:
        raise ServiceError("This device is not registered for your account.", 403)
    try:
        verified = webauthn.verify_authentication_response(
            credential=credential, expected_challenge=challenge, expected_rp_id=rp_id, expected_origin=origins,
            credential_public_key=base64url_to_bytes(row["public_key"]), credential_current_sign_count=int(row["sign_count"] or 0),
            require_user_verification=True)
    except Exception as exc:  # noqa: BLE001
        raise ServiceError("Fingerprint not verified. Please try again.", 403) from exc
    db.update("webauthn_credentials", row["id"], {"sign_count": int(verified.new_sign_count or 0), "last_used_at": db.now_iso()})
    return row
