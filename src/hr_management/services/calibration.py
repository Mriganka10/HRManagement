"""Calibrate the pass marks on Kairoz's own hiring outcomes (Hiring → Calibration).

The default pass marks (resume 75, test 70%, interview 75) are reasonable starting points,
not facts about Kairoz. Calibration replaces them with values that fit real outcomes:

1. **Past applicants (resume pass mark).** HR uploads 30-50 resumes of people who applied
   to this kind of role before and marks each one *Good hire* (hired and did well, or would
   have been hired) or *Not suitable*. Each resume is scored against the opening exactly as
   a new applicant would be.
2. **Portal history (all three marks).** Candidates who went through this portal and got
   a decision from HR (selected / hired = good, "not selected" by HR = not suitable) add their
   resume, test and interview scores. Machine rejections are left out: using them would
   only teach the scorer to agree with itself.

For each stage the report shows how well the score separates the two groups (AUC: 0.5 is
a coin toss, 1.0 is perfect) and, for every possible pass mark, how many good hires it keeps
and how many unsuitable candidates it screens out. The recommended pass mark is the highest
one that still keeps at least ``TARGET_RECALL`` (90%) of the good hires, so the screen does
not throw away people Kairoz would hire. A recommendation needs at least ``MIN_PER_GROUP``
examples in each group.

HR applies a recommendation for one opening or for all openings; it takes effect for the
next decision (``pipeline.pass_marks``) and is recorded in the audit log.
"""
from __future__ import annotations

import hashlib
import tempfile
from pathlib import Path
from typing import Any

from .. import db, pipeline, storage
from ..engines.resume import parse_resume
from ..roles import get_role
from ..settings import get_settings
from . import ServiceError
from .screening import ALLOWED_EXTENSIONS, MIN_RESUME_CHARS, score_text_for_role

TARGET_RECALL = 0.90
MIN_PER_GROUP = 10
SUGGESTED_SIZE = (30, 50)
OUTCOMES = {"good", "bad", ""}
STAGES = ("ats", "test", "interview")
STAGE_LABELS = {"ats": "Resume score", "test": "Mock test %", "interview": "Interview score"}
MAX_FILES = 100


def _opening(role_key: str):
    role = get_role(role_key)
    if role is None:
        raise ServiceError("Opening not found.", 404)
    return role


def _score(role, name: str, data: bytes) -> tuple[float | None, dict, str]:
    suffix = Path(name).suffix.lower()
    with tempfile.TemporaryDirectory() as tmp:
        local = Path(tmp) / f"resume{suffix}"
        local.write_bytes(data)
        try:
            resume = parse_resume(local)
        except Exception:  # noqa: BLE001 - any unreadable file is reported, not raised
            return None, {}, "Could not read this file."
        if len(resume.text) < MIN_RESUME_CHARS:
            return None, {}, "Not enough readable text."
        report = score_text_for_role(resume, role, experience_years=0)
    detail = {"format_score": report.get("ats_format_score"), "extraction": report.get("extraction"),
              "matched": list(report.get("matched_keywords") or [])[:12], "missing": list(report.get("missing_keywords") or [])[:8]}
    return float(report["score"]), detail, ""


def add_samples(role_key: str, files: list[tuple[str, bytes]], *, actor: str) -> dict:
    role = _opening(role_key)
    if len(files) > MAX_FILES:
        raise ServiceError(f"Upload at most {MAX_FILES} resumes at a time.")
    added = skipped = 0
    errors: list[str] = []
    for name, data in files:
        name = Path(name or "resume").name[:200]
        if Path(name).suffix.lower() not in ALLOWED_EXTENSIONS:
            errors.append(f"{name}: not a resume file type.")
            continue
        if not data or len(data) > get_settings().max_upload_mb * 1024 * 1024:
            errors.append(f"{name}: empty or larger than {get_settings().max_upload_mb} MB.")
            continue
        digest = hashlib.sha256(data).hexdigest()
        if db.fetch_one("SELECT id FROM calibration_samples WHERE role_key = ? AND content_hash = ?", (role.key, digest)):
            skipped += 1
            continue
        key = storage.put(storage.new_key(f"calibration/{role.key}", name), data)
        score, detail, error = _score(role, name, data)
        now = db.now_iso()
        db.insert("calibration_samples", {"role_key": role.key, "file_name": name, "file_key": key, "content_hash": digest,
                                          "outcome": "", "ats_score": score, "ats_fit": score, "detail": detail, "error": error,
                                          "created_by": actor, "created_at": now, "updated_at": now})
        added += 1
    return {"added": added, "skipped": skipped, "errors": errors}


def set_outcome(sample_id: int, outcome: str) -> dict:
    if outcome not in OUTCOMES:
        raise ServiceError("Outcome must be good, bad or empty.")
    if not db.update("calibration_samples", sample_id, {"outcome": outcome, "updated_at": db.now_iso()}):
        raise ServiceError("Sample not found.", 404)
    return db.fetch_one("SELECT * FROM calibration_samples WHERE id = ?", (sample_id,)) or {}


def remove(sample_id: int) -> None:
    row = db.fetch_one("SELECT * FROM calibration_samples WHERE id = ?", (sample_id,))
    if not row:
        raise ServiceError("Sample not found.", 404)
    db.execute("DELETE FROM calibration_samples WHERE id = ?", (sample_id,))
    if row.get("file_key"):
        try:
            storage.delete(row["file_key"])
        except Exception:  # the row is gone either way
            pass


def rescore(role_key: str) -> int:
    """Score every sample again (after HR changes the opening's skills or description)."""
    role = _opening(role_key)
    count = 0
    for row in db.fetch_all("SELECT * FROM calibration_samples WHERE role_key = ?", (role.key,)):
        try:
            data = storage.get(row["file_key"])
        except (OSError, ValueError):
            continue
        score, detail, error = _score(role, row["file_name"], data)
        db.update("calibration_samples", row["id"], {"ats_score": score, "ats_fit": score, "detail": detail, "error": error,
                                                     "updated_at": db.now_iso()})
        count += 1
    return count


# ------------------------------------------------------------------ analysis

def _auc(good: list[float], bad: list[float]) -> float | None:
    """Probability that a random good hire outscores a random unsuitable candidate."""
    if not good or not bad:
        return None
    wins = sum(1.0 if g > b else 0.5 if g == b else 0.0 for g in good for b in bad)
    return round(wins / (len(good) * len(bad)), 3)


def _verdict(auc: float | None) -> str:
    if auc is None:
        return "not enough data"
    if auc >= 0.8:
        return "separates good hires well"
    if auc >= 0.7:
        return "useful"
    if auc >= 0.6:
        return "weak: use with HR review, not as an automatic cut-off"
    return "does not separate good hires from unsuitable ones: do not reject on this score alone"


def analyse(good: list[float], bad: list[float], current: float) -> dict:
    rows = []
    for mark in range(0, 101, 5):
        kept_good = sum(1 for g in good if g >= mark)
        kept_bad = sum(1 for b in bad if b >= mark)
        rows.append({
            "mark": mark,
            "keeps_good": round(kept_good / len(good), 3) if good else None,
            "screens_out_bad": round(1 - kept_bad / len(bad), 3) if bad else None,
            "precision": round(kept_good / (kept_good + kept_bad), 3) if kept_good + kept_bad else None,
        })
    enough = len(good) >= MIN_PER_GROUP and len(bad) >= MIN_PER_GROUP
    recommended = None
    if enough:
        eligible = [r["mark"] for r in rows if r["keeps_good"] is not None and r["keeps_good"] >= TARGET_RECALL]
        recommended = max(eligible) if eligible else 0
    current_row = {
        "keeps_good": round(sum(1 for g in good if g >= current) / len(good), 3) if good else None,
        "screens_out_bad": round(sum(1 for b in bad if b < current) / len(bad), 3) if bad else None,
    }
    auc = _auc(good, bad)
    return {
        "good": len(good), "bad": len(bad), "enough": enough, "auc": auc, "verdict": _verdict(auc),
        "current": current, "current_effect": current_row, "recommended": recommended, "table": rows,
        "good_scores": sorted(round(g, 1) for g in good), "bad_scores": sorted(round(b, 1) for b in bad),
    }


def _history(role_key: str) -> dict[str, tuple[list[float], list[float]]]:
    """Scores of portal candidates with an HR outcome, per stage."""
    where, params = ("WHERE role_key = ?", (role_key,)) if role_key else ("", ())
    apps = db.fetch_all(f"SELECT id, stage, source, ats_score, test_percent, interview_score FROM applications {where}", params)
    decided_by_hr = {row["application_id"] for row in db.fetch_all(
        "SELECT DISTINCT application_id FROM pipeline_events WHERE event IN ('hr_selected', 'hr_not_selected')")}
    out: dict[str, tuple[list[float], list[float]]] = {stage: ([], []) for stage in STAGES}
    for app in apps:
        if app["stage"] == pipeline.HIRED or (app["stage"] == pipeline.SELECTED and app["id"] in decided_by_hr):
            label = 0
        elif app["stage"] == pipeline.NOT_SELECTED:
            label = 1
        else:
            continue  # no human outcome yet, or rejected by a score (circular)
        for stage, column in (("ats", "ats_score"), ("test", "test_percent"), ("interview", "interview_score")):
            if app.get(column) is not None:
                out[stage][label].append(float(app[column]))
    return out


def overview(role_key: str) -> dict:
    role = _opening(role_key)
    samples = db.fetch_all("SELECT id, file_name, outcome, ats_score, detail, error, created_at FROM calibration_samples "
                           "WHERE role_key = ? ORDER BY id", (role.key,))
    marks = pipeline.pass_marks(role.key)
    history = _history(role.key)
    uploaded_good = [float(s["ats_score"]) for s in samples if s["outcome"] == "good" and s["ats_score"] is not None]
    uploaded_bad = [float(s["ats_score"]) for s in samples if s["outcome"] == "bad" and s["ats_score"] is not None]
    stages = {}
    for stage in STAGES:
        good, bad = list(history[stage][0]), list(history[stage][1])
        if stage == "ats":
            good += uploaded_good
            bad += uploaded_bad
        stages[stage] = {"label": STAGE_LABELS[stage], **analyse(good, bad, marks[stage]),
                         "history": {"good": len(history[stage][0]), "bad": len(history[stage][1])}}
    overrides = db.fetch_all("SELECT stage, role_key, value, updated_by, updated_at FROM pass_marks "
                             "WHERE role_key = '' OR role_key = ? ORDER BY stage, role_key", (role.key,))
    cfg = get_settings()
    return {
        "opening": {"key": role.key, "title": role.title},
        "samples": samples, "stages": stages, "pass_marks": marks, "overrides": overrides,
        "defaults": {"ats": cfg.ats_pass_score, "test": cfg.test_pass_percent, "interview": cfg.interview_pass_score},
        "target_recall": TARGET_RECALL, "min_per_group": MIN_PER_GROUP, "suggested_size": list(SUGGESTED_SIZE),
        "labelled": {"good": len(uploaded_good), "bad": len(uploaded_bad), "unlabelled": sum(1 for s in samples if not s["outcome"])},
    }


def apply_pass_mark(stage: str, value: float, *, role_key: str, actor: dict, detail: dict | None = None) -> dict:
    if stage not in STAGES:
        raise ServiceError("Unknown stage.")
    if not 0 <= float(value) <= 100:
        raise ServiceError("A pass mark must be between 0 and 100.")
    if role_key:
        _opening(role_key)
    now = db.now_iso()
    existing = db.fetch_one("SELECT id FROM pass_marks WHERE stage = ? AND role_key = ?", (stage, role_key))
    if existing:
        db.update("pass_marks", existing["id"], {"value": float(value), "source": "calibration", "detail": detail or {},
                                                 "updated_by": actor["user_id"], "updated_at": now})
    else:
        db.insert("pass_marks", {"stage": stage, "role_key": role_key, "value": float(value), "source": "calibration",
                                 "detail": detail or {}, "updated_by": actor["user_id"], "created_at": now, "updated_at": now})
    db.audit(actor["user_id"], "pass_mark_set", "pass_marks", f"{stage}:{role_key or 'all'}", {"value": float(value)})
    return pipeline.pass_marks(role_key or None)


def reset_pass_mark(stage: str, *, role_key: str, actor: dict) -> dict:
    if stage not in STAGES:
        raise ServiceError("Unknown stage.")
    db.execute("DELETE FROM pass_marks WHERE stage = ? AND role_key = ?", (stage, role_key))
    db.audit(actor["user_id"], "pass_mark_reset", "pass_marks", f"{stage}:{role_key or 'all'}")
    return pipeline.pass_marks(role_key or None)


def public_sample(row: dict) -> dict[str, Any]:
    return {k: row.get(k) for k in ("id", "file_name", "outcome", "ats_score", "detail", "error", "created_at")}
