"""Onboarding list (HR) and the candidate onboarding portal.

/api/hr/onboarding/*   HR: build the list, initiate onboarding, check documents, BGV, create employee
/api/onboarding/*      candidate signed in with the temporary KZO… user ID
"""
from __future__ import annotations

from typing import Annotated
from urllib.parse import quote

from fastapi import APIRouter, Body, Depends, File, Form, Request, Response, UploadFile

from .. import auth
from ..engines.guardrails import enforce as enforce_limit
from ..services import ServiceError
from ..services import onboarding_cases as cases

hr = APIRouter(prefix="/api/hr/onboarding", tags=["hr-onboarding"])
portal = APIRouter(prefix="/api/onboarding", tags=["onboarding-portal"])

MAX_UPLOAD = 6 * 1024 * 1024


def _file_response(name: str, data: bytes, content_type: str) -> Response:
    return Response(data, media_type=content_type,
                    headers={"Content-Disposition": f"inline; filename*=UTF-8''{quote(name)}", "Cache-Control": "no-store"})


async def _read(upload: UploadFile) -> bytes:
    data = await upload.read(MAX_UPLOAD + 1)
    if len(data) > MAX_UPLOAD:
        raise ServiceError("The file is too large.")
    return data


# ---- HR ------------------------------------------------------------------------------------

@hr.get("")
def overview(account: dict = Depends(auth.require_hr)) -> dict:
    return cases.overview()


@hr.post("/from-applications")
def add_from_applications(payload: Annotated[dict, Body()], account: dict = Depends(auth.require_hr)) -> dict:
    result = cases.add_from_applications(list(payload.get("application_ids") or []), actor=account["user_id"])
    return {**result, "onboarding": cases.overview()}


@hr.post("/manual")
async def add_manual(full_name: str = Form(""), email: str = Form(""), role_key: str = Form(""),
                     resume: UploadFile | None = File(None), account: dict = Depends(auth.require_hr)) -> dict:
    file = (resume.filename or "resume", await _read(resume)) if resume is not None and resume.filename else None
    case = cases.add_manual(full_name=full_name, email=email, role_key=role_key, resume=file, actor=account["user_id"])
    return {"case": case, "onboarding": cases.overview()}


@hr.post("/initiate")
def initiate(payload: Annotated[dict, Body()], account: dict = Depends(auth.require_hr)) -> dict:
    result = cases.initiate(list(payload.get("case_ids") or []), actor=account["user_id"])
    return {**result, "onboarding": cases.overview()}


@hr.get("/{case_id}")
def detail(case_id: int, account: dict = Depends(auth.require_hr)) -> dict:
    return cases.detail(case_id)


@hr.delete("/{case_id}")
def remove(case_id: int, account: dict = Depends(auth.require_hr)) -> dict:
    return {**cases.remove(case_id, actor=account["user_id"]), "onboarding": cases.overview()}


@hr.patch("/{case_id}/offer")
def update_offer(case_id: int, payload: Annotated[dict, Body()], account: dict = Depends(auth.require_hr)) -> dict:
    return cases.update_offer(case_id, payload.get("offer") or payload, actor=account["user_id"])


@hr.post("/{case_id}/resend")
def resend(case_id: int, account: dict = Depends(auth.require_hr)) -> dict:
    return cases.resend_credentials(case_id, actor=account["user_id"])


@hr.get("/{case_id}/documents/{doc_key}")
def document(case_id: int, doc_key: str, account: dict = Depends(auth.require_hr)) -> Response:
    return _file_response(*cases.document_file(case_id, doc_key))


@hr.post("/{case_id}/documents/verify-all")
def verify_all(case_id: int, account: dict = Depends(auth.require_hr)) -> dict:
    return cases.verify_all(case_id, actor=account["user_id"])


@hr.post("/{case_id}/documents/{doc_key}/verify")
def verify(case_id: int, doc_key: str, account: dict = Depends(auth.require_hr)) -> dict:
    return cases.verify_document(case_id, doc_key, actor=account["user_id"])


@hr.post("/{case_id}/documents/{doc_key}/reject")
def reject(case_id: int, doc_key: str, payload: Annotated[dict, Body()], account: dict = Depends(auth.require_hr)) -> dict:
    return cases.reject_document(case_id, doc_key, str(payload.get("reason") or ""), actor=account["user_id"])


@hr.post("/{case_id}/bgv")
def send_bgv(case_id: int, payload: Annotated[dict, Body()], account: dict = Depends(auth.require_hr)) -> dict:
    return cases.send_for_bgv(case_id, agency_email=str(payload.get("agency_email") or ""), note=str(payload.get("note") or ""),
                              actor=account)


@hr.post("/{case_id}/bgv-result")
def bgv_result(case_id: int, payload: Annotated[dict, Body()], account: dict = Depends(auth.require_hr)) -> dict:
    return cases.record_bgv(case_id, cleared=payload.get("result") == "cleared", note=str(payload.get("note") or ""),
                            actor=account["user_id"])


@hr.post("/{case_id}/create-employee")
def create_employee(case_id: int, payload: Annotated[dict, Body()], account: dict = Depends(auth.require_hr)) -> dict:
    return cases.create_employee(case_id, payload.get("offer") or {}, actor=account)


# ---- candidate portal --------------------------------------------------------------------------

@portal.post("/login")
def login(request: Request, response: Response, payload: Annotated[dict, Body()]) -> dict:
    enforce_limit("staff_login_ip", auth.client_ip(request))
    case = cases.login(str(payload.get("user_id") or ""), str(payload.get("password") or ""))
    auth.set_onboarding_cookie(response, case)
    return {"ok": True, "redirect": "/onboarding"}


@portal.post("/logout")
def logout(response: Response) -> dict:
    auth.clear_onboarding_cookie(response)
    return {"ok": True}


@portal.get("/me")
def me(case: dict = Depends(auth.require_onboarding)) -> dict:
    return cases.candidate_state(case)


@portal.put("/profile")
def save_profile(payload: Annotated[dict, Body()], case: dict = Depends(auth.require_onboarding)) -> dict:
    return cases.save_profile(case, payload.get("profile") or {}, confirm=bool(payload.get("confirm")))


@portal.post("/documents/submit")
def submit_documents(case: dict = Depends(auth.require_onboarding)) -> dict:
    return cases.submit_documents(case)


@portal.post("/documents/{doc_key}")
async def upload(doc_key: str, file: UploadFile = File(...), case: dict = Depends(auth.require_onboarding)) -> dict:
    return cases.upload_document(case, doc_key, file.filename or "", await _read(file))


@portal.get("/documents/{doc_key}")
def own_document(doc_key: str, case: dict = Depends(auth.require_onboarding)) -> Response:
    return _file_response(*cases.document_file(case["id"], doc_key))


@portal.post("/kyc")
def submit_kyc(payload: Annotated[dict, Body()], case: dict = Depends(auth.require_onboarding)) -> dict:
    return cases.submit_kyc(case, payload.get("kyc") or {})
