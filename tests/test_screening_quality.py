"""Industry-level screening: interview key points + AI judge + HR review, code sandbox with hidden
tests, resume reading (two columns, scans, missing headings), bigger test bank with no repeats,
camera monitoring, and calibration of pass marks."""
from __future__ import annotations

import io
import json
import shutil
from pathlib import Path

import pytest

from conftest import SAMPLES, apply
from hr_management import db, pipeline, settings
from hr_management.engines import code_runner, sandbox
from hr_management.engines.coding_problems import PROBLEMS, problem_by_id
from hr_management.engines.interview_judge import evaluate_interview, review_reasons
from hr_management.engines.interview_keypoints import QUESTION_POINTS
from hr_management.services import interview as interview_service

GOOD_SPARK = ("A shuffle moves rows between partitions across executors during wide transformations like groupBy or join. Skew is when "
              "a few hot keys hold most rows, so one task runs much longer. I open the Spark UI, compare task durations and shuffle "
              "read sizes in the slow stage, then broadcast the small table, salt the hot key or enable AQE skew join.")
BUZZWORDS = ("I led the architecture of our platform and always focus on best practices, scalability and reliability. I drove alignment "
             "with stakeholders, made trade-offs, reduced latency and delivered value with ownership and validated outcomes.")
SPARK_Q = {"id": "q1", "question": "Explain Spark shuffle, partitioning, and data skew. How would you debug and fix a job that suddenly became slow?",
           "category": "Data", "topic": "data_engineering"}


def _env(monkeypatch, **values):
    for key, value in values.items():
        monkeypatch.setenv(key, value)
    settings.reload_settings()


def _to_interview(client, app_id: int) -> None:
    client.post(f"/api/applications/{app_id}/test/start", json={"proctor_ready": True})
    key = {q["id"]: q["answer_index"] for q in db.mock_test_for_application(app_id)["questions"]}
    done = client.post(f"/api/applications/{app_id}/test/submit", json={"answers": key}).json()
    assert done["application"]["stage"]["key"] == pipeline.INTERVIEW_PENDING


def _kinds(app_id: int) -> list[str]:
    return [row["kind"] for row in reversed(db.emails(app_id))]


# ------------------------------------------------------------------ 1. interview key points, AI judge, HR review

def test_key_points_reward_correct_answers_not_buzzwords():
    good = evaluate_interview([{"question_id": "q1", "answer": GOOD_SPARK}], [SPARK_Q], roles=("Data Engineer",))
    buzz = evaluate_interview([{"question_id": "q1", "answer": BUZZWORDS}], [SPARK_Q], roles=("Data Engineer",))
    assert good["score"] >= 85 and buzz["score"] <= 30
    assert all(point["rules"] for point in good["answers"][0]["key_points"])
    assert buzz["evaluation_mode"] == "rules_keypoints" and "does not address" in buzz["answers"][0]["improvements"][0]


def test_generic_answers_without_specifics_are_capped():
    star = {"id": "q1", "question": "Tell me about a disagreement over an implementation approach. How did you reach a decision?",
            "category": "Behavioral", "topic": "behavioral_leadership"}
    concrete = ("Last year my teammate wanted to cache API responses in Redis while I preferred a database index. I suggested we "
                "measure both on staging: the index cut the query from 900 ms to 40 ms. We agreed on the index; I wrote the migration.")
    good = evaluate_interview([{"question_id": "q1", "answer": concrete}], [star])
    buzz = evaluate_interview([{"question_id": "q1", "answer": BUZZWORDS}], [star])
    assert good["score"] >= 70 and buzz["score"] <= 40
    assert any("generic" in note for note in buzz["answers"][0]["improvements"])


def test_every_specific_key_point_matches_a_bank_question():
    from hr_management.engines.interview_questions import build_question_groups

    texts = {q.lower() for level in ("entry", "mid", "senior")
             for group in build_question_groups(("Data Engineer", "Backend Developer"), ("Python", "SQL", "Spark", "AWS"), level)
             for q in group["questions"]}
    for prefix in QUESTION_POINTS:
        assert any(text.startswith(prefix) for text in texts), prefix


def test_ai_judge_is_the_main_judge(monkeypatch):
    monkeypatch.setenv("HRM_LLM_API_KEY", "test-key")
    calls = []

    def fake_call_json(feature, **kwargs):
        calls.append(feature)
        assert "key_points" in kwargs["data"]["interview answers"]  # the AI sees the model key points
        return {"answers": [{"id": "q1", "key_points_made": [0, 1], "key_points_partly_made": [2], "factual_errors": ["Says AQE removes shuffles."],
                             "answers_the_question": True, "score": 60, "reason": "Covers shuffle and skew; fixes are vague."}],
                "summary": "Partly correct.", "strengths": ["Knows shuffles"], "improvements": ["Be specific about fixes"]}

    monkeypatch.setattr("hr_management.engines.llm_client.call_json", fake_call_json)
    report = evaluate_interview([{"question_id": "q1", "answer": GOOD_SPARK}], [SPARK_Q], roles=("Data Engineer",))
    answer = report["answers"][0]
    assert calls == ["interview_judge"] and report["evaluation_mode"] == "ai_judge"
    assert answer["score"] == round(0.8 * 60 + 0.2 * answer["rules_score"])  # AI 80%, rules 20%
    assert answer["key_points"][2]["ai"] == "partly" and answer["factual_errors"]
    reasons = review_reasons(report, pass_mark=75)
    assert any("disagree" in r for r in reasons)  # AI 60 vs rules 100


def test_low_interview_goes_to_hr_review_not_rejection(candidate_client, hr_client):
    client = candidate_client("asha@example.com")
    app_id = apply(client, "strong_resume_backend_developer.txt").json()["application"]["id"]
    _to_interview(client, app_id)
    questions = client.post(f"/api/applications/{app_id}/interview/start").json()["interview"]["questions"]
    assert all("expected_rows" not in (q.get("coding") or {}) for q in questions)  # SQL answers never reach the browser
    done = client.post(f"/api/applications/{app_id}/interview/complete", json={"answers": {q["id"]: BUZZWORDS for q in questions}}).json()
    assert done["application"]["stage"]["key"] == pipeline.INTERVIEW_REVIEW
    assert _kinds(app_id)[-1] == "interview_received"  # a thank-you, not a rejection

    detail = hr_client.get(f"/api/hr/recruitment/applications/{app_id}").json()["application"]
    review = detail["interview"]["review"]
    assert review["reasons"] and review["answers"][0]["key_points"]
    rejected = hr_client.post(f"/api/hr/recruitment/applications/{app_id}/interview-review", json={"clear": False, "note": "Off-topic answers"})
    assert rejected.json()["application"]["stage"]["key"] == pipeline.INTERVIEW_REJECTED
    assert _kinds(app_id)[-1] == "interview_rejection"
    assert hr_client.post(f"/api/hr/recruitment/applications/{app_id}/interview-review", json={"clear": True}).status_code == 409


def test_hr_can_clear_a_reviewed_interview(candidate_client, hr_client):
    client = candidate_client("ravi@example.com")
    app_id = apply(client, "strong_resume_backend_developer.txt").json()["application"]["id"]
    _to_interview(client, app_id)
    questions = client.post(f"/api/applications/{app_id}/interview/start").json()["interview"]["questions"]
    client.post(f"/api/applications/{app_id}/interview/complete", json={"answers": {q["id"]: "Not sure." for q in questions}})
    cleared = hr_client.post(f"/api/hr/recruitment/applications/{app_id}/interview-review", json={"clear": True, "note": "Strong in person"})
    assert cleared.json()["application"]["stage"]["key"] == pipeline.SELECTED  # HRM_AUTO_SELECT=true
    assert _kinds(app_id)[-1] == "selected"


def test_review_can_be_switched_off(monkeypatch):
    _env(monkeypatch, HRM_INTERVIEW_REVIEW="off")
    assert pipeline.decide_interview(40, review=True).next_stage == pipeline.INTERVIEW_REJECTED
    _env(monkeypatch, HRM_INTERVIEW_REVIEW="flagged")
    assert pipeline.decide_interview(40, review=True).next_stage == pipeline.INTERVIEW_REVIEW


def test_non_technical_roles_get_role_knowledge_questions(app):
    from hr_management.engines.interview_role_bank import family_for

    assert family_for("HR Executive") == "hr" and family_for("Business Analyst") == "business_analyst"
    assert family_for("Backend Developer") is None and family_for("Key Account Manager") == "sales"
    app = {"role_key": "hr-executive", "experience_years": 2}
    questions = interview_service.build_questions(app)
    assert not any(q.get("answer_mode") == "code" for q in questions)
    assert any(q.get("topic") == "role_hr" for q in questions) and questions[0]["topic"] == "job_fit"


# ------------------------------------------------------------------ 4. code sandbox with hidden tests

def test_reference_solutions_pass_hidden_tests():
    for problem in PROBLEMS:
        language = "sql" if problem.get("language") == "sql" else "python"
        result = code_runner.grade(problem["id"], language, problem["reference"])
        assert result["executed"] and result["passed"] == result["total"], (problem["id"], result.get("failures"))


def test_brute_force_fails_the_large_hidden_case():
    brute = ("def pair_with_sum(nums, target):\n    for i in range(len(nums)):\n        for j in range(i + 1, len(nums)):\n"
             "            if nums[i] + nums[j] == target:\n                return [i, j]\n")
    result = code_runner.grade("pair-with-target-sum", "python", brute)
    assert result["performance_passed"] is False and result["passed"] == result["total"] - 1


def test_hard_coded_sql_fails_the_hidden_data_set():
    result = code_runner.grade("sql-second-highest", "sql", "SELECT 70000 AS second_highest;")
    assert result["passed"] == 1 and result["total"] == 2


@pytest.mark.parametrize("code", [
    "def pair_with_sum(n, t):\n    return open('/etc/passwd').read()",
    "import os\ndef pair_with_sum(n, t):\n    return os.system('id')",
    "import subprocess\ndef pair_with_sum(n, t):\n    return 1",
    "def pair_with_sum(n, t):\n    import socket\n    return 1",
    "import os\ndef pair_with_sum(n, t):\n    return os.environ.get('HRM_SECRET_KEY', 'none')",
])
def test_sandbox_blocks_escapes(code):
    result = sandbox.run_function("python", code, "pair_with_sum", [[[1, 2], 3]])
    values = [r.get("value") for r in result["results"] if r.get("ok")]
    assert all(v in (None, "none") for v in values)
    assert not any("root:" in str(v) for v in values)


@pytest.mark.skipif(not sandbox.node_binary(), reason="Node.js not installed")
def test_javascript_runs_in_an_empty_context():
    good = "function pairWithSum(nums, t) { const m = new Map(); for (let i = 0; i < nums.length; i++) { if (m.has(t - nums[i])) return [m.get(t - nums[i]), i]; m.set(nums[i], i); } }"
    assert code_runner.grade("pair-with-target-sum", "javascript", good)["passed"] == 11
    escape = "function pairWithSum() { return typeof require + typeof process + typeof this.constructor.constructor('return this')().process; }"
    out = sandbox.run_function("javascript", escape, "pairWithSum", [[1]])
    assert out["results"][0]["value"] == "undefinedundefinedundefined"


def test_candidate_can_run_sample_tests(candidate_client):
    client = candidate_client("kiran@example.com")
    app_id = apply(client, "strong_resume_backend_developer.txt").json()["application"]["id"]
    _to_interview(client, app_id)
    questions = client.post(f"/api/applications/{app_id}/interview/start").json()["interview"]["questions"]
    coding = next(q for q in questions if q.get("coding"))
    reference = problem_by_id(coding["coding"]["problem_id"])["reference"]
    result = client.post(f"/api/applications/{app_id}/interview/run", json={"question_id": coding["id"], "code": reference}).json()["result"]
    assert result["executed"] and result["passed"] == result["total"] == (1 if coding["coding"]["language"] == "sql" else 2)
    stored = db.interview_for_application(app_id)["answers"][coding["id"]]["answer"]
    assert stored == reference  # running also saves the code


# ------------------------------------------------------------------ 2. resume reading and employer fit

@pytest.fixture(autouse=True)
def _database(app):
    """Every test here needs the schema and the role catalogue (created by the app)."""
    yield


def _score_file(path: Path) -> dict:
    from hr_management.engines.resume import parse_resume
    from hr_management.roles import get_role
    from hr_management.services.screening import score_text_for_role

    return score_text_for_role(parse_resume(path), get_role("backend-developer"), experience_years=4)


def test_two_column_pdf_is_read_column_by_column():
    report = _score_file(SAMPLES / "resume_two_column.pdf")
    plain = _score_file(SAMPLES / "strong_resume_backend_developer.txt")
    assert report["extraction"] == "columns" and abs(report["score"] - plain["score"]) <= 3


@pytest.mark.skipif(not shutil.which("tesseract"), reason="Tesseract OCR not installed")
def test_scanned_pdf_and_photo_are_read_with_ocr(tmp_path):
    scanned = _score_file(SAMPLES / "resume_scanned.pdf")
    assert scanned["extraction"] == "ocr" and scanned["score"] >= 75
    import pypdfium2 as pdfium

    photo = tmp_path / "resume.jpg"
    pdfium.PdfDocument(str(SAMPLES / "resume_scanned.pdf"))[0].render(scale=2).to_pil().convert("RGB").save(photo, quality=60)
    assert _score_file(photo)["extraction"] == "ocr"


def test_missing_headings_do_not_sink_a_good_resume(tmp_path):
    text = (SAMPLES / "strong_resume_backend_developer.txt").read_text()
    no_headings = "\n".join(line for line in text.splitlines() if not (line.isupper() and line.strip()))
    one_paragraph = " ".join(text.split())
    plain = _score_file(SAMPLES / "strong_resume_backend_developer.txt")["score"]
    for variant in (no_headings, one_paragraph):
        path = tmp_path / "r.txt"
        path.write_text(variant)
        report = _score_file(path)
        assert report["score"] >= plain - 6, report["score"]
        assert report.get("sections_recovered") and "no standard section headings" in report["improvements"][0]
    weak = _score_file(SAMPLES / "weak_resume.txt")["score"]
    assert weak < 40


def test_employer_fit_keeps_the_format_score_as_feedback(monkeypatch):
    report = _score_file(SAMPLES / "strong_resume_backend_developer.txt")
    assert report["scoring"] == "employer" and report["ats_format_score"] >= report["score"] - 10
    assert [row["max"] for row in report["score_breakdown"]] == [40, 45, 10, 5]
    _env(monkeypatch, HRM_ATS_SCORING="ats")
    assert "scoring" not in _score_file(SAMPLES / "strong_resume_backend_developer.txt")


def test_ats_benchmark_stays_in_band():
    from hr_management.engines.ats_calibration import run_calibration_benchmark

    result = run_calibration_benchmark()
    assert result["band_coverage"] >= 0.9 and result["employer_order_ok"] >= 0.9


# ------------------------------------------------------------------ 3. test bank, no repeats, camera monitoring

def test_bank_is_bigger_and_well_formed():
    from collections import Counter

    from hr_management.engines.mock_test import BANK, build_mock_test

    assert len(BANK) >= 450
    assert len({q["id"] for q in BANK}) == len(BANK)
    assert all(len(set(q["options"])) == 4 and 0 <= q["answer_index"] < 4 for q in BANK)
    topics = Counter(q["topic"] for q in BANK)
    assert all(topics[t] >= 15 for t in ("hr_recruitment", "hr_operations", "sales", "finance_accounting", "business_analysis"))
    hr_test = build_mock_test({"title": "HR Executive", "description": "Recruitment, onboarding, payroll and labour law."},
                              {"skills": "Recruitment, Payroll, HRMS"}, seed="s", allow_llm=False)
    assert sum(q["topic"].startswith("hr_") for q in hr_test["questions"]) >= 10


def test_candidate_never_sees_the_same_questions_twice(candidate_client, monkeypatch):
    _env(monkeypatch, HRM_ATS_PASS_SCORE="60")  # so the same resume is shortlisted for two openings
    client = candidate_client("meena@example.com")
    first = apply(client, "strong_resume_backend_developer.txt").json()["application"]["id"]
    client.post(f"/api/applications/{first}/test/start", json={})
    second = apply(client, "strong_resume_backend_developer.txt", role_key="data-analyst").json()["application"]
    assert second["stage"]["key"] == pipeline.TEST_PENDING
    client.post(f"/api/applications/{second['id']}/test/start", json={})
    one = {q["id"] for q in db.mock_test_for_application(first)["questions"]}
    two = {q["id"] for q in db.mock_test_for_application(second["id"])["questions"]}
    assert not one & two


def test_camera_monitoring_is_enforced_and_ends_the_test(candidate_client, hr_client, monkeypatch):
    _env(monkeypatch, HRM_PROCTORING="camera", HRM_PROCTOR_TERMINATE_AFTER="3")
    client = candidate_client("zoya@example.com")
    app_id = apply(client, "strong_resume_backend_developer.txt").json()["application"]["id"]
    refused = client.post(f"/api/applications/{app_id}/test/start", json={})
    assert refused.status_code == 409 and "camera" in refused.json()["detail"].lower()
    test = client.post(f"/api/applications/{app_id}/test/start", json={"proctor_ready": True}).json()["test"]
    assert test["proctoring"] and test["monitoring"]["status"] == "active"

    post = lambda signal, event: client.post(f"/api/applications/{app_id}/proctor/event",  # noqa: E731
                                             json={"kind": "mock_test", "signal": signal, "event_id": event}).json()
    assert post("multiple_faces", "e1")["action"] == "warning"
    assert post("multiple_faces", "e2")["action"] == "duplicate"  # same incident within 10 s
    assert post("face_absent", "e3")["warnings"] == 2
    ended = post("tab_hidden", "e4")
    assert ended["status"] == "terminated" and "3 of 3" in ended["reason"]
    assert client.post(f"/api/applications/{app_id}/proctor/event", json={"kind": "mock_test", "signal": "nope", "event_id": "x"}).status_code in (400, 409)

    saved = client.post(f"/api/applications/{app_id}/test/autosave", json={"answers": {}}).json()
    assert saved["ended"]  # graded on the saved answers
    detail = hr_client.get(f"/api/hr/recruitment/applications/{app_id}").json()["application"]
    assert detail["test"]["status"] == "completed" and len(detail["test"]["monitoring"]["events"]) == 4
    flags = " ".join(f["text"] for f in detail["evaluation"]["scorecard"]["integrity"])
    assert "Camera monitoring stopped the mock test" in flags


# ------------------------------------------------------------------ 5. calibration of pass marks

def test_calibration_recommends_and_applies_pass_marks(app, hr_client, monkeypatch):
    from hr_management.services import calibration

    good = calibration.analyse([70, 72, 75, 78, 80, 82, 85, 88, 90, 92], [30, 35, 40, 45, 50, 55, 60, 62, 65, 68], current=75)
    assert good["enough"] and good["auc"] == 1.0 and good["recommended"] == 70  # keeps >= 90% of good hires
    noisy = calibration.analyse([50, 60, 70], [55, 65, 75], current=75)
    assert not noisy["enough"] and noisy["recommended"] is None

    strong = (SAMPLES / "strong_resume_backend_developer.txt").read_bytes()
    weak = (SAMPLES / "weak_resume.txt").read_bytes()
    files = [("files", ("good.txt", strong, "text/plain")), ("files", ("bad.txt", weak, "text/plain")),
             ("files", ("good-copy.txt", strong, "text/plain"))]
    up = hr_client.post("/api/hr/recruitment/calibration/backend-developer/upload", files=files).json()
    assert up["added"] == 2 and up["skipped"] == 1  # the same file is not added twice
    samples = {s["file_name"]: s for s in up["calibration"]["samples"]}
    hr_client.patch(f"/api/hr/recruitment/calibration/samples/{samples['good.txt']['id']}", json={"outcome": "good"})
    hr_client.patch(f"/api/hr/recruitment/calibration/samples/{samples['bad.txt']['id']}", json={"outcome": "bad"})
    view = hr_client.get("/api/hr/recruitment/calibration/backend-developer").json()
    assert view["labelled"] == {"good": 1, "bad": 1, "unlabelled": 0} and view["stages"]["ats"]["auc"] == 1.0

    applied = hr_client.post("/api/hr/recruitment/calibration/backend-developer/pass-mark", json={"stage": "ats", "value": 60, "scope": "opening"})
    assert applied.json()["calibration"]["pass_marks"]["ats"] == 60
    assert pipeline.decide_ats(65, "backend-developer").passed and not pipeline.decide_ats(65, "data-analyst").passed
    hr_client.post("/api/hr/recruitment/calibration/backend-developer/pass-mark", json={"stage": "ats", "reset": True, "scope": "opening"})
    assert pipeline.pass_marks("backend-developer")["ats"] == 75


def test_only_hr_admins_change_pass_marks(app):
    from fastapi.testclient import TestClient

    from hr_management.services.accounts import create_account

    account, password = create_account(email="hr2@kairoz.test", full_name="Hari HR", role="hr", password="HrUser2026xx")
    db.update("accounts", account["id"], {"must_change_password": 0})
    client = TestClient(app)
    client.post("/api/auth/login", json={"user_id": account["user_id"], "password": "HrUser2026xx"})
    response = client.post("/api/hr/recruitment/calibration/backend-developer/pass-mark", json={"stage": "ats", "value": 10})
    assert response.status_code == 403


def test_non_technical_role_overrides_editor_heuristic(app, monkeypatch):
    monkeypatch.setattr(interview_service, "select_job_interview_sequence", lambda *args, **kwargs: [
        {"id": "q1", "topic": "job_fit", "question": "How do you decide when work is ready to release?",
         "answer_mode": "code", "editor_language": "r"}
    ])
    questions = interview_service.build_questions({"role_key": "hr-executive", "experience_years": 2})
    assert questions[0]["answer_mode"] == "text"
    assert questions[0]["editor_language"] == ""
