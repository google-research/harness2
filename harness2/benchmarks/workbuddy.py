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

"""WorkBuddy-Bench adapter: one (subset, substrate) cell per `WbAdapter` instance.

Execution is a Harbor batch, not a single run: one label is one rollout-store namespace
and one batch is one generated job YAML with n_attempts=k. Everything a model sees of a
deliverable comes through wb_render.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import signal
import subprocess
import threading
from pathlib import Path

from .. import config
from ..core import runmark as RM
from ..core import tree as HT
from ..core.selection import order_graded_first
from ..core.spec import BenchPrompts, BenchSpec, resolve_channel_model
from ..substrate.base import Install, RunRequest
from ..substrate.codex import CODEX_SURFACE, CodexSubstrate
from ..substrate.opencode import OPENCODE_SURFACE, OpencodeSubstrate
from . import wb_render as RENDER
from .tasks import discover, select
from .wb_checks import (
    ChecksMixin,
)
from .wb_jobs import (
    EPHEMERAL_PREFIX,
    SUBSTRATES,
    _conc,
    _job_yaml,
    _kill_group,
    _label_lock,
    _log,
    _slots,
    sweep_orphans,
)
from .wb_jobs import MAX_JOBS as MAX_JOBS
from .wb_jobs import MAX_TRIALS as MAX_TRIALS
from .wb_prompts import (
    WORKBUDDY_BASES,
    WORKBUDDY_DOMAINS,
    workbuddy_prompts,
)
from .wb_subsets import (
    SUBSETS,
    Subset,
    label_sanitize,
    resolve_task,
)
from .wb_trials import (
    _json_or_none,
    _mark_matches,
    _run_dirs,
    _trial_finished,
    _trial_graded,
    _trials_in,
    score_from_payload,
)

SCOREABLE = frozenset({"code", "web", "office"})

_BASE_LOCK = threading.Lock()
_BASE_DONE: set[Path] = set()

TRAJ_MAX_CHARS = 2_000_000


def run_batch(
    subset: Subset,
    substrate: str,
    label_dir: Path,
    label: str,
    tasks: list[str],
    ws: Path | None,
    k: int,
    *,
    done,
    need=None,
    timeout_s: int | None = None,
) -> list[Path]:
    """Roll `tasks` k times each under harness workspace `ws`, returning the run dirs THIS
    invocation created. `done(task_id)` is the caller's skip predicate; `need(task_id)` is
    the optional shortfall, so a partial resume asks for k-j attempts rather than k."""
    with _label_lock(label):
        todo = [t for t in tasks if not done(t)]
        if not todo:
            _log(f"{label}: all {len(tasks)} task(s) already complete -- skipping")
            return []
        if len(todo) < len(tasks):
            _log(f"{label}: resuming, {len(tasks) - len(todo)} of {len(tasks)} already done")
        if need is not None:
            short = max(1, max(int(need(t)) for t in todo))
            if short != k:
                _log(f"{label}: partial resume, asking for {short} attempt(s) not {k}")
            k = short

        before = set(_run_dirs(label_dir))
        digest = hashlib.sha1(f"{label}|{subset.name}|{sorted(todo)}".encode()).hexdigest()[:8]
        slug = f"{EPHEMERAL_PREFIX}{label_sanitize(label)[:40]}-{digest}"
        yaml_path = config.wb_repo() / "configs" / "jobs" / f"{slug}.yaml"
        label_dir.mkdir(parents=True, exist_ok=True)
        yaml_path.write_text(
            _job_yaml(subset, substrate, label, todo, ws, k, label_dir), encoding="utf-8"
        )

        timeout_s = timeout_s or int((len(todo) * k / _conc(substrate)) * 3600 * 1.2 + 900)
        env = {
            **config.scrub_env(),
            "NO_FORCE_BUILD": "1",
            "HARNESS2_WB_VERTEX_URL": config.VERTEX_OPENAI_URL + "/chat/completions",
        }
        try:
            with _slots[substrate]:
                _log(f"{label}: {len(todo)} task(s) x k={k} [{substrate}]")
                proc = subprocess.Popen(
                    ["uv", "run", "./scripts/run.sh", "--job", slug],
                    cwd=config.wb_repo(),
                    env=env,
                    start_new_session=True,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    text=True,
                )
                try:
                    _, errtxt = proc.communicate(timeout=timeout_s)
                except subprocess.TimeoutExpired:
                    _log(f"{label}: TIMEOUT after {timeout_s}s -- stopping the job group")
                    _kill_group(proc, signal.SIGTERM, grace=180)
                    _, errtxt = "", "[timeout: job group killed]"
                if proc.returncode not in (0, None):
                    _log(
                        f"{label}: run.sh exit {proc.returncode} "
                        f"(partial results are still usable) :: {(errtxt or '')[-300:]}"
                    )
        finally:
            yaml_path.unlink(missing_ok=True)
        return sorted(set(_run_dirs(label_dir)) - before)


def spec_for(subset: str, substrate: str) -> BenchSpec:
    s = SUBSETS[subset]
    channel = resolve_channel_model(None, None, effort="high")
    return BenchSpec(
        name=f"wb-{subset}",
        runs_root=config.RUNS / "wb" / subset,
        install_mode="home_dir_jinja" if substrate == "oc" else "codex_root",
        prompts=workbuddy_prompts(subset),
        channels={"proposer": channel, "selector": channel},
        domain_word="category",
        leak_globs=s.leak_globs,
        allow_subagents=(substrate == "oc"),
        obs_trunc=50_000,
        proposer_deliverables=("names" if subset == "code" else "contents"),
        state_deliverable=True,
    )


class WbAdapter(ChecksMixin):
    """One (subset, substrate) cell of WB-Bench. A different cell is a different instance."""

    def __init__(
        self, subset: str = "office", *, substrate: str = "oc", split_file: Path | None = None
    ):
        self.split_file = split_file
        if subset not in SUBSETS:
            raise ValueError(f"unknown subset {subset!r}; one of {sorted(SUBSETS)}")
        if substrate not in SUBSTRATES:
            raise ValueError(f"unknown substrate {substrate!r}; one of {SUBSTRATES}")
        self.subset = subset
        self.subset_info = SUBSETS[subset]
        self.spec = spec_for(subset, substrate)
        self.substrate = (
            OpencodeSubstrate(launcher=self._launch)
            if substrate == "oc"
            else CodexSubstrate(launcher=self._launch)
        )

    def tasks(self, split: str = "all") -> list[str]:
        return select(
            discover("wb", self.subset), split, self.split_file, benchmark=f"wb-{self.subset}"
        )

    def domain_of(self, task_id: str) -> str:
        return discover("wb", self.subset)[task_id]

    def reference_domain_order(self) -> list[str]:
        return sorted(set(discover("wb", self.subset).values()))

    def prompts_for(self, task_id: str) -> BenchPrompts:
        return workbuddy_prompts(self.subset, domain=self.domain_of(task_id))

    def task_prompt(self, task_id: str) -> str:
        """instruction.md verbatim; `leak_globs` covers the answer-key paths."""
        return (self.subset_info.tasks_dir / task_id / "instruction.md").read_text(
            encoding="utf-8", errors="replace"
        )

    def task_files(self, task_id: str) -> Path | None:
        """The task directory; spec.leak_globs strips the answer key before any copy."""
        d = self.subset_info.tasks_dir / task_id
        return d if d.is_dir() else None

    def _label(self, run_id: str, n: int = 1) -> str:
        label = run_id.replace("/", "__") + (f"__x{n}" if n > 1 else "")
        prefix = f"{self.spec.name}-{self.substrate.name}-"
        if not label.startswith(prefix):
            raise ValueError(
                f"run id {run_id!r} does not belong to this cell (expected a namespace "
                f"starting {prefix!r}); labels are constructed by core.schedule.ns only"
            )
        return label

    def _label_dir(self, label: str) -> Path:
        return self.spec.runs_root / "rollouts" / label_sanitize(label)

    def _trials(self, label: str, task_id: str) -> list[Path]:
        """Every trial of `task_id` under this label, merged across timestamped run dirs."""
        return _trials_in(_run_dirs(self._label_dir(label)), task_id, self.subset)

    def _rank(self, trials: list[Path]) -> list[Path]:
        """Newest-first, graded preferred but never filtered out."""
        newest = sorted(trials, key=lambda q: q.stat().st_mtime, reverse=True)
        return order_graded_first(newest, _trial_graded)

    def _cell_identity(self) -> dict:
        """What makes two rollouts of one label the same rollout, beyond the harness."""
        return {
            "solver": config.SOLVER_MODEL_OC
            if self.substrate.name == "oc"
            else config.SOLVER_MODEL_CX,
            "oc_ver": config.WB_OC_HARNESS_VER,
            "connection": config.WB_MODEL_CONNECTION,
        }

    def _identity_matches(self, trial: Path) -> bool:
        """True when `trial`'s marker names this cell's executor identity."""
        m = RM.read_mark(Path(trial)) or {}
        return all(m.get(key) == val for key, val in self._cell_identity().items())

    def _reusable(self, trial: Path, harness_dir: Path | None) -> bool:
        return (
            _trial_finished(trial)
            and RM.is_complete(trial, harness_dir=harness_dir)
            and self._identity_matches(trial)
        )

    def _install(self, harness_dir: Path | None) -> Install:
        if harness_dir is None:
            return Install(
                staging_dir=self.spec.runs_root, fingerprint="base", extras={"install_mode": "none"}
            )
        return self.substrate.materialise(Path(harness_dir), self.spec, {})

    @staticmethod
    def _drop_staging(install: Install) -> None:
        if install.fingerprint != "base":
            shutil.rmtree(install.staging_dir, ignore_errors=True)

    def _launch(self, req: RunRequest, install: Install) -> list[Path]:
        """The benchmark-supplied launcher body: the finished trials among the run dirs
        this invocation created, ranked; the adapter trims and marks them."""
        ws = None if install.fingerprint == "base" else install.staging_dir
        k = len(req.run_ids)
        label = self._label(req.run_ids[0], k)
        if self.substrate.name == "cx":
            self.substrate.preflight(require_dist=True, require_bridge=True)

        def _have(task_id: str) -> int:
            return sum(
                1
                for t in self._trials(label, task_id)
                if _trial_finished(t)
                and _mark_matches(t, install.fingerprint)
                and self._identity_matches(t)
            )

        new_dirs = run_batch(
            self.subset_info,
            self.substrate.name,
            self._label_dir(label),
            label,
            [req.task_ref],
            ws,
            k,
            done=lambda tid: _have(tid) >= k,
            need=lambda tid: k - _have(tid),
            timeout_s=req.timeout or None,
        )
        fresh = [t for t in _trials_in(new_dirs, req.task_ref, self.subset) if _trial_finished(t)]
        return self._rank(fresh)

    def execute(
        self, task_id: str, harness_dir: Path | None, run_id: str, *, timeout: int | None = None
    ) -> Path:
        """One rollout = a one-task Harbor batch, idempotent by run id and harness id."""
        label = self._label(run_id)
        usable = [t for t in self._trials(label, task_id) if self._reusable(t, harness_dir)]
        if usable:
            return max(usable, key=lambda q: q.stat().st_mtime)
        install = self._install(harness_dir)
        try:
            fresh = self.substrate.execute(task_id, install, [run_id], int(timeout or 0))
        finally:
            self._drop_staging(install)
        if not fresh:
            raise RuntimeError(f"Harbor produced no finished trial for {label} / {task_id}")
        chosen = fresh[0]
        RM.mark_complete(
            chosen, run_id=run_id, harness_dir=harness_dir, extra=self._cell_identity()
        )
        return chosen

    def execute_many(
        self,
        task_id: str,
        harness_dir: Path | None,
        run_ids: list[str],
        *,
        timeout: int | None = None,
    ) -> list[Path]:
        """k replicates in ONE batch. Only the trials this invocation produced are marked,
        so a killed batch's leftovers cannot be laundered into the new identity."""
        if not run_ids:
            return []
        k = len(run_ids)
        label = self._label(run_ids[0], k)

        def _mine() -> list[Path]:
            return [t for t in self._trials(label, task_id) if self._reusable(t, harness_dir)]

        mine = _mine()
        if len(mine) < k:
            install = self._install(harness_dir)
            try:
                fresh = self.substrate.execute(task_id, install, list(run_ids), int(timeout or 0))
            finally:
                self._drop_staging(install)
            for t in fresh:
                if not RM.read_mark(t):
                    RM.mark_complete(
                        t, run_id=run_ids[0], harness_dir=harness_dir, extra=self._cell_identity()
                    )
            mine = _mine()
        return self._rank(mine)[:k]

    def delivered(self, run_dir: Path) -> bool:
        """Did this rollout produce an artifact? Counted over artifact BODIES only."""
        return RENDER.body_chars(Path(run_dir), self.subset) >= 200

    def trajectory_path(self, run_dir: Path) -> Path:
        stream = "oc-output.txt" if self.substrate.name == "oc" else "codex-output.jsonl"
        return Path(run_dir) / "agent" / stream

    def trajectory(self, run_dir: Path, *, obs_trunc: int) -> str:
        """The capture stream in the shared [ACTION]/[OBSERVATION] grammar."""
        f = self.trajectory_path(run_dir)
        if not f.is_file():
            return "(no trajectory)"
        return self.substrate.read_trajectory(f, obs_trunc=obs_trunc, max_chars=TRAJ_MAX_CHARS)

    def deliverable_files(self, run_dir: Path) -> dict[str, str]:
        """filename -> our rendering of the agent's own bytes, one entry per artifact."""
        return RENDER.render(Path(run_dir), self.subset)

    def deliverable_listing(self, run_dir: Path) -> list[str]:
        """The deliverable NAMES only, from agent-authored sources."""
        return RENDER.listing(Path(run_dir), self.subset)

    def deliverable_text(self, run_dir: Path) -> str:
        """The rendered artifact as one document: the selector's view, untrimmed."""
        return RENDER.flat_text(Path(run_dir), self.subset)

    def deliverable_assets(self, run_dir: Path) -> list[Path]:
        if self.subset == "office":
            return [path for _name, path in RENDER.raw_files(Path(run_dir), self.subset)]

        return []

    def base_harness(self) -> Path:
        """H0, the starting harness the improvement pass edits, materialised once per
        process. It is always the stock surface written below."""
        d = self.spec.runs_root / f"_base_harness_{self.substrate.name}_{os.getpid()}"
        with _BASE_LOCK:
            if d not in _BASE_DONE:
                if self.substrate.name == "oc":
                    HT.write_tree(
                        OPENCODE_SURFACE,
                        {
                            "systemprompt.md": "",
                            "guardrails.md": "",
                            "LongTermMEMORY.md": "",
                            "tool_descriptions/tool_guidance.md": "",
                        },
                        d,
                        stubs=True,
                    )
                else:
                    HT.write_tree(
                        CODEX_SURFACE,
                        {
                            "AGENTS.md": (
                                "Follow the task instructions and complete the requested work in the "
                                "workspace, writing every deliverable where the instructions say."
                            )
                        },
                        d,
                        stubs=True,
                    )
                _BASE_DONE.add(d)
        return d


    def _killed(self, run_dir: Path) -> bool:
        """True when the capture stream ends on a provider error object, i.e. the rollout was
        cut short rather than finished."""
        try:
            raw = self.trajectory_path(run_dir).read_text(encoding="utf-8", errors="replace")
        except OSError:
            return False
        for ln in reversed(raw.splitlines()):
            ln = ln.strip()
            if not ln.startswith("{"):
                continue
            try:
                ev = json.loads(ln)
            except json.JSONDecodeError:
                return False
            if not isinstance(ev, dict):
                return False
            return ev.get("type") == "error" or isinstance(ev.get("error"), dict)
        return False

    def score(self, run_dir: Path, task_id: str) -> dict | None:
        """Read the verifier's own score.json; missing or unparseable is a JUDGE failure
        and returns None, never 0. A rollout the provider cut short before any artifact was
        written is the same failure, so its verifier zero is not reported as a score."""
        run_dir = Path(run_dir)
        if not self.delivered(run_dir) and self._killed(run_dir):
            return None
        payload = _json_or_none(run_dir / "verifier" / "score.json")
        if payload is None:
            return None
        sc = score_from_payload(payload)
        if sc is None:
            return None
        return {
            "n_passed": round(sc * 100),
            "n_criteria": 100,
            "all_pass": sc >= 1.0,
            "raw_score": sc,
        }


__all__ = [
    "WbAdapter",
    "Subset",
    "SUBSETS",
    "SCOREABLE",
    "SUBSTRATES",
    "spec_for",
    "workbuddy_prompts",
    "WORKBUDDY_BASES",
    "WORKBUDDY_DOMAINS",
    "resolve_task",
    "score_from_payload",
    "run_batch",
    "sweep_orphans",
    "label_sanitize",
    "TRAJ_MAX_CHARS",
]
