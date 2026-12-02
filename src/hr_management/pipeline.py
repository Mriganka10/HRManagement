"""The hiring pipeline: stages, pass/fail rules and which email each outcome sends.

    resume upload
        │  ATS score >= HRM_ATS_PASS_SCORE (75)
        ├── no  → ats_rejected            (email: ats_rejection)
        └── yes → test_pending            (email: test_invite)
                     │ candidate starts → test_in_progress
                     │ percent >= HRM_TEST_PASS_PERCENT (70)
                     ├── no  → test_rejected        (email: test_rejection)
                     └── yes → interview_pending    (email: interview_invite)
                                  │ candidate starts → interview_in_progress
                                  │ needs review? (below HRM_INTERVIEW_PASS_SCORE (75), camera-monitoring
                                  │ warnings, AI/rules disagreement, code not executed, ...)
                                  ├── yes → interview_review   (email: interview_received)
                                  │           HR reads the transcript, then
                                  │           ├── rejects → interview_rejected (email: interview_rejection)
                                  │           └── clears  → same as "no" below
                                  └── no  ─┬─ HRM_AUTO_SELECT=true  → selected (email: selected + onboarding link)
                                           └─ HRM_AUTO_SELECT=false → interview_passed (email: interview_thanks)
                                                 HR decides → selected | not_selected (email: not_selected)
        With HRM_INTERVIEW_REVIEW=off a low interview score rejects automatically (old behaviour).
        selected → candidate submits the prefilled onboarding form → hired
                   (employee record + account created, email: welcome_credentials)

Pass marks come from the environment (HRM_*_PASS_*) unless HR applied a calibrated value
(Hiring → Calibration), for all openings or for one opening: ``pass_marks(role_key)``.

Everything about *rules* lives here; routes only call these functions.
"""
from __future__ import annotations

from dataclasses import dataclass

from .settings import get_settings

SCREENING = "screening"
ATS_REJECTED = "ats_rejected"
TEST_PENDING = "test_pending"
TEST_IN_PROGRESS = "test_in_progress"
TEST_REJECTED = "test_rejected"
INTERVIEW_PENDING = "interview_pending"
INTERVIEW_IN_PROGRESS = "interview_in_progress"
INTERVIEW_REJECTED = "interview_rejected"
INTERVIEW_REVIEW = "interview_review"
INTERVIEW_PASSED = "interview_passed"
SELECTED = "selected"
NOT_SELECTED = "not_selected"
HIRED = "hired"

# Display metadata used by both the candidate and HR screens.
STAGES: dict[str, dict[str, object]] = {
    SCREENING: {"label": "Screening resume", "step": 1, "tone": "active", "final": False},
    ATS_REJECTED: {"label": "Not shortlisted (ATS)", "step": 1, "tone": "rejected", "final": True},
    TEST_PENDING: {"label": "Mock test unlocked", "step": 2, "tone": "action", "final": False},
    TEST_IN_PROGRESS: {"label": "Mock test in progress", "step": 2, "tone": "active", "final": False},
    TEST_REJECTED: {"label": "Not shortlisted (Mock test)", "step": 2, "tone": "rejected", "final": True},
    INTERVIEW_PENDING: {"label": "Interview unlocked", "step": 3, "tone": "action", "final": False},
    INTERVIEW_IN_PROGRESS: {"label": "Interview in progress", "step": 3, "tone": "active", "final": False},
    INTERVIEW_REJECTED: {"label": "Not selected (Interview)", "step": 3, "tone": "rejected", "final": True},
    INTERVIEW_REVIEW: {"label": "Interview under HR review", "step": 3, "tone": "action", "final": False},
    INTERVIEW_PASSED: {"label": "Interview cleared – awaiting HR decision", "step": 4, "tone": "action", "final": False},
    SELECTED: {"label": "Selected – onboarding form pending", "step": 4, "tone": "passed", "final": False},
    NOT_SELECTED: {"label": "Not selected (HR decision)", "step": 4, "tone": "rejected", "final": True},
    HIRED: {"label": "Hired – employee account created", "step": 5, "tone": "passed", "final": True},
}

# Allowed moves. Anything else is refused by ``db.transition_stage``.
TRANSITIONS: dict[str, tuple[str, ...]] = {
    SCREENING: (ATS_REJECTED, TEST_PENDING),
    TEST_PENDING: (TEST_IN_PROGRESS,),
    TEST_IN_PROGRESS: (TEST_REJECTED, INTERVIEW_PENDING),
    INTERVIEW_PENDING: (INTERVIEW_IN_PROGRESS,),
    INTERVIEW_IN_PROGRESS: (INTERVIEW_REJECTED, INTERVIEW_PASSED, SELECTED, INTERVIEW_REVIEW),
    INTERVIEW_REVIEW: (INTERVIEW_REJECTED, INTERVIEW_PASSED, SELECTED),
    INTERVIEW_PASSED: (SELECTED, NOT_SELECTED),
    SELECTED: (HIRED, NOT_SELECTED),
}

# Which email goes out when an application lands in a stage.
STAGE_EMAILS: dict[str, str] = {
    ATS_REJECTED: "ats_rejection",
    TEST_PENDING: "test_invite",
    TEST_REJECTED: "test_rejection",
    INTERVIEW_PENDING: "interview_invite",
    INTERVIEW_REJECTED: "interview_rejection",
    INTERVIEW_REVIEW: "interview_received",
    INTERVIEW_PASSED: "interview_thanks",
    SELECTED: "selected",
    NOT_SELECTED: "not_selected",
}


@dataclass(frozen=True)
class Decision:
    passed: bool
    score: float
    threshold: float
    next_stage: str
    email_kind: str


def can_move(from_stage: str, to_stage: str) -> bool:
    return to_stage in TRANSITIONS.get(from_stage, ())


def _decide(score: float, threshold: float, pass_stage: str, fail_stage: str) -> Decision:
    passed = float(score) >= float(threshold)
    stage = pass_stage if passed else fail_stage
    return Decision(passed=passed, score=round(float(score), 2), threshold=float(threshold), next_stage=stage, email_kind=STAGE_EMAILS[stage])


PASS_MARK_KEYS = {"ats": "ats_pass_score", "test": "test_pass_percent", "interview": "interview_pass_score"}


def pass_marks(role_key: str | None = None) -> dict[str, float]:
    """Pass marks for an opening: environment defaults, then HR's calibrated values
    (an all-openings value first, then the opening's own)."""
    cfg = get_settings()
    marks = {stage: float(getattr(cfg, attr)) for stage, attr in PASS_MARK_KEYS.items()}
    try:
        from . import db

        rows = db.fetch_all("SELECT stage, role_key, value FROM pass_marks WHERE role_key = '' OR role_key = ?", (role_key or "",))
    except Exception:  # table not created yet (first boot) — the defaults apply
        rows = []
    for row in sorted(rows, key=lambda r: r["role_key"] != ""):  # all-openings first, opening-specific wins
        if row["stage"] in marks and row["value"] is not None:
            marks[row["stage"]] = float(row["value"])
    return marks


def decide_ats(score: float, role_key: str | None = None) -> Decision:
    return _decide(score, pass_marks(role_key)["ats"], TEST_PENDING, ATS_REJECTED)


def decide_test(percent: float, role_key: str | None = None) -> Decision:
    return _decide(percent, pass_marks(role_key)["test"], INTERVIEW_PENDING, TEST_REJECTED)


def _interview_pass(score: float, threshold: float, source: str | None) -> Decision:
    if source == "drive":
        decision = _decide(score, threshold, SELECTED, INTERVIEW_REJECTED)
        return Decision(**{**decision.__dict__, "email_kind": "drive_selected"}) if decision.passed else decision
    pass_stage = SELECTED if get_settings().auto_select else INTERVIEW_PASSED
    return _decide(score, threshold, pass_stage, INTERVIEW_REJECTED)


def decide_interview(score: float, source: str | None = None, *, role_key: str | None = None, review: bool = False) -> Decision:
    """Portal applicants follow HRM_AUTO_SELECT. Resume-drive candidates (HR uploaded) who pass
    always land in the Selected box with a congratulations email; HR then hands them to the
    Operation Heads and runs onboarding separately.

    ``review=True`` (the interview needs a person to look at it: low score or a flag) sends it
    to HR review instead of rejecting, unless HRM_INTERVIEW_REVIEW=off."""
    threshold = pass_marks(role_key)["interview"]
    if review and get_settings().interview_review != "off":
        return Decision(passed=float(score) >= threshold, score=round(float(score), 2), threshold=threshold,
                        next_stage=INTERVIEW_REVIEW, email_kind=STAGE_EMAILS[INTERVIEW_REVIEW])
    return _interview_pass(score, threshold, source)


def decide_after_review(score: float, source: str | None, *, clear: bool, role_key: str | None = None) -> Decision:
    """HR's call on an interview under review: clear it (normal pass route) or reject it."""
    threshold = pass_marks(role_key)["interview"]
    if not clear:
        return Decision(passed=False, score=round(float(score), 2), threshold=threshold, next_stage=INTERVIEW_REJECTED,
                        email_kind=STAGE_EMAILS[INTERVIEW_REJECTED])
    passed = _interview_pass(max(float(score), threshold), threshold, source)
    return Decision(**{**passed.__dict__, "score": round(float(score), 2)})


def thresholds(role_key: str | None = None) -> dict[str, float]:
    return pass_marks(role_key)


def stage_view(stage: str, source: str | None = None) -> dict[str, object]:
    meta = STAGES.get(stage, {"label": stage, "step": 0, "tone": "active", "final": False})
    if source == "drive" and stage == SELECTED:
        meta = {**meta, "label": "Selected – cleared all rounds"}
    return {"key": stage, **meta}
