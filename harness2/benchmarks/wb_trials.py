# Copyright 2026 Google LLC
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     https://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""Read Harbor trial directories: discovery, completion markers and verifier payloads."""

from __future__ import annotations

import json
import re
from pathlib import Path

from ..core import runmark as RM
from .wb_subsets import (
    resolve_task,
)


def _unit_float(v) -> float | None:
    try:
        n = float(v)
    except (TypeError, ValueError):
        return None
    return n if 0.0 <= n <= 1.0 else None


def _int_or_none(v) -> int | None:
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


def score_from_payload(payload: dict) -> float | None:
    """Mirror of the bench scorer's precedence: reward > overall > test_pass_rate >
    tests_passed/tests_total. Values outside [0,1] are rejected, not clamped."""
    for key in ("reward", "overall", "test_pass_rate"):
        sc = _unit_float(payload.get(key))
        if sc is not None:
            return sc
    passed = _int_or_none(payload.get("tests_passed"))
    total = _int_or_none(payload.get("tests_total"))
    if passed is not None and total and total > 0:
        return max(0.0, min(passed / total, 1.0))
    return None


def _trial_finished(trial: Path) -> bool:
    """True when the trial reached a terminal state (verifier/score.json exists); only
    `score()` may read the VALUE in that file."""
    return (Path(trial) / "verifier" / "score.json").is_file()


def _json_or_none(p: Path) -> dict | None:
    """Parse `p` as a JSON object; None when it is missing, torn, or not an object."""
    try:
        got = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return got if isinstance(got, dict) else None


def _trial_graded(trial: Path) -> bool:
    """Ranking predicate only: a malformed score.json ranks last, never drops out."""
    payload = _json_or_none(Path(trial) / "verifier" / "score.json")
    return payload is not None and score_from_payload(payload) is not None


_TRIAL_RE = re.compile(r"^(?P<task>.+)__[A-Za-z0-9]+$")


def _run_dirs(label_dir: Path) -> list[Path]:
    if not label_dir.is_dir():
        return []
    return sorted(d for d in label_dir.iterdir() if d.is_dir())


def _trials_in(run_dirs: list[Path], task_id: str, subset: str) -> list[Path]:
    out: list[Path] = []
    for run in run_dirs:
        for d in sorted(run.iterdir()):
            m = _TRIAL_RE.match(d.name)
            if d.is_dir() and m and resolve_task(m.group("task"), subset) == task_id:
                out.append(d)
    return out


def _mark_matches(trial: Path, fingerprint: str) -> bool:
    """runmark's is_complete against a known fingerprint string."""
    m = RM.read_mark(Path(trial))
    return bool(m) and m.get("version") == RM.VERSION and m.get("harness") == fingerprint
