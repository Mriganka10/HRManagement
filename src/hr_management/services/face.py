"""Face check-in: enrolment and recognition with OpenCV's YuNet (detector) and SFace (recogniser).

Everything runs on the server, so a browser cannot simply claim "it's me":

* **Enrolment.** The employee takes 3 photos with the camera. Each must show exactly one face,
  and the three must be the same person. The numeric face templates (128 numbers each) and
  the photos are kept; HR approves the enrolment before it can be used
  (``HRM_FACE_ENROLL_APPROVAL``).
* **Check-in.** Two frames: looking straight at the camera, then with the head turned a little.
  Both must match the enrolled face (cosine similarity ≥ ``HRM_FACE_MATCH_THRESHOLD``) and,
  with ``HRM_FACE_LIVENESS`` on, the head turn must really change the face's angle, so holding
  up a still photo is not enough. The first frame is saved with the attendance record.

This is a practical check for an office, not a bank-grade anti-spoofing system; the saved
check-in photo lets HR review anything unusual.

The two model files (~39 MB) are downloaded once: ``python -m hr_management download-face-models``
(the Docker image does this at build time). In development they are fetched on first use.
"""
from __future__ import annotations

import hashlib
import logging
import threading
from pathlib import Path

from .. import db, storage
from ..settings import get_settings
from . import ServiceError

log = logging.getLogger(__name__)

MODELS = {
    "detector": ("face_detection_yunet_2023mar.onnx",
                 "https://media.githubusercontent.com/media/opencv/opencv_zoo/main/models/face_detection_yunet/face_detection_yunet_2023mar.onnx",
                 "8f2383e4dd3cfbb4553ea8718107fc0423210dc964f9f4280604804ed2552fa4"),
    "recogniser": ("face_recognition_sface_2021dec.onnx",
                   "https://media.githubusercontent.com/media/opencv/opencv_zoo/main/models/face_recognition_sface/face_recognition_sface_2021dec.onnx",
                   "0ba9fbfa01b5270c96627c4ef784da859931e02f04419c829e83484087c34e79"),
}
ENROL_PHOTOS = 3
MAX_IMAGE_BYTES = 3 * 1024 * 1024
MIN_FACE_PX = 80            # face width in a 640-px frame
MIN_TURN = 0.10             # change in the face angle needed for the liveness check
IMAGE_MAGIC = (b"\xff\xd8\xff", b"\x89PNG", b"RIFF")

_lock = threading.Lock()
_engine: dict = {}


# ---- models ----------------------------------------------------------------------------------

def model_paths() -> dict[str, Path]:
    folder = get_settings().face_model_dir
    return {name: folder / spec[0] for name, spec in MODELS.items()}


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def download_models(force: bool = False) -> dict[str, Path]:
    """Download the two ONNX models (checked against pinned SHA-256 hashes)."""
    import requests

    paths = model_paths()
    for name, (file_name, url, sha) in MODELS.items():
        path = paths[name]
        if path.is_file() and not force and _sha256(path) == sha:
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        log.info("Downloading face model %s", file_name)
        response = requests.get(url, timeout=120)
        response.raise_for_status()
        if hashlib.sha256(response.content).hexdigest() != sha:
            raise RuntimeError(f"{file_name}: checksum mismatch, download refused.")
        tmp = path.with_suffix(".part")
        tmp.write_bytes(response.content)
        tmp.replace(path)
    return paths


def status() -> dict:
    """Can face check-in run on this server? (library + models)"""
    try:
        import cv2  # noqa: F401
    except ImportError:
        return {"available": False, "reason": "The face recognition library (opencv-python-headless) is not installed on the server."}
    missing = [p.name for p in model_paths().values() if not p.is_file()]
    if missing and not get_settings().face_auto_download:
        return {"available": False, "reason": "The face models are not installed on the server. Ask IT to run: python -m hr_management download-face-models"}
    return {"available": True, "reason": ""}


def _load():
    if _engine:
        return _engine
    import cv2

    paths = model_paths()
    if not all(p.is_file() for p in paths.values()):
        if not get_settings().face_auto_download:
            raise ServiceError("Face check-in is not set up on the server yet. Use fingerprint check-in, or ask HR.", 503)
        try:
            download_models()
        except Exception as exc:  # noqa: BLE001
            log.warning("Face model download failed: %s", exc)
            raise ServiceError("Face check-in is not set up on the server yet. Use fingerprint check-in, or ask HR.", 503) from exc
    _engine["detector"] = cv2.FaceDetectorYN.create(str(paths["detector"]), "", (320, 320), 0.8, 0.3, 50)
    _engine["recogniser"] = cv2.FaceRecognizerSF.create(str(paths["recogniser"]), "")
    _engine["cv2"] = cv2
    return _engine


# ---- reading one photo -----------------------------------------------------------------------

def analyse(data: bytes) -> dict:
    """Exactly one clear face → its template (128 floats), size and angle."""
    if not data or len(data) > MAX_IMAGE_BYTES or not data.startswith(IMAGE_MAGIC):
        raise ServiceError("The camera photo could not be read. Please try again.")
    import numpy as np

    with _lock:
        engine = _load()
        cv2 = engine["cv2"]
        image = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
        if image is None:
            raise ServiceError("The camera photo could not be read. Please try again.")
        height, width = image.shape[:2]
        if max(height, width) > 960:
            scale = 960 / max(height, width)
            image = cv2.resize(image, (int(width * scale), int(height * scale)))
            height, width = image.shape[:2]
        detector = engine["detector"]
        detector.setInputSize((width, height))
        _, faces = detector.detect(image)
        if faces is None or len(faces) == 0:
            raise ServiceError("No face found. Look straight at the camera, in good light.")
        if len(faces) > 1:
            raise ServiceError("More than one face is in the picture. Only you should be in front of the camera.")
        face = faces[0]
        if face[2] * 640 / width < MIN_FACE_PX:
            raise ServiceError("Come a little closer to the camera.")
        aligned = engine["recogniser"].alignCrop(image, face)
        feature = engine["recogniser"].feature(aligned).flatten()
    norm = float(np.linalg.norm(feature)) or 1.0
    right_eye, left_eye, nose = face[4:6], face[6:8], face[8:10]
    eye_gap = float(np.linalg.norm(left_eye - right_eye)) or 1.0
    yaw = float((nose[0] - (right_eye[0] + left_eye[0]) / 2) / eye_gap)
    return {"embedding": [round(float(v) / norm, 6) for v in feature], "yaw": round(yaw, 4),
            "box": [round(float(v), 1) for v in face[:4]], "confidence": round(float(face[14]), 3)}


def similarity(a: list[float], b: list[float]) -> float:
    """Cosine similarity of two normalised templates (−1 … 1; same person ≳ 0.4)."""
    return round(sum(x * y for x, y in zip(a, b)), 4)


# ---- enrolment -------------------------------------------------------------------------------

def profile(employee_id: int) -> dict | None:
    return db.fetch_one("SELECT * FROM face_profiles WHERE employee_id = ?", (employee_id,))


def public_profile(employee_id: int) -> dict:
    row = profile(employee_id)
    if not row:
        return {"status": "none"}
    return {"status": row["status"], "note": row.get("note") or "", "created_at": row["created_at"], "reviewed_at": row.get("reviewed_at")}


def enrol(employee: dict, photos: list[bytes], *, actor: str) -> dict:
    if len(photos) != ENROL_PHOTOS:
        raise ServiceError(f"Take {ENROL_PHOTOS} photos to set up face check-in.")
    existing = profile(employee["id"])
    if existing and existing["status"] == "approved" and actor == employee.get("_account", {}).get("user_id"):
        raise ServiceError("Your face is already set up. Ask HR to reset it if you need to set it up again.", 409)
    templates = []
    for number, photo in enumerate(photos, start=1):
        try:
            templates.append(analyse(photo)["embedding"])
        except ServiceError as exc:
            raise ServiceError(f"Photo {number}: {exc.message}", exc.status_code) from exc
    threshold = get_settings().face_match_threshold
    for i in range(len(templates)):
        for j in range(i + 1, len(templates)):
            if similarity(templates[i], templates[j]) < threshold:
                raise ServiceError("The photos do not look like the same person. Take all three yourself, facing the camera.")
    keys = [storage.put(storage.new_key(f"faces/{employee['id']}", f"enrol-{n}.jpg"), photo, "image/jpeg")
            for n, photo in enumerate(photos, start=1)]
    status = "pending" if get_settings().face_enroll_approval else "approved"
    stamp = db.now_iso()
    fields = {"embeddings": templates, "photo_keys": keys, "status": status, "note": "", "reviewed_by": "", "reviewed_at": None,
              "updated_at": stamp}
    if existing:
        for key in existing.get("photo_keys") or []:
            storage.delete(key)
        db.update("face_profiles", existing["id"], fields)
    else:
        db.insert("face_profiles", {"employee_id": employee["id"], "created_at": stamp, **fields})
    db.audit(actor, "face_enrolled", "employee", employee["id"], {"status": status})
    if status == "pending":
        from .. import notifications

        notifications.notify_hr("Face check-in to approve", f"{employee['full_name']} set up face check-in. Check the photos and approve.",
                                "/hr#/attendance")
    return public_profile(employee["id"])


def review(employee_id: int, *, approve: bool, note: str, actor: str) -> dict:
    row = profile(employee_id)
    if not row:
        raise ServiceError("This employee has not set up face check-in.", 404)
    if not approve and not note.strip():
        raise ServiceError("Tell the employee why the photos were not accepted.")
    db.update("face_profiles", row["id"], {"status": "approved" if approve else "rejected", "note": note.strip()[:300],
                                           "reviewed_by": actor, "reviewed_at": db.now_iso(), "updated_at": db.now_iso()})
    db.audit(actor, "face_approved" if approve else "face_rejected", "employee", employee_id)
    return public_profile(employee_id)


def reset(employee_id: int, *, actor: str) -> None:
    row = profile(employee_id)
    if not row:
        return
    for key in row.get("photo_keys") or []:
        storage.delete(key)
    db.execute("DELETE FROM face_profiles WHERE id = ?", (row["id"],))
    db.audit(actor, "face_reset", "employee", employee_id)


def enrol_photo(employee_id: int, index: int) -> bytes:
    row = profile(employee_id)
    keys = (row or {}).get("photo_keys") or []
    if not 0 <= index < len(keys):
        raise ServiceError("Photo not found.", 404)
    return storage.get(keys[index])


# ---- check-in --------------------------------------------------------------------------------

def verify(employee: dict, straight: bytes, turned: bytes | None) -> dict:
    """Both frames must be the enrolled employee; the head turn proves it is not a still photo."""
    row = profile(employee["id"])
    if not row:
        raise ServiceError("Set up face check-in first.", 409)
    if row["status"] == "pending":
        raise ServiceError("HR has not approved your face check-in yet. Use fingerprint check-in for now.", 409)
    if row["status"] != "approved":
        raise ServiceError("Your face check-in photos were not accepted. Set it up again.", 409)
    cfg = get_settings()
    first = analyse(straight)
    enrolled = row.get("embeddings") or []
    score = max((similarity(first["embedding"], t) for t in enrolled), default=0.0)
    if score < cfg.face_match_threshold:
        raise ServiceError("Face not recognised. Look straight at the camera in good light and try again.", 403)
    turn = None
    if cfg.face_liveness:
        if not turned:
            raise ServiceError("Turn your head a little when asked, so we know it is really you.", 400)
        second = analyse(turned)
        second_score = max((similarity(second["embedding"], t) for t in enrolled), default=0.0)
        if second_score < cfg.face_match_threshold - 0.08:
            raise ServiceError("Face not recognised in the second photo. Try again.", 403)
        turn = round(abs(second["yaw"] - first["yaw"]), 3)
        if turn < MIN_TURN:
            raise ServiceError("We could not see your head turn. When asked, turn your head slightly to one side.", 403)
    return {"score": round(score, 3), "turn": turn}
