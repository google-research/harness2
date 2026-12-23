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

"""JobBench pi launcher: stage a task workspace, run the pi coding agent in it, keep the
artifacts.

Derived from jb_opencode_runner.py: same workspace staging, output/trajectory layout and
retry contract; the executor is `pi -p --mode json` with the staged harness passed
explicitly (AGENTS.md appended to the system prompt, `.pi/skills/*` via --skill,
`.pi/extensions/*.ts` via -e).
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from .. import config
from ..substrate.pi import PI_SURFACE, PiSubstrate

TEMP_BASE = Path("/tmp/hevo_ws")
TRAJ_DIR_NAME = "model_traj"
EVENT_PREFIX = '{"type":'
PROMPT = """=== TASK FOLDER ===
{task_folder}

=== INSTRUCTIONS ===
1. Read the TASK_INSTRUCTIONS.txt file in the task folder above
2. Based on the Reference Files section in TASK_INSTRUCTIONS.txt, read the corresponding files from the same task folder using appropriate tools.
3. Complete the task as specified in TASK_INSTRUCTIONS.txt
4. Only save the final deliverables to the output directory specified below. Do not save any intermediate or temporary files.

=== OUTPUT DIRECTORY ===
{output_dir}

IMPORTANT:
- All reference files are in the task folder: {task_folder}
- Only save the final deliverables to the output directory {output_dir}. Do not save any intermediate or temporary files.
- You MUST only access files within {workspace} or search online for new reference files if you find needed. Do NOT access any files or directories in this system outside of this path.
- If you encounter ambiguous or conflicting information, analyze the conflict, explain your reasoning, and justify the approach you choose.
- If a file cannot be read directly (e.g., .xlsx, .docx, .db, .pptx), use appropriate tools, MCP servers, or code to extract and process its contents."""


@dataclass(frozen=True)
class Settings:
    task_ids: tuple[str, ...]
    label: str
    render_dir: Path
    tasks_base: Path
    model_id: str
    timeout_per_task: str
    max_retries: int
    log_dir: Path


def _settings() -> Settings:
    env = os.environ
    missing = [n for n in ("MODEL_ID", "LABEL", "HARNESS_RENDER_DIR", "TASK_IDS") if not env.get(n)]
    if missing:
        raise SystemExit(f"[ERROR] unset: {', '.join(missing)}")
    render_dir = Path(env["HARNESS_RENDER_DIR"])
    if not (render_dir / "AGENTS.md").is_file():
        raise SystemExit(f"[ERROR] HARNESS_RENDER_DIR has no AGENTS.md: {render_dir}")
    tasks_base = Path(env.get("TASKS_BASE_DIR") or config.jb_repo() / "dataset" / "main")
    return Settings(
        task_ids=tuple(env["TASK_IDS"].split()),
        label=env["LABEL"],
        render_dir=render_dir,
        tasks_base=tasks_base,
        model_id=env["MODEL_ID"],
        timeout_per_task=env.get("TIMEOUT_PER_TASK") or "3600",
        max_retries=int(env.get("MAX_RETRIES") or 2),
        log_dir=tasks_base / ".harness2-logs",
    )


def _hms() -> str:
    return datetime.now().strftime("%H:%M:%S")


def _stamp() -> str:
    return datetime.now().strftime("%Y%m%d_%H%M%S")


def _nonempty(path: Path) -> bool:
    return path.is_dir() and any(path.iterdir())


def _log(log_file: Path, line: str) -> None:
    print(line, flush=True)
    with log_file.open("a", encoding="utf-8") as fh:
        fh.write(line + "\n")


def _sandbox(workspace: Path) -> Path:
    return workspace.parent / f"sb-{hashlib.sha1(workspace.name.encode()).hexdigest()[:12]}"


def _stage_sandbox(workspace: Path) -> None:
    sandbox = _sandbox(workspace)
    shutil.rmtree(sandbox, ignore_errors=True)
    for name in ("npm-global", "python-user", "tmp"):
        (sandbox / name).mkdir(parents=True)


def _isolation_env(workspace: Path, path: str) -> dict[str, str]:
    sandbox = _sandbox(workspace)
    npm, user = sandbox / "npm-global", sandbox / "python-user"
    return {
        "NPM_CONFIG_PREFIX": str(npm),
        "PYTHONUSERBASE": str(user),
        "TMPDIR": str(sandbox / "tmp"),
        "PATH": ":".join(p for p in (str(npm / "bin"), str(user / "bin"), path) if p),
    }


def _stage(task_dir: Path, render_dir: Path, workspace: Path) -> None:
    shutil.rmtree(workspace, ignore_errors=True)
    (workspace / "output").mkdir(parents=True)
    shutil.copytree(task_dir, workspace / "task_folder")
    for entry in ("AGENTS.md", ".pi", "scripts"):
        src = render_dir / entry
        if src.is_dir():
            shutil.copytree(src, workspace / entry)
        elif src.is_file():
            shutil.copy2(src, workspace / entry)


def _reset_task(task_dir: Path, render_dir: Path, workspace: Path) -> None:
    """Restore a pristine task_folder, output/ and staged harness before a retry."""
    _stage(task_dir, render_dir, workspace)


def _attempt(
    cfg: Settings, workspace: Path, traj_file: Path, log_file: Path, task_name: str, attempt: int
) -> int:
    """Run pi once; its JSONL event stream lands in `traj_file`, stderr in the log."""
    prompt = PROMPT.format(
        task_folder=workspace / "task_folder",
        output_dir=workspace / "output",
        workspace=workspace,
    )
    substrate = PiSubstrate()
    argv = substrate.exec_argv(prompt, workspace, cfg.model_id)
    env = substrate.exec_env(os.environ, model=cfg.model_id)
    env.update(_isolation_env(workspace, env.get("PATH", os.defpath)))
    handle, raw = tempfile.mkstemp(prefix=f".{task_name}_a{attempt}.stdout.", dir=traj_file.parent)
    os.close(handle)
    timed_out = False
    with open(raw, "w", encoding="utf-8") as out, log_file.open("a", encoding="utf-8") as err:
        try:
            proc = subprocess.run(
                argv,
                cwd=workspace,
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=out,
                stderr=err,
                timeout=max(1, int(cfg.timeout_per_task)),
            )
            code = proc.returncode
        except subprocess.TimeoutExpired:
            code = 124
            timed_out = True
    with open(raw, encoding="utf-8", errors="replace") as src:
        traj_file.write_text(
            "".join(ln for ln in src if ln.startswith(EVENT_PREFIX)), encoding="utf-8"
        )
    os.unlink(raw)
    if timed_out:
        _log(log_file, f"[{_hms()}] TIMEOUT after {cfg.timeout_per_task}s")
    return code


def _note_exit(traj_file: Path, log_file: Path, code: int, *, limit: str, kept: bool) -> None:
    """Close the trajectory with an error event when the executor did not exit cleanly."""
    if code == 0:
        return
    span = f"{limit} s" if limit.isdigit() else limit
    if code == 124:
        why = f"was stopped at the {span} time limit (exit 124)"
    elif code in (-9, 137):
        why = f"was killed with SIGKILL ({code}), after the {span} time limit or by the system"
    elif code < 0:
        why = f"was killed by signal {-code}"
    else:
        why = f"exited with status {code}"
    outcome = (
        "files already in the output directory were kept as the deliverable"
        if kept
        else "the output directory was empty"
    )
    message = f"Rollout runner: the executor {why}; {outcome}."
    event = {
        "type": "error",
        "timestamp": int(datetime.now().timestamp() * 1000),
        "error": {"name": "RunnerExit", "data": {"message": message}},
    }
    with traj_file.open("a", encoding="utf-8") as fh:
        fh.write("\n" + json.dumps(event) + "\n")
    _log(log_file, f"[{_hms()}] EXIT {code}: {message}")


def run_one(cfg: Settings, task_id: str) -> bool:
    task_parent = cfg.tasks_base / task_id
    task_dir = task_parent / "task_folder"
    task_name = task_id.replace("/", "_")
    final_output_dir = task_parent / "model_output" / cfg.label
    traj_dir = task_parent / TRAJ_DIR_NAME / cfg.label
    log_file = cfg.log_dir / f"h2pi_{task_name}_{cfg.label}_{_stamp()}.log"

    if not task_dir.is_dir():
        _log(log_file, f"[ERROR] no task_folder: {task_dir}")
        return False
    if _nonempty(final_output_dir):
        print(f"[{_hms()}] SKIP (done): {task_id} ({cfg.label})", flush=True)
        return True
    traj_dir.mkdir(parents=True, exist_ok=True)

    workspace = TEMP_BASE / f"{task_name}_{cfg.label}_{os.getpid()}"
    output_dir = workspace / "output"
    _stage(task_dir, cfg.render_dir, workspace)
    _stage_sandbox(workspace)

    for attempt in range(1, cfg.max_retries + 1):
        if attempt > 1:
            _reset_task(task_dir, cfg.render_dir, workspace)
            _stage_sandbox(workspace)
        traj_file = traj_dir / f"{task_name}_{cfg.label}_attempt{attempt}_{_stamp()}.jsonl"
        _log(log_file, f"[{_hms()}] run {task_id} ({cfg.label}) attempt {attempt} -> {traj_file}")
        code = _attempt(cfg, workspace, traj_file, log_file, task_name, attempt)
        _note_exit(
            traj_file, log_file, code, limit=cfg.timeout_per_task, kept=_nonempty(output_dir)
        )
        if _nonempty(output_dir):
            break

    delivered = _nonempty(output_dir)
    if delivered:
        final_output_dir.mkdir(parents=True, exist_ok=True)
        for item in sorted(output_dir.iterdir()):
            if not item.name.startswith("."):
                shutil.move(str(item), str(final_output_dir / item.name))
        _log(log_file, f"[{_hms()}] output -> {final_output_dir}")
    else:
        _log(log_file, f"[{_hms()}] NO OUTPUT for {task_id} ({cfg.label})")
    shutil.rmtree(workspace, ignore_errors=True)
    shutil.rmtree(_sandbox(workspace), ignore_errors=True)
    return delivered and _nonempty(final_output_dir)


def main() -> int:
    cfg = _settings()
    print(
        f"=== harness2 pi eval: LABEL={cfg.label} MODEL={cfg.model_id} "
        f"surface={PI_SURFACE.name} ===",
        flush=True,
    )
    print(f"render: {cfg.render_dir}", flush=True)
    cfg.log_dir.mkdir(parents=True, exist_ok=True)
    TEMP_BASE.mkdir(parents=True, exist_ok=True)
    failed = [task_id for task_id in cfg.task_ids if not run_one(cfg, task_id)]
    print(f"=== harness2 pi eval done: {cfg.label} ===", flush=True)
    if failed:
        print(f"no output for: {', '.join(failed)}", flush=True)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
