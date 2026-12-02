"""Hidden test cases for the interview coding problems.

The candidate sees the examples and can run the *sample* tests (the first two cases of
each problem). When the interview is submitted the server runs the *hidden* suite:

- every hand-written case in ``coding_problems.PROBLEMS``;
- six random cases (fixed seed, so every candidate gets the same suite);
- one large case that a brute-force O(n^2) or exponential solution cannot finish within
  the time limit (what "hidden tests" check in real coding screens);
- for SQL, the same query is also run on a second, different data set, so a query that
  hard-codes the visible answer fails.

Expected answers are computed by the problem's ``reference`` solution, which
``tests/test_screening_quality.py`` checks against every hand-written case. Hidden cases
never leave the server.
"""
from __future__ import annotations

import random
import sqlite3
import string
from functools import lru_cache
from typing import Any, Callable

from .coding_problems import PROBLEMS, problem_by_id

SAMPLE_COUNT = 2
RANDOM_CASES = 6
SEED = 20261202


def _ints(rng: random.Random, n: int, lo: int = -50, hi: int = 50) -> list[int]:
    return [rng.randint(lo, hi) for _ in range(n)]


def _word(rng: random.Random, letters: str, lo: int, hi: int) -> str:
    return "".join(rng.choice(letters) for _ in range(rng.randint(lo, hi)))


def _pair(rng: random.Random, n: int, at_end: bool = False) -> list[Any]:
    nums = rng.sample(range(-10 * n, 10 * n), n)
    # The large case puts the pair last, so a nested-loop search does all n^2/2 checks.
    i, j = (n - 2, n - 1) if at_end else sorted(rng.sample(range(n), 2))
    target = nums[i] + nums[j]
    # Make the answer unique: drop any other pair that also sums to target.
    seen: dict[int, int] = {}
    for k, x in enumerate(nums):
        if k not in (i, j) and target - x in seen and seen[target - x] not in (i, j):
            nums[k] = 10 * n * 3 + k  # far outside the range: cannot pair with anything
        seen[nums[k]] = k
    return [nums, target]


def _brackets(rng: random.Random, n: int, balanced: bool) -> str:
    pairs = ["()", "[]", "{}"]
    if balanced:
        out, stack = [], []
        while len(out) + len(stack) < n:
            if stack and rng.random() < 0.45:
                out.append(stack.pop())
            else:
                o, c = rng.choice(pairs)
                out.append(o)
                stack.append(c)
        return "".join(out + stack[::-1])
    return "".join(rng.choice("()[]{}") for _ in range(n))


def _islands(rng: random.Random, rows: int, cols: int, land: float) -> list[list[str]]:
    return [["1" if rng.random() < land else "0" for _ in range(cols)] for _ in range(rows)]


def _intervals(rng: random.Random, n: int, span: int) -> list[list[int]]:
    out = []
    for _ in range(n):
        start = rng.randint(0, span)
        out.append([start, start + rng.randint(0, max(1, span // 20))])
    return out


def _lru(rng: random.Random, n: int, keys: int) -> list[list[Any]]:
    ops: list[list[Any]] = []
    for _ in range(n):
        if rng.random() < 0.5:
            ops.append(["put", rng.randint(1, keys), rng.randint(1, 10_000)])
        else:
            ops.append(["get", rng.randint(1, keys)])
    return ops


# problem id -> (random case generator, large case builder)
GENERATORS: dict[str, tuple[Callable[[random.Random], list[Any]], Callable[[random.Random], list[Any]]]] = {
    "pair-with-target-sum": (lambda r: _pair(r, r.randint(2, 40)), lambda r: _pair(r, 80_000, at_end=True)),
    "valid-brackets": (lambda r: [_brackets(r, r.randint(0, 30), r.random() < 0.6)], lambda r: [_brackets(r, 200_000, True)]),
    "first-unique-character": (
        lambda r: [_word(r, "abcde", 1, 25)],
        lambda r: ["".join(r.choice(string.ascii_lowercase) for _ in range(150_000)) + "z" * 2 + "q"]),
    "clean-palindrome": (
        lambda r: [(lambda w: w + r.choice(["", "x", ",", " "]) + w[::-1] if r.random() < 0.6 else w)(_word(r, "abAB1 ,.!", 0, 15))],
        lambda r: [(lambda w: w + w[::-1])(_word(r, "abcAB12 ,.", 100_000, 100_000))]),
    "max-subarray": (lambda r: [_ints(r, r.randint(1, 30))], lambda r: [_ints(r, 200_000, -1000, 1000)]),
    "dedupe-keep-order": (lambda r: [_ints(r, r.randint(0, 30), 0, 9)], lambda r: [_ints(r, 60_000, 0, 30_000)]),
    "longest-unique-substring": (lambda r: [_word(r, "abcdef", 0, 30)], lambda r: [_word(r, string.ascii_letters + string.digits, 200_000, 200_000)]),
    "merge-intervals": (lambda r: [_intervals(r, r.randint(1, 15), 60)], lambda r: [_intervals(r, 80_000, 10_000_000)]),
    "top-k-frequent": (
        lambda r: (lambda nums: [nums, r.randint(1, len(set(nums)))])(_ints(r, r.randint(1, 30), 0, 8)),
        lambda r: [_ints(r, 200_000, 0, 5_000), 50]),
    "product-except-self": (lambda r: [_ints(r, r.randint(2, 12), -5, 5)], lambda r: [[r.choice((1, -1)) for _ in range(100_000)]]),
    "count-islands": (
        lambda r: [_islands(r, r.randint(1, 8), r.randint(1, 8), 0.5)],
        lambda r: [_islands(r, 300, 300, 0.4)]),
    "group-anagrams": (
        lambda r: [list({_word(r, "abcd", 1, 4) for _ in range(r.randint(1, 12))})],
        lambda r: [list({_word(r, "abcdefgh", 3, 7) for _ in range(30_000)})]),
    "meeting-rooms": (lambda r: [_intervals(r, r.randint(0, 15), 50)], lambda r: [_intervals(r, 60_000, 1_000_000)]),
    "lru-cache": (lambda r: [r.randint(1, 4), _lru(r, r.randint(1, 25), 6)], lambda r: [2_000, _lru(r, 120_000, 6_000)]),
    "word-break": (
        lambda r: [_word(r, "ab", 1, 14), sorted({_word(r, "ab", 1, 3) for _ in range(r.randint(1, 5))})],
        lambda r: ["a" * 400 + "b", ["a", "aa", "aaa", "aaaa", "aaaaa", "aaaaaa"]]),
}

# A second data set per SQL problem (same tables, different rows).
SQL_HIDDEN_SETUPS: dict[str, str] = {
    "sql-second-highest": (
        "CREATE TABLE employees (id INTEGER, name TEXT, dept TEXT, salary INTEGER);\n"
        "INSERT INTO employees VALUES (1,'Neha','Ops',55000),(2,'Arjun','Ops',55000),(3,'Lina','Web',120000),"
        "(4,'Omar','Data',98000),(5,'Priya','Data',98000),(6,'Kabir','Web',40000);"),
    "sql-earning-above-manager": (
        "CREATE TABLE staff (id INTEGER, name TEXT, salary INTEGER, manager_id INTEGER);\n"
        "INSERT INTO staff VALUES (10,'Ira',150000,NULL),(11,'Bela',90000,10),(12,'Chen',95000,11),(13,'Dina',60000,11),"
        "(14,'Eli',97000,12),(15,'Fay',40000,NULL),(16,'Gus',45000,15),(17,'Hal',45000,15);"),
    "sql-top-per-department": (
        "CREATE TABLE employees (id INTEGER, name TEXT, dept TEXT, salary INTEGER);\n"
        "INSERT INTO employees VALUES (1,'Zed','Ops',70000),(2,'Amy','Ops',70000),(3,'Bo','Ops',30000),(4,'Cy','Legal',99000),"
        "(5,'Di','Web',65000),(6,'Ed','Web',66000),(7,'Flo','Data',50000);"),
}


@lru_cache(maxsize=None)
def _reference(problem_id: str) -> Callable[..., Any]:
    problem = problem_by_id(problem_id) or {}
    namespace: dict[str, Any] = {}
    exec(problem["reference"], namespace)  # our own reference solution (trusted code)
    return namespace[problem["entry"]["python"]]


def _copy(value: Any) -> Any:
    if isinstance(value, list):
        return [_copy(item) for item in value]
    return value


def sample_cases(problem: dict[str, Any]) -> list[dict[str, Any]]:
    """The cases the candidate may run while answering (shown with their results)."""
    return [dict(case) for case in (problem.get("tests") or [])[:SAMPLE_COUNT]]


@lru_cache(maxsize=None)
def _hidden(problem_id: str) -> tuple[tuple[str, Any, Any, bool], ...]:
    problem = problem_by_id(problem_id)
    if not problem or problem.get("language") == "sql":
        return ()
    solve = _reference(problem_id)
    cases = [("given", case["args"], case["expected"], False) for case in problem.get("tests") or []]
    random_case, large_case = GENERATORS.get(problem_id, (None, None))
    rng = random.Random(f"{SEED}:{problem_id}")
    if random_case:
        for _ in range(RANDOM_CASES):
            args = random_case(rng)
            cases.append(("random", args, solve(*_copy(args)), False))
    if large_case:
        args = large_case(rng)
        cases.append(("large", args, solve(*_copy(args)), True))
    return tuple(cases)


def hidden_cases(problem: dict[str, Any]) -> list[dict[str, Any]]:
    """Every case the submitted solution is graded on (server only)."""
    return [{"kind": kind, "args": _copy(args), "expected": _copy(expected), "large": large}
            for kind, args, expected, large in _hidden(problem["id"])]


@lru_cache(maxsize=None)
def sql_datasets(problem_id: str) -> tuple[tuple[str, tuple[tuple[Any, ...], ...]], ...]:
    """(setup, expected rows) for the visible data set and the hidden one."""
    problem = problem_by_id(problem_id) or {}
    sets = [(problem["setup"], tuple(tuple(row) for row in problem["expected_rows"]))]
    hidden = SQL_HIDDEN_SETUPS.get(problem_id)
    if hidden:
        conn = sqlite3.connect(":memory:")
        conn.executescript(hidden)
        rows = tuple(tuple(row) for row in conn.execute(problem["reference"]).fetchall())
        conn.close()
        sets.append((hidden, rows))
    return tuple(sets)


def all_problem_ids() -> list[str]:
    return [problem["id"] for problem in PROBLEMS]
