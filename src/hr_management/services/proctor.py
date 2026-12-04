"""Camera and microphone monitoring for the mock test and the interview (from Job-Hunting-Agent).

What happens in the browser (``static/js/proctor.js``): before starting, the candidate turns
on the camera and microphone and passes a face/lighting check; the page runs fullscreen.
During the assessment an on-device face detector checks every ~1.2 s for: no face, more than
one face, face too far/partly out of view, poor lighting, a phone or second screen in view,
the camera or microphone stopping, leaving the tab and leaving fullscreen.

**No video or audio leaves the candidate's device.** The browser reports only the typed
signal (for example ``multiple_faces``); this module keeps the count and the event log.

Server rules (the browser cannot skip them):

- the assessment cannot start without monitoring turned on (``HRM_PROCTORING=camera``);
- the page sends a heartbeat every 10 s; if none arrives for 60 s the monitoring is marked
  lost and the assessment ends;
- repeated frames of one problem count once (10 s window); the
  ``HRM_PROCTOR_TERMINATE_AFTER``-th warning (default 3) ends the assessment.

An ended assessment is graded on the answers saved so far and flagged; HR sees every
event with its time. Monitoring signals are evidence for a human, not proof of cheating.
"""
from __future__ import annotations

import time
from typing import Any

from .. import db
from ..settings import get_settings
from . import ServiceError

KINDS = {"mock_test", "mock_interview"}
SIGNALS = {"tab_hidden", "fullscreen_exit", "camera_lost", "microphone_lost", "face_absent", "multiple_faces",
           "face_obscured", "poor_lighting", "device_visible"}
HEARTBEAT_TIMEOUT_SECONDS = 60
SAME_INCIDENT_SECONDS = 10
LABELS = {
    "tab_hidden": "Switched away from the assessment tab", "fullscreen_exit": "Left fullscreen",
    "camera_lost": "Camera stopped", "microphone_lost": "Microphone stopped", "face_absent": "Face not visible",
    "multiple_faces": "More than one face visible", "face_obscured": "Face too far away or partly out of view",
    "poor_lighting": "Face hard to see (lighting)", "device_visible": "Phone or another screen visible",
}


def enabled() -> bool:
    return get_settings().proctoring == "camera"


def _row(conn: Any, application_id: int, kind: str, *, lock: bool = False) -> dict | None:
    suffix = " FOR UPDATE" if lock and get_settings().is_postgres else ""
    return db._one(conn, "SELECT status, warnings, last_seen, reason FROM assessment_proctor "
                         "WHERE application_id = ? AND kind = ?" + suffix, (application_id, kind))


def _begin(conn: Any) -> None:
    if not get_settings().is_postgres:
        conn.execute("BEGIN IMMEDIATE")


def start(application_id: int, kind: str) -> None:
    """Open monitoring for an assessment (idempotent: resuming keeps the warning count)."""
    if kind not in KINDS:
        raise ServiceError("Invalid assessment.")
    now = time.time()
    with db.connection() as conn:
        _begin(conn)
        row = _row(conn, application_id, kind, lock=True)
        if row is None:
            db._execute(conn, "INSERT INTO assessment_proctor (application_id, kind, status, warnings, last_seen, created_at) "
                              "VALUES (?, ?, 'active', 0, ?, ?)", (application_id, kind, now, db.now_iso()))
        elif row["status"] == "active":
            # Resuming after a reload: a fresh heartbeat window, warnings are kept.
            db._execute(conn, "UPDATE assessment_proctor SET last_seen = ? WHERE application_id = ? AND kind = ?",
                        (now, application_id, kind))


def state(application_id: int, kind: str) -> dict | None:
    with db.connection() as conn:
        row = _row(conn, application_id, kind)
    if not row:
        return None
    return {"status": row["status"], "warnings": int(row["warnings"]), "reason": row["reason"],
            "limit": get_settings().proctor_terminate_after}


def _terminate(conn: Any, application_id: int, kind: str, reason: str) -> None:
    db._execute(conn, "UPDATE assessment_proctor SET status = 'terminated', reason = ? WHERE application_id = ? AND kind = ?",
                (reason, application_id, kind))


def heartbeat(application_id: int, kind: str) -> dict | None:
    now = time.time()
    with db.connection() as conn:
        _begin(conn)
        row = _row(conn, application_id, kind, lock=True)
        if not row:
            return None
        status, reason = row["status"], row["reason"]
        if status == "active" and now - float(row["last_seen"]) > HEARTBEAT_TIMEOUT_SECONDS:
            status, reason = "terminated", "Monitoring connection was lost for more than a minute."
            _terminate(conn, application_id, kind, reason)
        if status == "active":
            db._execute(conn, "UPDATE assessment_proctor SET last_seen = ? WHERE application_id = ? AND kind = ?",
                        (now, application_id, kind))
        return {"status": status, "warnings": int(row["warnings"]), "reason": reason,
                "limit": get_settings().proctor_terminate_after}


def report(application_id: int, kind: str, *, event_id: str, signal: str, confidence: float | None = None) -> dict | None:
    if kind not in KINDS or signal not in SIGNALS or not event_id or len(event_id) > 80:
        raise ServiceError("Invalid monitoring event.")
    limit = get_settings().proctor_terminate_after
    now = time.time()
    with db.connection() as conn:
        _begin(conn)
        row = _row(conn, application_id, kind, lock=True)
        if not row:
            return None
        if row["status"] != "active":
            return {"status": row["status"], "warnings": int(row["warnings"]), "reason": row["reason"], "limit": limit}
        if now - float(row["last_seen"]) > HEARTBEAT_TIMEOUT_SECONDS:
            reason = "Monitoring connection was lost for more than a minute."
            _terminate(conn, application_id, kind, reason)
            return {"status": "terminated", "warnings": int(row["warnings"]), "reason": reason, "limit": limit}
        if db._one(conn, "SELECT id FROM assessment_proctor_events WHERE application_id = ? AND kind = ? AND event_id = ?",
                   (application_id, kind, event_id)):
            return {"status": "active", "warnings": int(row["warnings"]), "reason": "", "limit": limit}
        recent = db._one(conn, "SELECT ts FROM assessment_proctor_events WHERE application_id = ? AND kind = ? AND signal = ? "
                               "ORDER BY ts DESC LIMIT 1", (application_id, kind, signal))
        counts = not recent or now - float(recent["ts"]) >= SAME_INCIDENT_SECONDS
        warnings = int(row["warnings"]) + int(counts)
        status = "terminated" if warnings >= limit else "active"
        action = "terminated" if status == "terminated" else ("warning" if counts else "duplicate")
        reason = f"Ended after warning {warnings} of {limit} ({LABELS.get(signal, signal).lower()})." if status == "terminated" else ""
        db._execute(conn, "INSERT INTO assessment_proctor_events (application_id, kind, event_id, signal, confidence, action, ts, created_at) "
                          "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    (application_id, kind, event_id, signal, confidence, action, now, db.now_iso()))
        db._execute(conn, "UPDATE assessment_proctor SET status = ?, warnings = ?, reason = ?, last_seen = ? "
                          "WHERE application_id = ? AND kind = ?", (status, warnings, reason, now, application_id, kind))
        return {"status": status, "warnings": warnings, "reason": reason, "action": action, "signal": signal, "limit": limit}


def finish(application_id: int, kind: str) -> None:
    db.execute("UPDATE assessment_proctor SET status = 'completed' WHERE application_id = ? AND kind = ? AND status = 'active'",
               (application_id, kind))


def require_active(application_id: int, kind: str) -> dict | None:
    """Raises when monitoring ended (the caller then grades the saved answers)."""
    if not enabled():
        return None
    item = heartbeat(application_id, kind)
    if item is None:
        raise ServiceError("Turn on camera monitoring to continue.", 409)
    return item


def summary(application_id: int, kind: str) -> dict:
    """What HR sees: status, warnings and each event with its time."""
    record = state(application_id, kind)
    events = db.fetch_all("SELECT signal, action, ts FROM assessment_proctor_events WHERE application_id = ? AND kind = ? "
                          "ORDER BY ts", (application_id, kind))
    return {
        "monitored": record is not None, **(record or {}),
        "events": [{"signal": e["signal"], "label": LABELS.get(e["signal"], e["signal"]), "action": e["action"],
                    "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(float(e["ts"])))} for e in events],
    }


def integrity_fields(application_id: int, kind: str) -> dict:
    """Monitoring facts merged into the assessment's integrity record."""
    record = state(application_id, kind)
    if not record:
        return {}
    return {"proctor_status": record["status"], "proctor_warnings": record["warnings"], "proctor_reason": record["reason"]}
