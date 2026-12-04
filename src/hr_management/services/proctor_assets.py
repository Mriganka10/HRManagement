"""Self-hosted files for camera monitoring (MediaPipe face and object detection).

By default the browser loads MediaPipe from public CDNs (jsDelivr and Google Storage). For
production the Docker image downloads the same pinned files once at build time
(``python -m hr_management download-proctor-assets``) and the portal serves them from
``/proctor-assets/``, so the assessment does not depend on a third-party CDN being reachable
from the candidate's network, and the files cannot change underneath the portal.

The JavaScript and WebAssembly files are checked against pinned SHA-256 hashes. The two
model files are recorded with the hash they had when downloaded (``manifest.json``).
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
from pathlib import Path

from ..settings import get_settings

log = logging.getLogger(__name__)
VERSION = "0.10.21"
_NPM = f"https://cdn.jsdelivr.net/npm/@mediapipe/tasks-vision@{VERSION}"
# served path -> (source URL, pinned SHA-256 or "" for model files)
FILES: dict[str, tuple[str, str]] = {
    "vision_bundle.mjs": (f"{_NPM}/vision_bundle.mjs", "40f4123dfcd75cfa58add046919cc6f52fde66f009ff582997c09ba54c6ba27c"),
    "wasm/vision_wasm_internal.js": (f"{_NPM}/wasm/vision_wasm_internal.js", "4a97e2520ba506c680ecd6ba6acfb146888afa0e2746d57f205352bc6ebb82eb"),
    "wasm/vision_wasm_internal.wasm": (f"{_NPM}/wasm/vision_wasm_internal.wasm", "f00ec4731faa23b3e714d00e88d4d10e2df5c0a427d3a2b4ae6e3526fdd14ef7"),
    "wasm/vision_wasm_nosimd_internal.js": (f"{_NPM}/wasm/vision_wasm_nosimd_internal.js", "927def7b465c51b86e4b3060f93646aca4e27121f4b8fc0483786e407ea9cf1f"),
    "wasm/vision_wasm_nosimd_internal.wasm": (f"{_NPM}/wasm/vision_wasm_nosimd_internal.wasm", "3821ea9b1f7fb8c549ef2a064ef5c85750bf375c545a49fd6eea0df44a95f1f4"),
    "blaze_face_short_range.tflite": ("https://storage.googleapis.com/mediapipe-models/face_detector/blaze_face_short_range/float16/1/blaze_face_short_range.tflite", ""),
    "efficientdet_lite0.tflite": ("https://storage.googleapis.com/mediapipe-models/object_detector/efficientdet_lite0/float32/1/efficientdet_lite0.tflite", ""),
}
CONTENT_TYPES = {".mjs": "text/javascript", ".js": "text/javascript", ".wasm": "application/wasm", ".tflite": "application/octet-stream"}


def asset_dir() -> Path:
    return Path(os.getenv("HRM_PROCTOR_ASSET_DIR", "") or get_settings().data_dir / "proctor")


def installed() -> bool:
    root = asset_dir()
    return all((root / name).is_file() for name in FILES)


def browser_config() -> dict[str, str] | None:
    """URLs for ``window.HRM_PROCTOR_ASSETS`` when the files are self-hosted, else None (CDN)."""
    if not installed():
        return None
    return {"vision": "/proctor-assets/vision_bundle.mjs", "wasm": "/proctor-assets/wasm",
            "face": "/proctor-assets/blaze_face_short_range.tflite", "objects": "/proctor-assets/efficientdet_lite0.tflite"}


def path_for(name: str) -> Path | None:
    """The file for a served path, only if it is one of the known assets."""
    if name not in FILES:
        return None
    path = asset_dir() / name
    return path if path.is_file() else None


def download(force: bool = False) -> Path:
    import requests

    root = asset_dir()
    manifest: dict[str, str] = {}
    for name, (url, pinned) in FILES.items():
        path = root / name
        if path.is_file() and not force and (not pinned or hashlib.sha256(path.read_bytes()).hexdigest() == pinned):
            manifest[name] = hashlib.sha256(path.read_bytes()).hexdigest()
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        log.info("Downloading %s", name)
        response = requests.get(url, timeout=180)
        response.raise_for_status()
        digest = hashlib.sha256(response.content).hexdigest()
        if pinned and digest != pinned:
            raise RuntimeError(f"{name}: checksum mismatch, download refused.")
        tmp = path.with_suffix(path.suffix + ".part")
        tmp.write_bytes(response.content)
        tmp.replace(path)
        manifest[name] = digest
    (root / "manifest.json").write_text(json.dumps({"mediapipe_tasks_vision": VERSION, "sha256": manifest}, indent=2))
    return root
