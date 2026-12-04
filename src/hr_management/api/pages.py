"""HTML pages. Each page is a static template; its script loads data from /api.

/                 landing: careers, employee & HR sign-in
/careers/login    candidate sign-in (email code)      /careers   candidate portal (apply, tests, onboarding)
/login            employee & HR sign-in (user ID)      /password  set a new password (first sign-in)
/hr               HR portal                            /me        employee portal
/admin            Admin portal (payroll, legal & compliance, accounts, logs)
/onboarding/login onboarding sign-in (temporary KZO… ID) /onboarding  onboarding portal (profile, documents, KYC)
"""
from __future__ import annotations

import hashlib
import json
from functools import lru_cache
from pathlib import Path

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from .. import __version__, auth, db, i18n, pipeline
from ..notifications import format_score
from ..settings import get_settings

router = APIRouter(include_in_schema=False)
TEMPLATES = Path(__file__).resolve().parents[1] / "templates"
STATIC = Path(__file__).resolve().parents[1] / "static"


@lru_cache(maxsize=1)
def asset_version() -> str:
    """The ``?v=`` on CSS/JS links: app version plus a fingerprint of the static files.

    Any changed CSS, JS or language file gives a new value, so browsers fetch the new
    copy even when the app version number was not bumped. Computed once per process.
    """
    digest = hashlib.sha1()
    for path in sorted(STATIC.rglob("*")):
        if path.is_file() and path.suffix in {".js", ".css"}:
            digest.update(str(path.relative_to(STATIC)).encode())
            digest.update(path.read_bytes())
    return f"{__version__}-{digest.hexdigest()[:10]}"


def _proctor_assets() -> str:
    """Point camera monitoring at the self-hosted MediaPipe files when they are installed."""
    from ..services.proctor_assets import browser_config

    config = browser_config()
    return f"<script>window.HRM_PROCTOR_ASSETS = {json.dumps(config)};</script>" if config else ""


def _page(name: str, request: Request, session: dict | None = None) -> HTMLResponse:
    marks = pipeline.thresholds()
    html = (TEMPLATES / name).read_text(encoding="utf-8")
    cfg = get_settings()
    for key, value in {"COMPANY": cfg.company_name, "SUPPORT_EMAIL": cfg.support_email, "PRODUCT": cfg.product_name, "YEAR": str(db.utcnow().year), "ATS": format_score(marks["ats"]), "TEST": format_score(marks["test"]),
                       "INTERVIEW": format_score(marks["interview"]), "VERSION": asset_version(), "LANG_PICKER": i18n.picker_html(),
                       "PROCTOR_ASSETS": _proctor_assets() if "{{PROCTOR_ASSETS}}" in html else ""}.items():
        html = html.replace("{{" + key + "}}", value)
    lang = i18n.request_lang(request, session)
    return HTMLResponse(i18n.localize_html(html, lang, asset_version()),
                        headers={"Cache-Control": "no-store", "Content-Language": lang, "Vary": "Cookie, Accept-Language"})


def _redirect(path: str) -> RedirectResponse:
    return RedirectResponse(path, status_code=303)


@router.get("/")
def landing(request: Request, session: dict | None = Depends(auth.optional_session)):
    # The landing page is the door chooser (Careers / Employee / HR). It is shown to everyone so
    # a signed-in HR user can still reach the employee sign-in on the same browser.
    return _page("index.html", request, session)


@router.get("/careers/login")
def careers_login(request: Request, session: dict | None = Depends(auth.optional_session)):
    if auth.session_candidate(session):
        return _redirect("/careers")
    return _page("careers_login.html", request, session)


@router.get("/careers")
def careers(request: Request, session: dict | None = Depends(auth.optional_session)):
    if not auth.session_candidate(session):
        return _redirect("/careers/login")
    return _page("careers.html", request, session)


@router.get("/careers/continue")
def careers_continue(t: str = ""):
    """One-click link from a candidate email: sign in and open the application."""
    link = auth.read_candidate_link(t)
    if not link or not db.application(link["application_id"], link["email"]):
        return _redirect("/careers/login?expired=1")
    db.ensure_user(link["email"])
    db.touch_login(link["email"])
    response = _redirect(f"/careers#app-{link['application_id']}")
    auth.set_session_cookie(response, auth.candidate_session(link["email"]))
    return response


@router.get("/onboarding/login")
def onboarding_login(request: Request, session: dict | None = Depends(auth.optional_session)):
    return _page("onboarding_login.html", request, session)


@router.get("/onboarding")
def onboarding_portal(request: Request, session: dict | None = Depends(auth.optional_session)):
    from ..services import onboarding_cases

    if not onboarding_cases.session_case(auth.read_session(request.cookies.get(auth.ONBOARDING_COOKIE))):
        return _redirect("/onboarding/login")
    return _page("onboarding.html", request, session)


@router.get("/login")
def staff_login(request: Request, session: dict | None = Depends(auth.optional_session)):
    # Always show the form, even when someone is already signed in on this browser: an HR user
    # who opens the employee sign-in (or an emailed link) must be able to sign in as someone else.
    # auth.js shows a "signed in as … / continue" notice when a session exists.
    return _page("login.html", request, session)


@router.get("/password")
def password(request: Request, session: dict | None = Depends(auth.optional_session)):
    if not auth.session_account(session):
        return _redirect("/login")
    return _page("password.html", request, session)


@router.get("/hr")
def hr_portal(request: Request, session: dict | None = Depends(auth.optional_session)):
    account = auth.session_account(session)
    if not account:
        return _redirect("/login")
    if account["must_change_password"]:
        return _redirect("/password")
    if not auth.is_hr(account):
        return _redirect(auth.home_for(account))
    return _page("hr.html", request, session)


@router.get("/admin")
def admin_portal(request: Request, session: dict | None = Depends(auth.optional_session)):
    account = auth.session_account(session)
    if not account:
        return _redirect("/login")
    if not auth.is_admin(account):
        return _redirect(auth.home_for(account))
    return _page("admin.html", request, session)


@router.get("/me")
def employee_portal(request: Request, session: dict | None = Depends(auth.optional_session)):
    account = auth.session_account(session)
    if not account:
        return _redirect("/login")
    if account["must_change_password"]:
        return _redirect("/password")
    if not account.get("employee_id"):
        return _redirect(auth.home_for(account))
    return _page("me.html", request, session)
