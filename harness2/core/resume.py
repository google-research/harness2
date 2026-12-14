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

"""Per-task records: results, summary.json, input identity and resume."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Mapping, Sequence

from . import library as library_store
from . import runmark
from . import tree as harness_tree
from .namespace import (
    Namespace,
)
from .spec import BenchmarkAdapter


def _modes_of(record: Mapping) -> dict:
    """The per-mode records of a summary / sweep record.

    The legacy key is still read so cached runs still resume.
    """
    if "modes" in record:
        return dict(record.get("modes") or {})
    return dict(record.get("arms") or {})


def _restore_libraries(
    task_id: str,
    k: int,
    adapter: BenchmarkAdapter,
    runs_root: Path,
    modes: Sequence[str],
    seed: int | None,
    tag: str,
    libraries: dict[str, library_store.Library],
    selections: dict,
) -> None:
    """Replay a skipped task into its libraries from the saved chosen harness."""
    surface = adapter.substrate.surface()
    for mode in modes:
        lib = libraries.get(mode)
        sel = selections.get(mode) or {}
        label = str(sel.get("chosen_label") or "")
        if (
            not lib
            or not label
            or not sel.get("ok")
            or not library_store.has_experience(sel.get("experience"))
        ):
            continue
        n = Namespace(adapter.spec.name, adapter.substrate.name, mode, k, seed, tag)
        tree = harness_tree.read_tree(surface, n.task_dir(runs_root, task_id) / "harnesses" / label)
        if not tree:
            continue
        lib.add(
            task_id,
            tree,
            why=str(sel.get("why") or ""),
            label=label,
            run_id=str(sel.get("chosen_run_id") or ""),
            experience=sel.get("experience") or {},
        )


@dataclass
class TaskResult:
    task_id: str
    domain: str
    k: int
    seed: int | None = None
    status: str = "running"
    inputs: str | None = None
    modes: dict = field(default_factory=dict)
    selections: dict = field(default_factory=dict)
    base: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "task_id": self.task_id,
            "domain": self.domain,
            "k": self.k,
            "seed": self.seed,
            "status": self.status,
            "inputs": self.inputs,
            "base": self.base,
            "modes": self.modes,
            "selections": self.selections,
            "errors": self.errors,
        }


def _task_inputs(adapter: BenchmarkAdapter, task_id: str) -> str | None:
    """The task's own identity: its model-visible prompt plus its source material.

    `None` when the adapter cannot supply them, which keeps the summary check off rather than
    turning a missing task into a spurious invalidation.
    """
    try:
        prompt = adapter.task_prompt(task_id)
        files = getattr(adapter, "task_files", None)
        files_dir = files(task_id) if callable(files) else None
    except (OSError, RuntimeError, ValueError):
        return None
    return runmark.inputs_fingerprint(prompt, files_dir)


def _merged_status(merged: dict) -> str:
    """ok iff every mode record on the merged summary succeeded and no error is recorded."""
    modes = merged.get("modes") or {}
    selections = merged.get("selections") or {}
    ok = (
        bool(modes)
        and not merged.get("errors")
        and all(
            (value or {}).get("ok")
            and (selections.get(mode) or {}).get("ok")
            and (selections.get(mode) or {}).get("chosen_label")
            for mode, value in modes.items()
        )
    )
    return "ok" if ok else "partial"


def _load_old(path: Path) -> dict:
    try:
        return json.loads(path.read_text())
    except (OSError, json.JSONDecodeError):
        return {}


def _write_summary(summary_path: Path, res: TaskResult) -> None:
    """Merge `res` into the summary under an flock, atomically, deriving the merged status.

    Modes may be written by separate processes, so records accumulate per mode.
    """
    import fcntl

    lock = summary_path.with_suffix(".lock")
    with open(lock, "w") as lf:
        fcntl.flock(lf, fcntl.LOCK_EX)
        try:
            merged = res.to_dict()
            if summary_path.is_file():
                old = _load_old(summary_path)
                inputs_changed = (
                    res.inputs is not None
                    and old.get("inputs") is not None
                    and old.get("inputs") != res.inputs
                )
                if not inputs_changed:
                    for key in ("modes", "selections"):
                        prev = _modes_of(old) if key == "modes" else dict(old.get(key) or {})
                        prev.update(merged.get(key) or {})
                        merged[key] = prev

                    merged["errors"] = list(merged.get("errors") or [])
                    seen = {json.dumps(e, sort_keys=True, default=str) for e in merged["errors"]}
                    for e in old.get("errors") or []:
                        if e == "no base rollout produced anything" and res.status in (
                            "ok",
                            "partial",
                        ):
                            continue
                        mode = str(e).partition(":")[0]
                        if (
                            (res.modes.get(mode) or {}).get("ok")
                            and (res.selections.get(mode) or {}).get("ok")
                            and (res.selections.get(mode) or {}).get("chosen_label")
                        ):
                            continue
                        if json.dumps(e, sort_keys=True, default=str) not in seen:
                            merged["errors"].append(e)
                    if merged.get("status") in ("ok", "partial"):
                        merged["status"] = _merged_status(merged)
                # else: the previous summary answered a different question. Its mode
                # records and selections were derived from the old inputs and must not
                # be re-used under the new digest, otherwise a later run would skip
                # recomputation for results that are already stale.
            tmp = summary_path.with_suffix(".json.tmp")
            tmp.write_text(json.dumps(merged, indent=2, default=str))
            os.replace(tmp, summary_path)
        finally:
            fcntl.flock(lf, fcntl.LOCK_UN)


def _resolve_libraries(
    library: library_store.Library | None,
    libraries: dict[str, library_store.Library] | None,
    modes: Sequence[str],
) -> dict[str, library_store.Library]:
    mode_libs = dict(libraries or {})
    if library is None:
        return mode_libs
    if mode_libs:
        raise ValueError("pass either library or libraries, not both")
    if len(modes) != 1:
        raise ValueError(
            "a shared mutable library would leak one mode into another; "
            "pass libraries={'agg': ..., 'seq': ...} instead"
        )
    mode_libs[modes[0]] = library
    return mode_libs


def _resume(
    summary_path: Path,
    task_id: str,
    k: int,
    adapter: BenchmarkAdapter,
    runs_root: Path,
    modes: Sequence[str],
    seed: int | None,
    tag: str,
    mode_libs: dict[str, library_store.Library],
    res: TaskResult,
) -> bool:
    """Fill `res` from a cached summary covering every requested mode; True if it did.

    The summary only stands for this task while the task itself is unchanged: a corrected
    instruction or a refreshed data room under the same task id makes the cached selections
    answers to a different question, so they are re-derived rather than reported as complete.
    """
    try:
        got = json.loads(summary_path.read_text())
    except (OSError, json.JSONDecodeError) as exc:
        print(
            f"  [{task_id}] unreadable summary.json ({type(exc).__name__}: {exc}); re-running",
            flush=True,
        )
        return False
    if got.get("status") not in ("ok", "partial"):
        return False
    recorded_inputs = got.get("inputs")
    if recorded_inputs is not None and res.inputs is not None and recorded_inputs != res.inputs:
        print(
            f"  [{task_id}] task inputs {recorded_inputs} != {res.inputs} -- the task prompt "
            f"or its source files changed since this summary was written; re-running",
            flush=True,
        )
        return False
    cached_modes = _modes_of(got)
    cached_sels = got.get("selections") or {}
    missing = sorted(
        m
        for m in modes
        if not (
            (cached_modes.get(m) or {}).get("ok")
            and (cached_sels.get(m) or {}).get("ok")
            and (cached_sels.get(m) or {}).get("chosen_label")
        )
    )
    if missing:
        print(
            f"  [{task_id}] cached summary covers {sorted(cached_modes)}, re-running for {missing}",
            flush=True,
        )
        return False
    for mode in modes:
        sel = cached_sels[mode]
        namespace = Namespace(adapter.spec.name, adapter.substrate.name, mode, k, seed, tag)
        harness_dir = namespace.task_dir(runs_root, task_id) / "harnesses" / sel["chosen_label"]
        run_dir = Path(sel.get("chosen_run_dir") or "")
        try:
            if not sel.get("chosen_run_dir") or not run_dir.is_dir():
                raise ValueError("adopted run directory is missing")
            if sel.get("evidence") == "trajectory" and adapter.spec.state_deliverable:
                artifact = adapter.trajectory(run_dir, obs_trunc=adapter.spec.obs_trunc)
            else:
                artifact = adapter.deliverable_text(run_dir) if adapter.delivered(run_dir) else ""
            if not artifact.strip() or artifact.startswith("(no trajectory"):
                raise ValueError("adopted output is missing")
            artifacts_intact = getattr(adapter, "artifacts_intact", None)
            if callable(artifacts_intact) and not artifacts_intact(run_dir):
                raise ValueError("adopted execution artifacts have changed")
            if not harness_tree.is_tree(adapter.substrate.surface(), harness_dir):
                raise ValueError("adopted harness is missing")
            fingerprint = sel.get("harness_fingerprint")
            if fingerprint and runmark.fingerprint(harness_dir) != fingerprint:
                raise ValueError("adopted harness has changed")
        except (OSError, RuntimeError, ValueError) as exc:
            print(f"  [{task_id}] cannot resume {mode}: {exc}; re-running", flush=True)
            return False
    res.status = "skipped"
    res.base = got.get("base", [])
    res.modes = cached_modes
    res.selections = cached_sels
    res.errors = got.get("errors", [])
    _restore_libraries(task_id, k, adapter, runs_root, modes, seed, tag, mode_libs, res.selections)
    return True
