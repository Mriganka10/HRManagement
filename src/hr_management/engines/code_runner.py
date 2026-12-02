"""Grade interview code by running it (the portal side of the sandbox).

``HRM_CODE_RUNNER`` chooses where candidate code runs:

- ``local`` (default): in a sandboxed child process on this server (``sandbox.py``).
  Fine for development and small single-server installs.
- ``service``: on the separate code-runner service at ``HRM_CODE_RUNNER_URL`` (started with
  ``python -m hr_management code-runner``). This is how AWS runs it: a sidecar container
  in the same ECS task with **no secrets**, a read-only file system and no Linux
  capabilities (it also drops the task-role credential address at start), so an escape
  from the sandbox reaches very little. Requests carry ``HRM_CODE_RUNNER_TOKEN``.
- ``off``: code is not executed; it is reviewed by the AI judge and HR (the old behaviour).

``grade`` returns pass/fail per test with the program's own errors, plus whether the
large (performance) case passed. Expected answers stay on the server.
"""
from __future__ import annotations

import json
import logging
import os
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from . import sandbox
from .coding_problems import problem_by_id
from .coding_tests import hidden_cases, sample_cases, sql_datasets

log = logging.getLogger(__name__)
SERVICE_TIMEOUT = 45


def mode() -> str:
    value = os.getenv("HRM_CODE_RUNNER", "local").strip().lower()
    return value if value in {"local", "service", "off"} else "local"


def runnable(language: str) -> bool:
    if mode() == "off":
        return False
    if language == "javascript" and mode() == "local":
        return sandbox.node_binary() is not None
    return language in sandbox.LANGUAGES


# ------------------------------------------------------------------ transport

def _execute(request: dict) -> dict:
    """Run one request locally or on the code-runner service."""
    if mode() == "service":
        return _remote(request)
    return execute_request(request)


def execute_request(request: dict) -> dict:
    """What the code-runner service does with one request (also used in local mode)."""
    kind = request.get("kind")
    if kind == "function":
        cases = request.get("cases") or []
        if not isinstance(cases, list) or len(cases) > 40:
            return {"supported": True, "error": "Too many test cases.", "results": []}
        return sandbox.run_function(str(request.get("language")), str(request.get("code") or ""), str(request.get("entry") or ""),
                                    cases, case_seconds=min(float(request.get("case_seconds") or sandbox.CASE_SECONDS), 5.0))
    if kind == "sql":
        return sandbox.run_sql(str(request.get("code") or ""), str(request.get("setup") or ""))
    return {"supported": False, "error": "Unknown request."}


def _remote(request: dict) -> dict:
    from . import http_client

    url = os.getenv("HRM_CODE_RUNNER_URL", "http://127.0.0.1:8090").rstrip("/") + "/run"
    try:
        response = http_client.post(url, json=request, timeout=SERVICE_TIMEOUT,
                                    headers={"X-Runner-Token": os.getenv("HRM_CODE_RUNNER_TOKEN", "")})
        response.raise_for_status()
        data = response.json()
        return data if isinstance(data, dict) else {"supported": False, "error": "The code runner gave no result."}
    except Exception as exc:  # the interview must still be scored if the runner is down
        log.warning("Code runner service unavailable (%s)", type(exc).__name__)
        return {"supported": False, "error": "The code runner was unavailable, so this answer was reviewed without running it.", "unavailable": True}


# ------------------------------------------------------------------ grading

def _function_cases(problem: dict, language: str, code: str, cases: list[dict]) -> dict:
    entry = (problem.get("entry") or {}).get(language) or (problem.get("entry") or {}).get("python", "")
    raw = _execute({"kind": "function", "language": language, "code": code, "entry": entry,
                    "cases": [case["args"] for case in cases]})
    if not raw.get("supported", False):
        return {"executed": False, "reason": raw.get("error") or "Not executed.", "unavailable": bool(raw.get("unavailable"))}
    outcomes = []
    for index, case in enumerate(cases):
        result = (raw.get("results") or [{}] * len(cases))[index] if index < len(raw.get("results") or []) else {}
        passed = bool(result.get("ok")) and sandbox.same_value(result.get("value"), case["expected"])
        outcomes.append({
            "passed": passed, "kind": case.get("kind", "sample"), "large": bool(case.get("large")),
            "error": "" if passed else (result.get("error") or "Wrong answer"), "ms": result.get("ms"),
            # Inputs and outputs are only returned for sample cases (they are visible anyway).
            **({"input": case["args"], "expected": case["expected"], "got": result.get("value")} if case.get("kind", "sample") == "sample" else {}),
        })
    return {"executed": True, "error": raw.get("error") or "", "stdout": raw.get("stdout") or "", "cases": outcomes}


def _sql_cases(problem: dict, code: str, sample_only: bool) -> dict:
    outcomes = []
    datasets = sql_datasets(problem["id"])[:1] if sample_only else sql_datasets(problem["id"])
    for index, (setup, expected) in enumerate(datasets):
        raw = _execute({"kind": "sql", "code": code, "setup": setup})
        if not raw.get("supported", False):
            return {"executed": False, "reason": raw.get("error") or "Not executed.", "unavailable": bool(raw.get("unavailable"))}
        want = [list(row) for row in expected]
        passed = not raw.get("error") and sandbox.compare_rows(raw.get("rows"), want, bool(problem.get("ordered", True)))
        outcomes.append({
            "passed": passed, "kind": "sample" if index == 0 else "hidden", "large": False,
            "error": "" if passed else (raw.get("error") or "The rows returned are not the expected result."),
            **({"got": (raw.get("rows") or [])[:20], "expected": want} if index == 0 else {}),
        })
    return {"executed": True, "error": "", "stdout": "", "cases": outcomes}


def _summary(result: dict, language: str) -> dict:
    if not result.get("executed"):
        return {"executed": False, "reason": result.get("reason", ""), "language": language,
                "unavailable": bool(result.get("unavailable")), "source": "server"}
    cases = result["cases"]
    large = [case for case in cases if case.get("large")]
    return {
        "executed": True, "source": "server", "language": language,
        "passed": sum(case["passed"] for case in cases), "total": len(cases),
        "performance_passed": all(case["passed"] for case in large) if large else None,
        "error": result.get("error", ""),
        "failures": [{"kind": case["kind"], "error": case["error"]} for case in cases if not case["passed"]][:5],
        "cases": cases,
    }


def run_samples(problem_id: str, language: str, code: str) -> dict:
    """The candidate's "Run sample tests" button: only the visible cases, with outputs."""
    problem = problem_by_id(problem_id)
    if not problem:
        return {"executed": False, "reason": "Unknown problem."}
    if problem.get("language") == "sql":
        language = "sql"
    if not runnable(language):
        return {"executed": False, "reason": f"{language} code is not run here; it is reviewed after you submit."}
    if language == "sql":
        result = _sql_cases(problem, code, sample_only=True)
    else:
        result = _function_cases(problem, language, code, [{**case, "kind": "sample"} for case in sample_cases(problem)])
    summary = _summary(result, language)
    summary["stdout"] = result.get("stdout", "")[:1500] if result.get("executed") else ""
    return summary


def grade(problem_id: str, language: str, code: str) -> dict:
    """The full hidden suite, run when the interview is submitted (results go to HR only)."""
    problem = problem_by_id(problem_id)
    if not problem:
        return {"executed": False, "reason": "Unknown problem.", "source": "server"}
    if problem.get("language") == "sql":
        language = "sql"
    if not (code or "").strip():
        return {"executed": False, "reason": "No code was submitted.", "source": "server", "language": language}
    if not runnable(language):
        return {"executed": False, "reason": f"{language} answers are not executed; reviewed by the AI judge and HR.",
                "source": "server", "language": language}
    if language == "sql":
        result = _sql_cases(problem, code, sample_only=False)
    else:
        result = _function_cases(problem, language, code, hidden_cases(problem))
    summary = _summary(result, language)
    for case in summary.get("cases", []):  # hidden inputs never leave the server, even to HR's browser
        case.pop("input", None)
    return summary


def grade_many(items: list[tuple[str, str, str]]) -> list[dict]:
    """Grade several answers in parallel (an interview has up to three coding problems)."""
    if not items:
        return []
    with ThreadPoolExecutor(max_workers=min(3, len(items))) as pool:
        return list(pool.map(lambda item: grade(*item), items))


def health() -> dict:
    return {"mode": mode(), "python": True, "javascript": runnable("javascript"), "sql": True}


def to_json(value: Any) -> str:
    return json.dumps(value, separators=(",", ":"))
