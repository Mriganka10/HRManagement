"""Run a candidate's interview code against test cases, isolated from the portal.

Used by ``code_runner`` (the portal side) directly, or inside the separate code-runner
service (``python -m hr_management code-runner``), which is how production runs it.

Layers of isolation for one run:

- a fresh temporary folder per run, deleted afterwards; an empty environment (no
  secrets, no AWS credentials); its own process group, killed at the time limit;
- operating-system limits: CPU seconds, memory, file size, and no new processes;
- **Python**: ``python -I -S -B`` plus an audit hook installed before the candidate's
  code runs. It blocks file access outside the run folder and the standard library,
  sockets, subprocesses, ``ctypes`` and other escape hatches;
- **JavaScript**: Node's permission model (no file access outside the run folder, no
  child processes or workers) and the code runs inside a ``vm`` context that holds no
  Node objects at all (no ``require``, ``process`` or timers);
- **SQL**: an in-memory SQLite database with only the problem's tables. An authorizer
  allows reading only (no ATTACH, PRAGMA or writes), with a step and size limit.

The test inputs go to the child, never the expected answers: the portal compares the
outputs, so a program cannot "pass" by printing a result line.

Java and C++ are not executed (``supported: False``); their answers are reviewed by
the AI judge and HR.
"""
from __future__ import annotations

import json
import math
import os
import re
import secrets
import shutil
import signal
import sqlite3
import subprocess
import sys
import tempfile
import time
from functools import lru_cache

try:  # imported here, not in the child before exec (imports there could deadlock)
    import resource
except ImportError:  # Windows: limits are not available; use the code-runner service on Linux
    resource = None  # type: ignore[assignment]
from pathlib import Path
from typing import Any

LANGUAGES = ("python", "javascript", "sql")
MAX_CODE_CHARS = 20_000
MAX_OUTPUT_BYTES = 2_000_000
CASE_SECONDS = 2.0          # per test case (wall clock)
RUN_SECONDS_CAP = 20.0      # whole run
MEMORY_MB = 512
SQL_STEP_LIMIT = 5_000_000  # SQLite VM instructions
IDENTIFIER = re.compile(r"^[A-Za-z_$][A-Za-z0-9_$]{0,63}$")

# ---------------------------------------------------------------------------------- python

PY_HARNESS = r'''
import json, os, signal, sys, time, io
_out = os.dup(1)
_payload = json.loads(sys.stdin.read())
_marker = _payload["marker"]
_entry = _payload["entry"]
_cases = _payload["cases"]
_limit = float(_payload["case_seconds"])
with open("solution.py", encoding="utf-8") as _fh:
    _src = _fh.read()
_root = os.path.realpath(os.getcwd())
_stdlib = tuple(os.path.realpath(p) for p in {sys.prefix, sys.base_prefix, getattr(sys, "_stdlib_dir", "") or sys.prefix} if p)
_BLOCKED = {"subprocess.Popen", "os.system", "os.exec", "os.posix_spawn", "os.spawn", "os.fork", "os.forkpty",
            "os.kill", "os.killpg", "os.remove", "os.rename", "os.rmdir", "os.mkdir", "os.chmod", "os.chown",
            "os.link", "os.symlink", "os.truncate", "os.utime", "os.listdir", "os.scandir", "os.chdir",
            "os.putenv", "os.unsetenv", "os.startfile", "shutil.rmtree", "shutil.copyfile", "shutil.move",
            "socket.__new__", "socket.connect", "socket.bind", "socket.getaddrinfo", "socket.gethostbyname",
            "ctypes.dlopen", "ctypes.dlsym", "ctypes.cdata", "ctypes.call_function", "mmap.__new__",
            "urllib.Request", "webbrowser.open", "resource.setrlimit", "resource.prlimit", "sys.addaudithook",
            "sys.setprofile", "sys.settrace", "signal.pthread_kill", "pty.spawn", "os.setuid", "os.setgid"}
_BLOCKED_MODULES = {"ctypes", "_ctypes", "cffi", "subprocess", "_posixsubprocess", "socket", "_socket", "ssl",
                    "multiprocessing", "_multiprocessing", "pty", "fcntl", "mmap", "resource", "signal", "_signal",
                    "urllib", "http", "ftplib", "smtplib", "telnetlib", "asyncio", "selectors", "select", "importlib.util"}

def _hook(event, args):
    if event == "open":
        path, mode, flags = args
        if isinstance(path, int) or path is None:
            return
        real = os.path.realpath(os.fsdecode(path))
        writing = bool(flags & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_APPEND | os.O_TRUNC)) or any(c in str(mode or "") for c in "wax+")
        if writing or not (real == _root or real.startswith(_root + os.sep) or real.startswith(_stdlib)):
            raise PermissionError("File access is not allowed in interview code.")
    elif event in _BLOCKED or event.startswith(("os.exec", "os.spawn", "os.posix_spawn")):
        raise PermissionError(f"{event} is not allowed in interview code.")
    elif event == "import" and args and str(args[0]).split(".")[0] in _BLOCKED_MODULES:
        raise ImportError(f"import {args[0]} is not allowed in interview code.")

class _Timeout(BaseException):
    pass

def _alarm(signum, frame):
    raise _Timeout()

def _norm(value, depth=0):
    if depth > 50:
        raise ValueError("Return value is nested too deeply.")
    if isinstance(value, bool) or value is None or isinstance(value, (int, str)):
        return value
    if isinstance(value, float):
        return value if value == value and value not in (float("inf"), float("-inf")) else str(value)
    if isinstance(value, (list, tuple)):
        return [_norm(v, depth + 1) for v in value]
    if isinstance(value, (set, frozenset)):
        items = [_norm(v, depth + 1) for v in value]
        try:
            return sorted(items)
        except TypeError:
            return items
    if isinstance(value, dict):
        return {str(k): _norm(v, depth + 1) for k, v in value.items()}
    raise TypeError(f"Return a list, number, string, boolean or dict (got {type(value).__name__}).")

def _emit(obj):
    os.write(_out, (_marker + json.dumps(obj) + "\n").encode())

_captured = io.StringIO()
sys.stdout = _captured
sys.stderr = _captured
if hasattr(signal, "setitimer"):
    signal.signal(signal.SIGALRM, _alarm)

    def _arm(seconds):
        signal.setitimer(signal.ITIMER_REAL, seconds)

    def _disarm():
        signal.setitimer(signal.ITIMER_REAL, 0)
else:  # Windows has no SIGALRM: a timer thread interrupts the main thread instead
    import threading, _thread
    _timer = [None]

    def _arm(seconds):
        _timer[0] = threading.Timer(seconds, _thread.interrupt_main)
        _timer[0].daemon = True
        _timer[0].start()

    def _disarm():
        if _timer[0] is not None:
            _timer[0].cancel()
sys.addaudithook(_hook)
_ns = {"__name__": "solution"}
try:
    exec(compile(_src, "solution.py", "exec"), _ns)
    _fn = _ns.get(_entry)
    if not callable(_fn):
        raise NameError(f"Keep the function name {_entry} so the tests can call it.")
except _Timeout:
    _emit({"fatal": "Your code took too long to load."})
    raise SystemExit(0)
except BaseException as exc:
    _emit({"fatal": f"{type(exc).__name__}: {exc}"[:400]})
    raise SystemExit(0)
_timeouts = 0
for _i, _args in enumerate(_cases):
    if _timeouts >= 2:  # an endless loop would time out on every case: stop early
        _emit({"i": _i, "ok": False, "error": "Not run: earlier tests ran out of time", "ms": 0.0})
        continue
    _start = time.perf_counter()
    try:
        _arm(_limit)
        try:
            _value = _fn(*_args)
        finally:
            _disarm()
        _result = {"i": _i, "ok": True, "value": _norm(_value)}
    except (_Timeout, KeyboardInterrupt):
        _timeouts += 1
        _result = {"i": _i, "ok": False, "error": f"Time limit exceeded ({_limit:g} s)"}
    except RecursionError:
        _result = {"i": _i, "ok": False, "error": "RecursionError: maximum recursion depth exceeded"}
    except MemoryError:
        _result = {"i": _i, "ok": False, "error": "MemoryError: the solution used too much memory"}
    except BaseException as exc:
        _result = {"i": _i, "ok": False, "error": f"{type(exc).__name__}: {exc}"[:300]}
    _result["ms"] = round((time.perf_counter() - _start) * 1000, 1)
    try:
        _emit(_result)
    except (TypeError, ValueError) as exc:
        _emit({"i": _i, "ok": False, "error": f"Return value could not be read: {exc}"[:300], "ms": _result["ms"]})
_emit({"done": True, "stdout": _captured.getvalue()[-1500:]})
'''

# ---------------------------------------------------------------------------------- javascript

JS_HARNESS = r'''
"use strict";
const fs = require("fs");
const vm = require("vm");
const payload = JSON.parse(fs.readFileSync(0, "utf8"));
const code = fs.readFileSync("solution.js", "utf8");
const marker = payload.marker;
const ms = Math.round(payload.case_seconds * 1000);
const emit = (obj) => fs.writeSync(1, marker + JSON.stringify(obj) + "\n");
// A context with no Node objects: no require, process, Buffer or timers can be reached from it.
const context = vm.createContext(Object.create(null), { codeGeneration: { strings: true, wasm: false }, microtaskMode: "afterEvaluate" });
vm.runInContext(`globalThis.__log = [];
  globalThis.console = { log: (...a) => { if (__log.length < 200) __log.push(a.map(String).join(" ")); } };
  console.error = console.warn = console.info = console.log;`, context, { timeout: 500 });
let script;
try {
  script = new vm.Script(code, { filename: "solution.js" });  // syntax errors are reported here
} catch (err) {
  emit({ fatal: String(err && err.name ? `${err.name}: ${err.message}` : err).slice(0, 400) });
  process.exit(0);
}
try {
  script.runInContext(context, { timeout: ms });
  vm.runInContext(`globalThis.__entry = (typeof ${payload.entry} === "function") ? ${payload.entry} : undefined;
    if (typeof __entry !== "function") throw new Error("Keep the function name ${payload.entry} so the tests can call it.")`, context, { timeout: 500 });
} catch (err) {
  let text = "Error";
  try { context.__err = err; text = vm.runInContext("String(__err)", context, { timeout: 200 }); } catch (_) { /* unreadable error */ }
  emit({ fatal: String(text).slice(0, 400) });
  process.exit(0);
}
vm.runInContext(`globalThis.__run = (function (argsJson) {
  const norm = (v, d) => {
    if (d > 50) throw new Error("Return value is nested too deeply.");
    if (v === undefined) return null;
    if (v instanceof Set) return Array.from(v, (x) => norm(x, d + 1));
    if (v instanceof Map) { const o = {}; for (const [k, x] of v) o[String(k)] = norm(x, d + 1); return o; }
    if (Array.isArray(v)) return v.map((x) => norm(x, d + 1));
    if (v && typeof v === "object") { const o = {}; for (const k of Object.keys(v)) o[k] = norm(v[k], d + 1); return o; }
    if (typeof v === "number" && !Number.isFinite(v)) return String(v);
    return v;
  };
  try { return JSON.stringify({ ok: true, value: norm(__entry(...JSON.parse(argsJson)), 0) }); }
  catch (e) { return JSON.stringify({ ok: false, error: String(e && e.message !== undefined ? (e.name || "Error") + ": " + e.message : e).slice(0, 300) }); }
})`, context, { timeout: 500 });
let timeouts = 0;
payload.cases.forEach((args, i) => {
  if (timeouts >= 2) { emit({ ok: false, error: "Not run: earlier tests ran out of time", i, ms: 0 }); return; }
  const start = process.hrtime.bigint();
  let result;
  try {
    // Every call runs under the vm time limit (a plain call from here would not be limited).
    const text = vm.runInContext(`__run(${JSON.stringify(JSON.stringify(args))})`, context, { timeout: ms });
    result = typeof text === "string" ? JSON.parse(text) : { ok: false, error: "No result" };
  } catch (err) {
    const timedOut = /timed out/i.test(String(err && err.message));
    if (timedOut) timeouts += 1;
    result = { ok: false, error: timedOut ? `Time limit exceeded (${payload.case_seconds} s)` : "RangeError or crash while running" };
  }
  result.i = i;
  result.ms = Number(process.hrtime.bigint() - start) / 1e6;
  emit(result);
});
let logs = "";
try { logs = vm.runInContext("__log.join('\\n').slice(-1500)", context, { timeout: 200 }); } catch (_) { /* ignore */ }
emit({ done: true, stdout: String(logs) });
'''


# ---------------------------------------------------------------------------------- helpers

def _same(got: Any, want: Any) -> bool:
    """Exact comparison with JSON semantics; numbers compare with a small tolerance."""
    if isinstance(want, bool) or isinstance(got, bool):
        return isinstance(want, bool) and isinstance(got, bool) and got is want
    if isinstance(want, (int, float)) and isinstance(got, (int, float)):
        return math.isclose(float(got), float(want), rel_tol=1e-9, abs_tol=1e-6)
    if isinstance(want, list) and isinstance(got, list):
        return len(want) == len(got) and all(_same(g, w) for g, w in zip(got, want))
    if isinstance(want, dict) and isinstance(got, dict):
        return want.keys() == got.keys() and all(_same(got[k], want[k]) for k in want)
    return got == want


@lru_cache(maxsize=1)
def node_binary() -> tuple[str, str] | None:
    """(path, permission flag) for Node, or None when Node is not installed."""
    path = shutil.which(os.getenv("HRM_NODE_BINARY", "node"))
    if not path:
        return None
    try:
        version = subprocess.run([path, "--version"], capture_output=True, text=True, timeout=5).stdout.strip().lstrip("v")
        major, minor = (int(part) for part in version.split(".")[:2])
    except (OSError, ValueError, subprocess.SubprocessError):
        return None
    if major > 22 or (major == 22 and minor >= 13):
        return path, "--permission"
    if major >= 20:
        return path, "--experimental-permission"
    return path, ""  # Node 18: still isolated by the vm context, but without the permission model


def _uid_tasks() -> int:
    """Processes + threads owned by this user (RLIMIT_NPROC counts all of them)."""
    uid = str(os.getuid())
    total = 0
    for entry in os.listdir("/proc"):
        if not entry.isdigit():
            continue
        try:
            status = Path(f"/proc/{entry}/status").read_text()
        except OSError:
            continue
        uid_line = next((line for line in status.splitlines() if line.startswith("Uid:")), "")
        if uid_line.split()[1:2] == [uid]:
            threads = next((line for line in status.splitlines() if line.startswith("Threads:")), "Threads: 1")
            total += int(threads.split()[1])
    return total


def _limits(cpu_seconds: int, memory: bool, extra_tasks: int) -> Any:
    def apply() -> None:
        os.setsid()
        if resource is None:
            return
        resource.setrlimit(resource.RLIMIT_CPU, (cpu_seconds, cpu_seconds + 1))
        resource.setrlimit(resource.RLIMIT_FSIZE, (1_000_000, 1_000_000))
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
        if memory:
            resource.setrlimit(resource.RLIMIT_AS, (MEMORY_MB * 1024 * 1024, MEMORY_MB * 1024 * 1024))
        if extra_tasks >= 0:
            resource.setrlimit(resource.RLIMIT_NPROC, (extra_tasks, extra_tasks))
    return apply


def _run_child(command: list[str], workdir: Path, stdin: str, *, timeout: float, cpu_seconds: int,
               memory: bool, nproc: int) -> tuple[str, bool]:
    """Run one child; returns (stdout text, timed_out)."""
    env = {"PATH": "/usr/local/bin:/usr/bin:/bin", "HOME": str(workdir), "LANG": "C.UTF-8", "PYTHONHASHSEED": "0",
           "PYTHONIOENCODING": "utf-8", "TMPDIR": str(workdir)}
    if os.name == "nt":  # Windows programs need these to start; they hold no secrets
        env.update({k: os.environ[k] for k in ("SYSTEMROOT", "WINDIR") if k in os.environ}, PATH="", TEMP=str(workdir), TMP=str(workdir))
    process = subprocess.Popen(
        command, cwd=workdir, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
        preexec_fn=_limits(cpu_seconds, memory, nproc) if os.name == "posix" else None, close_fds=True,  # noqa: PLW1509
    )
    try:
        out, _ = process.communicate(stdin.encode(), timeout=timeout)
        return out[:MAX_OUTPUT_BYTES].decode("utf-8", "replace"), False
    except subprocess.TimeoutExpired:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError, AttributeError):
            process.kill()
        out, _ = process.communicate()
        return (out or b"")[:MAX_OUTPUT_BYTES].decode("utf-8", "replace"), True


def _parse(output: str, marker: str, count: int, timed_out: bool) -> tuple[list[dict], str, str]:
    """Results by test index, a fatal error (if any) and the program's printed output."""
    results: dict[int, dict] = {}
    fatal, printed = "", ""
    for line in output.splitlines():
        if not line.startswith(marker):
            continue
        try:
            item = json.loads(line[len(marker):])
        except json.JSONDecodeError:
            continue
        if "fatal" in item:
            fatal = str(item["fatal"])
        elif item.get("done"):
            printed = str(item.get("stdout") or "")
        elif isinstance(item.get("i"), int) and 0 <= item["i"] < count and item["i"] not in results:
            results[item["i"]] = item
    ordered = []
    for index in range(count):
        if index in results:
            ordered.append(results[index])
        elif fatal:
            ordered.append({"i": index, "ok": False, "error": "Not run: " + fatal})
        else:
            ordered.append({"i": index, "ok": False, "error": "Time limit exceeded" if timed_out else "The program stopped (crash or memory limit)."})
    return ordered, fatal, printed


# ---------------------------------------------------------------------------------- runners

def run_function(language: str, code: str, entry: str, cases: list[list[Any]], *, case_seconds: float = CASE_SECONDS) -> dict:
    """Run ``entry(*args)`` for every case. Outputs only; the caller compares them."""
    if language not in ("python", "javascript"):
        return {"supported": False, "error": f"{language} code is not executed; it is reviewed by the AI judge and HR."}
    if not IDENTIFIER.match(entry or ""):
        return {"supported": True, "error": "Invalid function name.", "results": []}
    code = (code or "")[:MAX_CODE_CHARS]
    marker = "@@HRM" + secrets.token_hex(8) + "@@"
    payload = json.dumps({"marker": marker, "entry": entry, "cases": cases, "case_seconds": case_seconds})
    timeout = min(RUN_SECONDS_CAP, 2.0 + case_seconds * max(1, len(cases)))
    cpu = int(math.ceil(timeout)) + 1
    started = time.monotonic()
    with tempfile.TemporaryDirectory(prefix="hrm-run-") as tmp:
        workdir = Path(tmp)
        os.chmod(workdir, 0o700)
        if language == "python":
            (workdir / "solution.py").write_text(code, encoding="utf-8")
            (workdir / "harness.py").write_text(PY_HARNESS, encoding="utf-8")
            command = [sys.executable, "-I", "-S", "-B", "harness.py"]
            output, timed_out = _run_child(command, workdir, payload, timeout=timeout, cpu_seconds=cpu, memory=True, nproc=0)
        else:
            node = node_binary()
            if node is None:
                return {"supported": False, "error": "JavaScript is not available on this server, so the code was reviewed without running it."}
            path, flag = node
            (workdir / "solution.js").write_text(code, encoding="utf-8")
            (workdir / "harness.js").write_text(JS_HARNESS, encoding="utf-8")
            command = [path, "--max-old-space-size=256", "--stack-size=4000"]
            if flag:
                command += [flag, f"--allow-fs-read={workdir}"]
            command.append(str(workdir / "harness.js"))
            # Node needs its own worker threads, which count against RLIMIT_NPROC.
            output, timed_out = _run_child(command, workdir, payload, timeout=timeout, cpu_seconds=cpu, memory=False,
                                           nproc=_uid_tasks() + 48 if os.name == "posix" else -1)
    results, fatal, printed = _parse(output, marker, len(cases), timed_out)
    return {"supported": True, "results": results, "error": fatal, "stdout": printed,
            "elapsed_ms": round((time.monotonic() - started) * 1000)}


def run_sql(query: str, setup: str) -> dict:
    """Run one read-only query against an in-memory database built from ``setup``."""
    query = re.sub(r"(?:\s|;|--[^\n]*)+$", "", (query or "").strip())
    if not re.search(r"(?i)\b(select|with)\b", query):
        return {"supported": True, "error": "Write a SELECT query.", "rows": None}
    conn = sqlite3.connect(":memory:")
    try:
        conn.executescript(setup)
        if hasattr(conn, "setlimit"):
            conn.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, 1_000_000)
            conn.setlimit(sqlite3.SQLITE_LIMIT_SQL_LENGTH, 50_000)
        allowed = {sqlite3.SQLITE_SELECT, sqlite3.SQLITE_READ, sqlite3.SQLITE_FUNCTION, getattr(sqlite3, "SQLITE_RECURSIVE", 33)}
        conn.set_authorizer(lambda action, *_: sqlite3.SQLITE_OK if action in allowed else sqlite3.SQLITE_DENY)
        steps = {"n": 0}
        deadline = time.monotonic() + CASE_SECONDS

        def progress() -> int:
            steps["n"] += 1000
            return 1 if steps["n"] > SQL_STEP_LIMIT or time.monotonic() > deadline else 0

        conn.set_progress_handler(progress, 1000)
        started = time.monotonic()
        try:
            cursor = conn.execute(query)
            rows = [list(row) for row in cursor.fetchmany(2000)]
        except (sqlite3.Warning, sqlite3.ProgrammingError) as exc:
            if "one statement" not in str(exc):
                return {"supported": True, "error": str(exc)[:300], "rows": None}
            return {"supported": True, "error": "Write a single query (one statement).", "rows": None}
        except sqlite3.Error as exc:
            message = str(exc)
            if "interrupted" in message:
                message = "Time limit exceeded"
            elif "not authorized" in message:
                message = "Only SELECT queries are allowed."
            return {"supported": True, "error": message[:300], "rows": None}
        return {"supported": True, "error": "", "rows": rows, "elapsed_ms": round((time.monotonic() - started) * 1000, 1)}
    finally:
        conn.close()


def compare_rows(got: list[list[Any]] | None, want: list[list[Any]], ordered: bool) -> bool:
    if got is None:
        return False
    def key(row: list[Any]) -> str:
        return json.dumps(row, default=str)
    if ordered:
        return len(got) == len(want) and all(_same(list(g), list(w)) for g, w in zip(got, want))
    return sorted(map(key, got)) == sorted(map(key, want))


def same_value(got: Any, want: Any) -> bool:
    return _same(got, want)
