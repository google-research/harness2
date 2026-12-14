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

"""JobBench adapter: tasks, splits, prompts, launcher bodies, deliverables and scores.

Rollouts are addressed by LABEL, not by run directory: the run store is dataset-addressed
and shared by every setting, so the run_id becomes the label.
"""

from __future__ import annotations

import os
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

from .. import config
from ..core import runmark as RM
from ..core import tree as HT
from ..core.spec import BenchPrompts, BenchSpec, resolve_channel_model
from ..install import codex_config_error
from ..substrate.base import Install, RunRequest
from ..substrate.codex import CodexSubstrate
from ..substrate.opencode import OUTPUT_TOKEN_MAX, OpencodeSubstrate
from .jb_judge import (
    _EXTRACT_CACHE,
    JudgeMixin,
    _has_events,
)
from .jb_prompts import JOBBENCH_BASE as JOBBENCH_BASE
from .jb_prompts import JOBBENCH_DOMAINS as JOBBENCH_DOMAINS
from .jb_prompts import JOBBENCH_PROFESSIONS as JOBBENCH_PROFESSIONS
from .jb_prompts import jobbench_prompts
from .jb_render import (
    _render_ctx,
    compose_agent_body,
    render_opencode_tree,
)
from .tasks import discover, select

_RUNNER_DIR = config.THIRD_PARTY / "jb_runner"
_STORE_SEED_LOCK = threading.Lock()

OC_RUNNER = Path(__file__).resolve().parent / "jb_opencode_runner.py"
CX_RUNNER = _RUNNER_DIR / "run_benchmark_codex_cli_adapt.sh"
OC_BASE_HARNESS = _RUNNER_DIR / "harness_baseline_oc"
CX_BASE_HARNESS = _RUNNER_DIR / "codex_base_harness"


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


_INSTALL_MODE = {"oc": "workspace_agents_md", "cx": "codex_root"}

_DEFAULT_TIMEOUT = {"oc": 2400, "cx": 3600}


def _channels() -> dict:
    """Improver channel, resolved through core.spec.resolve_channel_model."""
    ch = resolve_channel_model(None, None, effort="high")
    return {"proposer": ch, "selector": ch}


def make_spec(substrate: str) -> BenchSpec:
    if substrate not in _INSTALL_MODE:
        raise ValueError(f"JobBench substrate must be 'oc' or 'cx', got {substrate!r}")
    return BenchSpec(
        name="jb",
        runs_root=config.RUNS / "jb",
        install_mode=_INSTALL_MODE[substrate],
        prompts=jobbench_prompts(),
        channels=_channels(),
        domain_word="profession",
        leak_globs=("RUBRICS.json", "eval_result/**", "expected/**", "reference/**"),
        allow_subagents=(substrate == "oc"),
        obs_trunc=config.JB_OBS_TRUNC,
        proposer_deliverables="contents",
    )


class JobBenchAdapter(JudgeMixin):
    """JobBench behind the BenchmarkAdapter protocol, on either substrate."""

    def __init__(
        self,
        substrate: str = "oc",
        *,
        timeout: int | None = None,
        store_root: Path | None = None,
        split_file: Path | None = None,
    ):
        self.split_file = split_file
        self.spec = make_spec(substrate)
        launcher = self._launch_opencode if substrate == "oc" else self._launch_codex
        self.substrate = (
            OpencodeSubstrate(launcher=launcher)
            if substrate == "oc"
            else CodexSubstrate(launcher=launcher)
        )
        self.timeout = int(timeout or _DEFAULT_TIMEOUT[substrate])
        self.store = Path(store_root) if store_root else config.RUNS / "jb" / "dataset"

    def tasks(self, split: str = "all") -> list[str]:
        return select(discover("jb"), split, self.split_file, benchmark="jb")

    def domain_of(self, task_id: str) -> str:
        return task_id.split("/", 1)[0]

    def reference_domain_order(self) -> list[str]:
        return sorted(set(discover("jb").values()))

    def prompts_for(self, task_id: str) -> BenchPrompts:
        return jobbench_prompts(domain=self.domain_of(task_id), profession=task_id.split("/", 1)[0])

    def task_prompt(self, task_id: str) -> str:
        """TASK_INSTRUCTIONS.txt, as the agent received it."""
        p = self._dataset_task(task_id) / "task_folder" / "TASK_INSTRUCTIONS.txt"
        if not p.is_file():
            raise FileNotFoundError(
                f"task instructions missing: {p} — re-materialise dependencies/job-bench-eval's "
                f"dataset/main (recipe in dependencies/PINNED.md)"
            )
        return p.read_text(encoding="utf-8", errors="replace")

    def task_files(self, task_id: str) -> Path | None:
        d = self._dataset_task(task_id) / "task_folder"
        return d if d.is_dir() else None

    def _dataset_task(self, task_id: str) -> Path:
        if "/" not in task_id or ".." in task_id or task_id.startswith("/"):
            raise ValueError(
                f"malformed JobBench task id {task_id!r} (expected '<profession>/task<N>')"
            )
        return config.jb_repo() / "dataset" / "main" / task_id

    def _out_dir(self, task_id: str, label: str) -> Path:
        return self.store / task_id / "model_output" / label

    def _traj_dir(self, task_id: str, label: str) -> Path:
        return self.store / task_id / "model_traj" / label

    def _task_and_label(self, run_dir: Path) -> tuple[str, str]:
        """`<store>/<profession>/<taskN>/model_output/<label>` -> (task_id, label)."""
        p = Path(run_dir)
        parts = p.parts
        if "model_output" not in parts:
            raise ValueError(f"{p} is not a JobBench model_output run directory")
        i = parts.index("model_output")
        return "/".join(parts[i - 2 : i]), p.name

    def _ensure_store_task(self, task_id: str) -> Path:
        """Copy the clean task inputs from the dataset into the run store, once, atomically."""
        dst = self.store / task_id / "task_folder"
        if dst.is_dir():
            return dst
        src = self._dataset_task(task_id) / "task_folder"
        if not src.is_dir():
            raise FileNotFoundError(
                f"dataset task inputs missing: {src} — re-materialise dependencies/job-bench-eval "
                f"(recipe in dependencies/PINNED.md)"
            )
        dst.parent.mkdir(parents=True, exist_ok=True)
        with _STORE_SEED_LOCK:
            if dst.is_dir():
                return dst
            tmp = dst.parent / f".task_folder.tmp.{os.getpid()}.{threading.get_ident()}"
            shutil.copytree(src, tmp, dirs_exist_ok=True)
            try:
                os.rename(tmp, dst)
            except OSError:
                shutil.rmtree(tmp, ignore_errors=True)
                if not dst.is_dir():
                    raise
        return dst

    def execute(
        self, task_id: str, harness_dir: Path | None, run_id: str, *, timeout: int | None = None
    ) -> Path:
        """One rollout; the label carries the whole namespace (run_id, / rewritten __)."""
        label = run_id.replace("/", "__")
        out = self._out_dir(task_id, label)
        mark = self._traj_dir(task_id, label)
        inputs = RM.inputs_fingerprint(self.task_prompt(task_id), self.task_files(task_id))
        reusable = RM.is_complete(mark, harness_dir=harness_dir, inputs=inputs)
        if reusable and self.artifacts_intact(out):
            out.mkdir(parents=True, exist_ok=True)
            return out
        if out.is_dir() or mark.is_dir():
            reason = RM.why_not(mark, harness_dir=harness_dir, inputs=inputs)
            if reason == "reusable":
                reason = "output fingerprint missing or changed"
            print(
                f"  [jb-{self.substrate.name}] re-rolling {label}: {reason}",
                flush=True,
            )
        shutil.rmtree(out, ignore_errors=True)
        shutil.rmtree(mark, ignore_errors=True)
        _EXTRACT_CACHE.pop(str(out.resolve()), None)
        reporting, own = self._details_candidates(task_id, label)
        if reporting is not None:
            reporting.unlink(missing_ok=True)
        if own.parent.is_dir():
            shutil.rmtree(own.parent)
        self._ensure_store_task(task_id)
        src = Path(harness_dir) if harness_dir is not None else self.base_harness()
        install = self.substrate.materialise(src, self.spec, {})
        try:
            dirs = self.substrate.execute(task_id, install, [run_id], int(timeout or self.timeout))
        finally:
            shutil.rmtree(install.staging_dir, ignore_errors=True)
        out.mkdir(parents=True, exist_ok=True)
        RM.mark_complete(
            mark,
            run_id=run_id,
            harness_dir=harness_dir,
            inputs=inputs,
            extra={"output_fingerprint": self._output_fingerprint(out)},
        )
        return dirs[0]

    def _output_fingerprint(self, run_dir: Path) -> str | None:
        return RM.fingerprint(run_dir) if self.delivered(run_dir) else None

    def artifacts_intact(self, run_dir: Path) -> bool:
        task_id, label = self._task_and_label(run_dir)
        trajectory_dir = self._traj_dir(task_id, label)
        marker = RM.read_mark(trajectory_dir) or {}
        return (
            "output_fingerprint" in marker
            and marker["output_fingerprint"] == self._output_fingerprint(run_dir)
            and (
                self.delivered(run_dir)
                or any(_has_events(path) for path in trajectory_dir.glob("*.jsonl"))
            )
        )

    def delivered(self, run_dir: Path) -> bool:
        return Path(run_dir).is_dir() and any(p.is_file() for p in Path(run_dir).rglob("*"))

    def _launch_common(self, req: RunRequest) -> tuple[str, str, int]:
        if len(req.run_ids) != 1:
            raise ValueError(
                f"JobBench rolls one run per invocation (no batch substrate "
                f"here); got {len(req.run_ids)} run ids"
            )
        return req.task_ref, req.run_ids[0].replace("/", "__"), int(req.timeout)

    def _launch_opencode(self, req: RunRequest, install: Install) -> list[Path]:
        task_id, label, t = self._launch_common(req)
        self.substrate.preflight()
        render_dir = Path(tempfile.mkdtemp(prefix=f"hrender_{label}_"))
        render_opencode_tree(install.staging_dir, render_dir, _render_ctx(self.domain_of(task_id)))
        env = {
            **config.scrub_env(keep=config.provider_keys(config.SOLVER_MODEL_OC)),
            "TASK_IDS": task_id,
            "LABEL": label,
            "HARNESS_RENDER_DIR": str(render_dir),
            "AGENT_NAME": "",
            "TASKS_BASE_DIR": str(self.store),
            "OPENCODE_DIR": str(config.OPENCODE_DIR),
            "MODEL_ID": config.SOLVER_MODEL_OC,
            "TIMEOUT_PER_TASK": str(t),
            "MAX_RETRIES": "2",
            "MAX_CONCURRENT": "1",
            "OPENCODE_EXPERIMENTAL_OUTPUT_TOKEN_MAX": str(OUTPUT_TOKEN_MAX),
        }
        self._run_runner(OC_RUNNER, env, wall=2 * t + 600, label=label)
        return [self._require_artifacts(task_id, label)]

    def _launch_codex(self, req: RunRequest, install: Install) -> list[Path]:
        task_id, label, t = self._launch_common(req)
        self.substrate.preflight()
        codex_home = config.CODEX_HOME_DIR
        stale = codex_config_error()
        if stale is not None:
            raise RuntimeError(stale)
        env = self.substrate.exec_env(os.environ, codex_home=codex_home)
        env.update(
            {
                "HARNESS2_CODEX_BIN": str(Path(config.CODEX_DIST) / "codex"),
                "TASK_IDS": task_id,
                "LABEL": label,
                "HARNESS_RENDER_DIR": str(install.staging_dir),
                "TASKS_BASE_DIR": str(self.store),
                "BENCHMARK_MODELS": config.SOLVER_MODEL_CX,
                "MAX_CONCURRENT_PER_MODEL": "1",
                "TIMEOUT_PER_TASK": str(t),
                "VERTEX_PROXY_KEY": config.VERTEX_PROXY_KEY,
            }
        )
        self._run_runner(CX_RUNNER, env, wall=t + 600, label=label)
        return [self._require_artifacts(task_id, label)]

    def _run_runner(self, runner: Path, env: dict, *, wall: int, label: str) -> None:
        """Run the packaged launcher; timeouts leave the rollout incomplete."""
        if not runner.is_file():
            raise FileNotFoundError(
                f"JobBench runner missing: {runner}; reinstall the Harness² package."
            )
        env = {
            **env,
            "PATH": f"{config.JB_JUDGE_PYTHON.parent}:{config.BUN.parent}:" + env.get("PATH", ""),
        }
        argv = ["bash", str(runner)] if runner.suffix == ".sh" else [sys.executable, str(runner)]
        try:
            run_detached(argv, env=env, stdin=subprocess.DEVNULL, timeout=wall)
        except subprocess.TimeoutExpired:
            raise RuntimeError(
                f"runner wall-timeout ({wall}s) for {label}; artifacts left UNMARKED so the "
                f"next attempt re-rolls instead of adopting a truncated rollout"
            ) from None

    def _require_artifacts(self, task_id: str, label: str) -> Path:
        out, traj = self._out_dir(task_id, label), self._traj_dir(task_id, label)
        has_out = out.is_dir() and any(out.iterdir())
        if not has_out:
            # A trajectory is not liveness: an attempt abandoned on a 401 or a rate-limit
            # storm still leaves .jsonl events behind. Both launchers already exit
            # non-zero here, so this only catches a launcher that forgot to; the rollout
            # stays UNMARKED so the next attempt re-rolls rather than being cached and
            # scored as a real zero.
            has_traj = traj.is_dir() and any(_has_events(p) for p in traj.glob("*.jsonl"))
            raise RuntimeError(
                f"JobBench produced no output for {task_id} @ {label} "
                f"({'trajectory without deliverables' if has_traj else 'dead agent'}: "
                f"proxy/auth/binary) -- left UNMARKED so the next attempt re-rolls "
                f"instead of serving an empty rollout as evidence"
            )
        return out

    def trajectory(self, run_dir: Path, *, obs_trunc: int) -> str:
        """Newest attempt's event stream, via the substrate's renderer."""
        task_id, label = self._task_and_label(run_dir)
        td = self.store / task_id / "model_traj" / label
        files = (
            sorted(td.glob("*.jsonl"), key=lambda p: p.stat().st_mtime, reverse=True)
            if td.is_dir()
            else []
        )
        if not files:
            return f"(no trajectory for {task_id} @ {label})"
        return self.substrate.read_trajectory(files[0], obs_trunc=obs_trunc, max_chars=8_000_000)


    def base_harness(self) -> Path:
        base = OC_BASE_HARNESS if self.substrate.name == "oc" else CX_BASE_HARNESS
        if not HT.is_tree(self.substrate.surface(), base):
            raise FileNotFoundError(
                f"JobBench base harness missing or not a {self.substrate.surface().name} "
                f"tree: {base} — restore third_party/jb_runner/; an absent base would make "
                f"every base rollout silently harness-free"
            )
        return base

    def validate_tree(self, tree: dict) -> None:
        """JobBench adds no environment invariant beyond the framework rules."""
        return None

    def preflight(self) -> None:
        """Check everything money-adjacent before a rollout is paid for."""
        self.substrate.preflight()
        judge_py = config.jb_repo() / "eval" / "judge.py"
        if not judge_py.is_file():
            raise RuntimeError(
                f"upstream JobBench judge missing at {judge_py}; run scripts/setup_benchmark.py jb"
            )
        if self.substrate.name == "cx":
            config.require("HARNESS2_CODEX_API_KEY", needed_by="JB codex cells")
            # The rollout reads the endpoint from CODEX_HOME/config.toml, not from the
            # environment the substrate preflight just probed; refuse to report ready
            # for an endpoint the run would never contact.
            stale = codex_config_error()
            if stale is not None:
                raise RuntimeError(stale)
        py = config.JB_JUDGE_PYTHON
        remedy = "python scripts/setup_benchmark.py jb"
        if not py.is_file():
            raise RuntimeError(f"JB judge interpreter missing at {py}; {remedy}")
        try:
            r = subprocess.run(
                [str(py), "-c", "import pandas, openpyxl, docx"],
                capture_output=True,
                text=True,
                timeout=300,
            )
        except (subprocess.SubprocessError, OSError) as exc:
            raise RuntimeError(
                f"JB judge interpreter {py} could not be run: {exc}; {remedy}"
            ) from exc
        if r.returncode != 0:
            raise RuntimeError(
                f"JB judge interpreter {py} lacks the extraction deps (pandas, openpyxl, "
                f"python-docx): {r.stderr.strip()[-300:]} -- {remedy}. Without them the judge "
                f"grades '[ERROR: ... not available]' text as a real zero."
            )
        if not config.JB_JUDGE_API_BASE:
            print(
                "  [jb] WARNING: HARNESS2_JUDGE_BASE_URL is empty; rollouts will run "
                "but judging refuses until it is set (see .env.example)",
                flush=True,
            )


__all__ = [
    "JobBenchAdapter",
    "make_spec",
    "jobbench_prompts",
    "compose_agent_body",
    "render_opencode_tree",
    "OC_RUNNER",
    "CX_RUNNER",
    "OC_BASE_HARNESS",
    "CX_BASE_HARNESS",
]
