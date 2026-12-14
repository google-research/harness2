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

"""LAB (harvey-labs) adapter: one class for both substrate cells.

Upstream tools run in subprocesses under `config.LAB_PYTHON`.
`_task_json` strips grading criteria before exposing task data to the improver.
"""

from __future__ import annotations

import json
import os
import shutil
import signal
import subprocess
import threading
from functools import cache
from pathlib import Path

from .. import config
from ..core import runmark as RM
from ..core import tree as HT
from ..core.spec import BenchPrompts, BenchSpec, resolve_channel_model
from ..substrate.base import Install, RunRequest
from ..substrate.codex import CODEX_SURFACE, CodexSubstrate
from ..substrate.opencode import OPENCODE_SURFACE, OpencodeSubstrate
from .lab_checks import (
    ValidationMixin,
)
from .lab_deliverables import (
    DeliverablesMixin,
)
from .lab_env import (
    _json_or_none,
    _judge_keys,
    _lab_env,
    _require_runtime_scripts,
    _runtime_scripts,
)
from .lab_prompts import (
    LAB_BASE,
    lab_prompts,
)
from .lab_prompts import LAB_PRACTICE_AREAS as LAB_PRACTICE_AREAS
from .lab_prompts import LAB_WORK_TYPES as LAB_WORK_TYPES
from .lab_scripts import (
    _BASE_BODY_SRC,
    CODEX_BASE_BODY,
)
from .tasks import discover, select

JUDGE_MODEL = config.LAB_JUDGE_MODEL

_BASE_LOCK = threading.Lock()
_BASE_DONE: set[Path] = set()


def run_detached(cmd: list[str], *, timeout: int, **kw) -> None:
    """Run `cmd` in its own process group and kill the group on a wall timeout."""
    proc = subprocess.Popen(cmd, start_new_session=True, **kw)
    try:
        proc.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            proc.kill()
        proc.wait()
        raise

    if proc.returncode != 0:
        raise RuntimeError(f"Benchmark runner exited with status {proc.returncode}")


def _require_runner(path: Path) -> None:
    if not Path(path).is_file():
        raise RuntimeError(
            f"upstream LAB runner missing: {path}. The upstream clone does not track it at "
            f"the pinned commit; it ships as the tracked overlay third_party/lab_runner/ — "
            f"run scripts/setup_benchmark.py <benchmark> to copy it into place."
        )


@cache
def _opencode_base_body(skill_mode: str) -> str:
    """Composed once per process per mode: composing reads every SKILL.md."""
    _require_runner(config.lab_repo() / "opencode" / "render.py")
    try:
        r = subprocess.run(
            [str(config.LAB_PYTHON), "-c", _BASE_BODY_SRC, skill_mode],
            cwd=config.lab_repo(),
            env=_lab_env(),
            capture_output=True,
            text=True,
            timeout=300,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise RuntimeError(f"base-body compose failed to run: {exc}") from exc
    if r.returncode != 0 or not r.stdout.strip():
        raise RuntimeError(
            f"base-body compose failed under {config.LAB_PYTHON} "
            f"(rc={r.returncode}): {r.stderr.strip()[-800:]}"
        )
    return r.stdout


def lab_spec(substrate_name: str) -> BenchSpec:
    """The LAB BenchSpec for one substrate cell. A value, not a code path."""
    if substrate_name not in ("oc", "cx"):
        raise ValueError(f"substrate must be 'oc' or 'cx', got {substrate_name!r}")
    channel = resolve_channel_model(None, None, effort="high")
    return BenchSpec(
        name="lab",
        runs_root=config.RUNS / "lab",
        install_mode="workspace_config" if substrate_name == "oc" else "codex_root",
        prompts=LAB_BASE,
        channels={"proposer": channel, "selector": channel},
        domain_word="practice area",
        leak_globs=("task.json",),
        allow_subagents=False,
        reserved_scripts=_runtime_scripts() if substrate_name == "oc" else frozenset(),
        proposer_deliverables="contents",
        obs_trunc=50_000,
    )


class LabAdapter(ValidationMixin, DeliverablesMixin):
    """The BenchmarkAdapter surface for LAB, on either substrate.

    skill_mode: `native` loads the base skill manuals on demand; `inline` puts the
    docx/xlsx/pptx manuals in the always-on body, which every proposal must re-emit.
    Switching moves the recorded baseline.
    """

    def __init__(
        self,
        *,
        substrate: str = "oc",
        model: str | None = None,
        timeout: int | None = None,
        skill_mode: str = "native",
        solver_effort: str = "high",
        judge_model: str = JUDGE_MODEL,
        split_file: Path | None = None,
    ):
        self.split_file = split_file
        if skill_mode not in ("native", "inline"):
            raise ValueError(f"skill_mode must be 'native' or 'inline', got {skill_mode!r}")
        self.spec = lab_spec(substrate)
        if substrate == "oc":
            self.substrate = OpencodeSubstrate(launcher=self._launch_oc)
            self.model = model or config.SOLVER_MODEL_OC
            self._results_root = config.RUNS / "lab" / "results" / "oc"
        else:
            self.substrate = CodexSubstrate(launcher=self._launch_cx)
            self.model = model or config.SOLVER_MODEL_CX

            self._results_root = config.RUNS / "lab" / "results" / "cx"
        self.timeout = int(timeout or 3600)
        self.skill_mode = skill_mode
        self.solver_effort = solver_effort
        self.judge_model = judge_model
        self._deliverables: dict[str, dict[str, str]] = {}

    def tasks(self, split: str = "all") -> list[str]:
        return select(discover("lab"), split, self.split_file, benchmark="lab")

    def domain_of(self, task_id: str) -> str:
        return task_id.split("/", 1)[0]

    def reference_domain_order(self) -> list[str]:
        return sorted(set(discover("lab").values()))

    def prompts_for(self, task_id: str) -> BenchPrompts:
        """Practice-area + work-type overlay; criteria stripped at the same read boundary."""
        task = self._task_json(task_id)
        return lab_prompts(
            practice_area=self.domain_of(task_id), work_type=str(task.get("work_type", ""))
        )

    def _task_json(self, task_id: str) -> dict:
        """task.json WITHOUT `criteria` — the ONLY place this adapter reads a task."""
        p = config.lab_repo() / "tasks" / task_id / "task.json"
        data = json.loads(p.read_text(encoding="utf-8"))
        data.pop("criteria", None)
        return data

    def task_prompt(self, task_id: str, *, max_chars: int = 12_000) -> str:
        """Answer-free markdown rendering of a task (the frozen tts_lab wording)."""
        t = self._task_json(task_id)
        parts = [
            f"# TASK {task_id}",
            f"**Title:** {t.get('title', '')}",
            f"**Work type:** {t.get('work_type', '')}",
        ]
        tags = t.get("tags") or []
        if tags:
            parts.append("**Tags:** " + ", ".join(str(x) for x in tags))
        parts.append("\n## Instructions\n" + str(t.get("instructions", "")).strip())
        deliv = t.get("deliverables") or {}
        if deliv:
            lines = [
                f"- `{name}`" + (f" — {desc}" if desc and desc != name else "")
                for name, desc in deliv.items()
            ]
            parts.append("\n## Deliverables\n" + "\n".join(lines))
        return "\n\n".join(parts)[:max_chars]

    def task_files(self, task_id: str) -> Path | None:
        """The data room the work was done against. `criteria` lives in task.json, not here."""
        d = config.lab_repo() / "tasks" / task_id / "documents"
        return d if d.is_dir() else None

    def _run_dir(self, run_id: str) -> Path:
        return self._results_root / run_id

    def execute(
        self, task_id: str, harness_dir: Path | None, run_id: str, *, timeout: int | None = None
    ) -> Path:
        out = self._run_dir(run_id)
        inputs = RM.inputs_fingerprint(self.task_prompt(task_id), self.task_files(task_id))
        reusable = RM.is_complete(out, harness_dir=harness_dir, inputs=inputs)
        if reusable and self.artifacts_intact(out):
            self._check_tool_gate(out)
            return out
        if out.is_dir() and any(out.iterdir()):
            reason = RM.why_not(out, harness_dir=harness_dir, inputs=inputs)
            if reason == "reusable":
                reason = "output fingerprint missing or changed"
            print(
                f"  [lab-{self.substrate.name}] re-rolling {run_id}: {reason}",
                flush=True,
            )
            self._safe_rmtree(out)
        self._deliverables.pop(str(out.resolve()), None)
        install = self._install(harness_dir)
        try:
            self.substrate.execute(task_id, install, [run_id], int(timeout or self.timeout))
        finally:
            if install.extras.get("harness") == "staged":
                shutil.rmtree(install.staging_dir, ignore_errors=True)
        if not (out / "metrics.json").is_file():
            raise RuntimeError(
                f"LAB rollout did not produce metrics.json: {out} — the runner refuses to "
                f"write it when the session stream had no parseable events (dead chain / "
                f"missing binary), so this failure must not be cached"
            )
        self._check_tool_gate(out)
        RM.mark_complete(
            out,
            run_id=run_id,
            harness_dir=harness_dir,
            inputs=inputs,
            extra={"output_fingerprint": self._output_fingerprint(out)},
        )
        return out

    def _install(self, harness_dir: Path | None) -> Install:
        """BASE (harness_dir=None) is a value: fingerprint 'base', and the launcher decides
        what 'base' means on its substrate."""
        if harness_dir is None:
            return Install(
                staging_dir=self.base_harness(), fingerprint="base", extras={"harness": "base"}
            )
        inst = self.substrate.materialise(Path(harness_dir), self.spec, {})
        return Install(
            staging_dir=inst.staging_dir,
            fingerprint=inst.fingerprint,
            extras={**inst.extras, "harness": "staged"},
        )

    def _launch_oc(self, req: RunRequest, install: Install) -> list[Path]:
        runner = config.lab_repo() / "opencode" / "run_opencode.py"
        _require_runner(runner)
        dirs = []
        for run_id in req.run_ids:
            cmd = [
                str(config.LAB_PYTHON),
                "-u",
                str(runner),
                "--task",
                req.task_ref,
                "--run-id",
                run_id,
                "--results-root",
                str(self._results_root),
                "--model",
                self.model,
                "--tool-mode",
                "base",
                "--reasoning-effort",
                self.solver_effort,
                "--skill-mode",
                self.skill_mode,
                "--timeout",
                str(req.timeout),
                "--opencode-dir",
                str(config.OPENCODE_DIR),
                "--bun",
                str(config.BUN),
            ]
            if install.extras.get("harness") != "base":
                cmd += ["--harness-dir", str(install.staging_dir)]
            try:
                run_detached(
                    cmd,
                    cwd=config.lab_repo(),
                    env=_lab_env(keep=config.provider_keys(self.model)),
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=req.timeout * 2 + 600,
                )
            except subprocess.TimeoutExpired:
                print(f"  [lab-oc] runner wall-timeout for {req.task_ref} @ {run_id}", flush=True)
            dirs.append(self._run_dir(run_id))
        return dirs

    def _launch_cx(self, req: RunRequest, install: Install) -> list[Path]:
        runner = config.lab_repo() / "external" / "adapt_runs_cx" / "run_codex_lab.py"
        _require_runner(runner)
        dirs = []
        for run_id in req.run_ids:
            cmd = [
                str(config.LAB_PYTHON),
                "-u",
                str(runner),
                "--task",
                req.task_ref,
                "--run-id",
                run_id,
                "--model",
                self.model,
                "--reasoning-effort",
                self.solver_effort,
                "--timeout",
                str(req.timeout),
                "--harness-dir",
                str(install.staging_dir),
            ]

            env = {
                **_lab_env(),
                "ADAPT_LABCX_CODEX_BIN": str(Path(config.CODEX_DIST) / "codex"),
                "ADAPT_LABCX_RESULTS": str(self._results_root),
                "ADAPT_LABCX_SCRATCH": os.environ.get("ADAPT_LABCX_SCRATCH")
                or str(config.RUNS / "lab" / "scratch"),
                "ADAPT_LABCX_BASE_URL": os.environ.get("ADAPT_LABCX_BASE_URL")
                or config.CODEX_BASE_URL,
            }
            if config.VERTEX_PROXY_KEY:
                env["VERTEX_PROXY_KEY"] = config.VERTEX_PROXY_KEY

            try:
                run_detached(
                    cmd,
                    cwd=config.lab_repo(),
                    env=env,
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=req.timeout + 900,
                )
            except subprocess.TimeoutExpired:
                print(f"  [lab-cx] runner wall-timeout for {req.task_ref} @ {run_id}", flush=True)
            dirs.append(self._run_dir(run_id))
        return dirs

    def _safe_rmtree(self, d: Path) -> None:
        """rm -rf restricted to this cell's results root — a guard, not a convenience."""
        d = Path(d).resolve()
        root = self._results_root.resolve()
        if root != d and root not in d.parents:
            raise RuntimeError(f"refusing to remove {d}: outside the LAB results root {root}")
        shutil.rmtree(d, ignore_errors=True)


    def base_harness(self) -> Path:
        """The unmodified tree this cell starts from, materialised once per process and per
        pid: the domain threads of one sweep share the path."""
        if self.substrate.name == "oc":
            d = self.spec.runs_root / f"_base_harness_{self.skill_mode}_{os.getpid()}"
        else:
            d = self.spec.runs_root / f"_base_harness_cx_{os.getpid()}"
        with _BASE_LOCK:
            if d not in _BASE_DONE:
                if self.substrate.name == "oc":
                    HT.write_tree(
                        OPENCODE_SURFACE,
                        {
                            "systemprompt.md": _opencode_base_body(self.skill_mode),
                            "guardrails.md": "",
                            "LongTermMEMORY.md": "",
                            "tool_descriptions/tool_guidance.md": "",
                        },
                        d,
                    )
                else:
                    HT.write_tree(CODEX_SURFACE, {"AGENTS.md": CODEX_BASE_BODY}, d)
                _BASE_DONE.add(d)
        return d


    def preflight(self) -> None:
        """Everything money-adjacent, checked before a rollout is paid for."""
        self.substrate.preflight()
        if not config.LAB_PYTHON.is_file():
            raise RuntimeError(
                f"LAB interpreter missing at {config.LAB_PYTHON}; run python scripts/setup_benchmark.py lab"
            )
        if self.substrate.name == "oc":
            _require_runner(config.lab_repo() / "opencode" / "run_opencode.py")
            _require_runtime_scripts()
        else:
            _require_runner(config.lab_repo() / "external" / "adapt_runs_cx" / "run_codex_lab.py")
        try:
            r = subprocess.run(
                [str(config.LAB_PYTHON), "-c", "import evaluation.scoring"],
                cwd=config.lab_repo(),
                env=_lab_env(),
                capture_output=True,
                text=True,
                timeout=120,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise RuntimeError(f"could not probe the LAB judge reader: {exc}") from exc
        if r.returncode != 0:
            raise RuntimeError(
                f"`import evaluation.scoring` fails under {config.LAB_PYTHON} "
                f"({r.stderr.strip().splitlines()[-1] if r.stderr.strip() else 'no output'}) "
                f"— run python scripts/setup_benchmark.py lab to install its dependency environment"
            )

    def score(self, run_dir: Path, task_id: str) -> dict | None:
        """LAB's own judge (evaluation.run_eval). Judge failure => None, NEVER 0, and
        nothing is cached. The ABSOLUTE run dir is passed: run_eval joins its own
        RESULTS_DIR with it, and an absolute right-hand side wins that join."""
        p = Path(run_dir) / "scores.json"
        if not p.is_file():
            cmd = [
                str(config.LAB_PYTHON),
                "-u",
                "-m",
                "evaluation.run_eval",
                "--run-id",
                str(Path(run_dir).resolve()),
                "--task",
                task_id,
                "--judge-model",
                self.judge_model,
            ]
            log = Path(run_dir) / "judge.log"
            try:
                with log.open("w", encoding="utf-8") as out:
                    run_detached(
                        cmd,
                        cwd=config.lab_repo(),
                        env=_lab_env(keep=_judge_keys(self.judge_model)),
                        stdin=subprocess.DEVNULL,
                        stdout=out,
                        stderr=subprocess.STDOUT,
                        timeout=3600,
                    )
            except (OSError, subprocess.TimeoutExpired):
                return None
            except RuntimeError as exc:
                raise RuntimeError(f"{exc}; see {log}") from None
        s = _json_or_none(p)
        if s is None:
            return None
        return {
            "n_passed": s.get("n_passed"),
            "n_criteria": s.get("n_criteria"),
            "all_pass": s.get("all_pass"),
        }


__all__ = ["LabAdapter", "lab_spec", "lab_prompts", "LAB_BASE", "CODEX_BASE_BODY", "JUDGE_MODEL"]
