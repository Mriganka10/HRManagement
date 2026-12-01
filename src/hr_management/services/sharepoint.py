"""Company SharePoint / OneDrive resume drive through Microsoft Graph (app-only).

Turned on when all four settings are present::

    HRM_MS_TENANT_ID      Microsoft Entra (Azure AD) tenant ID
    HRM_MS_CLIENT_ID      app registration (client) ID
    HRM_MS_CLIENT_SECRET  client secret of that app registration
    HRM_MS_DRIVE_ID       ID of the SharePoint document library (or OneDrive) holding resumes

Folder layout (``HRM_MS_RESUME_FOLDER``, default ``HR Resumes``)::

    HR Resumes/
        Backend Developer (backend-developer)/   ← one folder per job opening
            priya-sharma.pdf
            ...

HR can drop resumes into an opening's folder from SharePoint/Teams/OneDrive, or upload them
in the portal (they are copied to the same folder). "Sync" and "Initiate screening" read the
folder. The app registration needs the Graph **application** permission
``Sites.Selected`` (granted on the one site) or ``Files.ReadWrite.All``. See docs/RECRUITMENT.md.
"""
from __future__ import annotations

import re
import threading
import time
from urllib.parse import quote

import requests

from ..settings import get_settings
from . import ServiceError

GRAPH = "https://graph.microsoft.com/v1.0"
SIMPLE_UPLOAD_LIMIT = 4 * 1024 * 1024  # Graph: larger files need an upload session
_token_lock = threading.Lock()
_token: dict = {"value": "", "expires": 0.0}


def configured() -> bool:
    cfg = get_settings()
    return all((cfg.ms_tenant_id, cfg.ms_client_id, cfg.ms_client_secret, cfg.ms_drive_id))


def status() -> dict:
    cfg = get_settings()
    return {"configured": configured(), "root_folder": cfg.ms_resume_folder}


def folder_for(role_title: str, role_key: str) -> str:
    """``HR Resumes/<Title> (<key>)`` — readable in SharePoint and unique per opening."""
    title = re.sub(r'[\\/:*?"<>|#%]+', " ", role_title or role_key).strip() or role_key
    return f"{get_settings().ms_resume_folder}/{title} ({role_key})"


def _access_token() -> str:
    cfg = get_settings()
    with _token_lock:
        if _token["value"] and _token["expires"] - 60 > time.time():
            return _token["value"]
        response = requests.post(
            f"https://login.microsoftonline.com/{cfg.ms_tenant_id}/oauth2/v2.0/token",
            data={"grant_type": "client_credentials", "client_id": cfg.ms_client_id, "client_secret": cfg.ms_client_secret,
                  "scope": "https://graph.microsoft.com/.default"},
            timeout=20,
        )
        if response.status_code != 200:
            raise ServiceError("Could not sign in to Microsoft SharePoint. Check HRM_MS_TENANT_ID, HRM_MS_CLIENT_ID and HRM_MS_CLIENT_SECRET.", 502)
        data = response.json()
        _token["value"] = data["access_token"]
        _token["expires"] = time.time() + int(data.get("expires_in", 3600))
        return _token["value"]


def _request(method: str, url: str, **kwargs) -> requests.Response:
    if not configured():
        raise ServiceError("SharePoint is not connected. Set the HRM_MS_* settings, or upload resumes in the portal.", 400)
    headers = {"Authorization": f"Bearer {_access_token()}", **kwargs.pop("headers", {})}
    response = requests.request(method, url, headers=headers, timeout=kwargs.pop("timeout", 60), **kwargs)
    if response.status_code == 401:  # token revoked/expired early: retry once with a fresh one
        _token["value"] = ""
        headers["Authorization"] = f"Bearer {_access_token()}"
        response = requests.request(method, url, headers=headers, timeout=60, **kwargs)
    return response


def _path_url(folder: str) -> str:
    return f"{GRAPH}/drives/{get_settings().ms_drive_id}/root:/{quote(folder)}"


def list_files(folder: str) -> list[dict]:
    """Files directly in ``folder`` → [{id, name, size, modified}]. A missing folder is empty."""
    url = f"{_path_url(folder)}:/children?$select=id,name,size,file,lastModifiedDateTime&$top=200"
    files: list[dict] = []
    while url:
        response = _request("GET", url)
        if response.status_code == 404:
            return []
        if response.status_code != 200:
            raise ServiceError(f"SharePoint returned {response.status_code} while listing resumes.", 502)
        data = response.json()
        for item in data.get("value", []):
            if "file" in item:
                files.append({"id": item["id"], "name": item["name"], "size": int(item.get("size") or 0),
                              "modified": item.get("lastModifiedDateTime", "")})
        url = data.get("@odata.nextLink", "")
    return files


def download(item_id: str) -> bytes:
    response = _request("GET", f"{GRAPH}/drives/{get_settings().ms_drive_id}/items/{item_id}/content", allow_redirects=True)
    if response.status_code != 200:
        raise ServiceError(f"SharePoint returned {response.status_code} while downloading a resume.", 502)
    return response.content


def upload(folder: str, name: str, data: bytes) -> dict:
    """Upload into ``folder`` (created if needed). Same name → SharePoint renames, nothing is overwritten."""
    target = f"{_path_url(folder + '/' + name)}"
    if len(data) <= SIMPLE_UPLOAD_LIMIT:
        response = _request("PUT", f"{target}:/content?@microsoft.graph.conflictBehavior=rename", data=data,
                            headers={"Content-Type": "application/octet-stream"})
    else:
        session = _request("POST", f"{target}:/createUploadSession",
                           json={"item": {"@microsoft.graph.conflictBehavior": "rename"}})
        if session.status_code not in (200, 201):
            raise ServiceError(f"SharePoint returned {session.status_code} while starting an upload.", 502)
        upload_url = session.json()["uploadUrl"]
        chunk = 3 * 1024 * 1024 + 2 * 320 * 1024  # a multiple of 320 KiB, as Graph requires
        response = None
        for start in range(0, len(data), chunk):
            part = data[start:start + chunk]
            response = requests.put(upload_url, data=part, timeout=120, headers={
                "Content-Length": str(len(part)), "Content-Range": f"bytes {start}-{start + len(part) - 1}/{len(data)}"})
            if response.status_code not in (200, 201, 202):
                raise ServiceError(f"SharePoint returned {response.status_code} while uploading.", 502)
    if response is None or response.status_code not in (200, 201):
        raise ServiceError(f"SharePoint returned {getattr(response, 'status_code', 0)} while uploading.", 502)
    item = response.json()
    return {"id": item["id"], "name": item["name"], "size": int(item.get("size") or len(data))}
