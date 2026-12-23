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

"""PiSubstrate: the pi coding agent CLI as a solver substrate.

Carries the c1..c8 surface (PI_SURFACE), the one install mode (workspace_pi: AGENTS.md,
.pi and scripts copied to the workspace root), the `pi -p --mode json` flag contract, and
the pi JSONL event-stream trajectory renderer.

Pi is made hermetic by disabling every discovery channel and passing the editable tree
explicitly: `--no-context-files` plus `--append-system-prompt AGENTS.md` (always-on text),
`--no-skills` plus one `--skill <dir>` per skill, and `--no-extensions` plus one `-e <file>`
per plugin. The subagent tool is not built in to pi; the base harness ships it as a plugin
(`.pi/extensions/subagent.ts`) that reads `.pi/agents/<name>.md`.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Mapping

from .. import config
from ..core import runmark as RM
from ..core import tree as HT
from ..core.tree import SurfaceSpec
from .base import Install, Launcher, RunRequest

PI_SURFACE = SurfaceSpec(
    name="pi",
    always_on=("AGENTS.md",),
    always_on_max=8_000,
    always_on_cap_reason=(
        "AGENTS.md is appended to pi's system prompt on EVERY request, and every token here "
        "competes with the agent's own output budget"
    ),
    skill_dir=".pi/skills",
    skill_name_rule="overrides_dir",
    trigger_hint=(
        'Fix it by adding a trigger line naming `{name}` to AGENTS.md, e.g. "When '
        "<the situation this skill handles>, read .pi/skills/{name}/SKILL.md "
        'and follow it."'
    ),
    autotrigger_file="AGENTS.md",
    trigger_line="- When {desc}, read .pi/skills/{name}/SKILL.md and follow it.\n",
    subagent_requires_mode=False,
    plugin_dir=".pi/extensions",
    hooks_file=None,
    compile_skill_scripts=True,
    reject_empty_always_on=True,
    subagent_path=".pi/agents/{name}.md",
    subagent_requires_name=True,
    stubs=(
        (
            "scripts/README.md",
            "<!-- c7: deterministic helpers, run as `python3 scripts/<name>.py`. "
            "Add one by emitting scripts/<name>.py. -->\n",
        ),
        (
            ".pi/agents/README.md",
            "<!-- c5: delegated subagents spawned in their OWN pi process by the `subagent` "
            "tool. Add one as .pi/agents/<name>.md with frontmatter `name: <name>` and "
            "`description:`. -->\n",
        ),
        (
            ".pi/extensions/README.md",
            "<!-- c8: pi extensions. Acts INSIDE the tool loop -- the only lever that can "
            "enforce something the model cannot skip. Add one as .pi/extensions/<name>.ts "
            "exporting `default function (pi: ExtensionAPI)`; subscribe with pi.on(...) and "
            "register tools with pi.registerTool(...). -->\n",
        ),
        (
            ".pi/skills/README.md",
            "<!-- c6: reusable workflows. Add one as .pi/skills/<name>/SKILL.md with YAML "
            "frontmatter: `description:` is REQUIRED (no description = skill dropped "
            "silently); `name:` is optional and must match the directory. Only name + "
            "description are advertised; the body is read on demand. -->\n",
        ),
    ),
)

PI_ROOT_ENTRIES = ("AGENTS.md", ".pi", "scripts")

_PI_THINKING = {
    "off": "off",
    "minimal": "minimal",
    "low": "low",
    "medium": "medium",
    "high": "high",
    "xhigh": "xhigh",
    "max": "max",
}


class PiSubstrate:
    """pi coding agent behind the one Substrate interface."""

    name = "pi"

    def __init__(self, launcher: Launcher | None = None):
        self._launcher = launcher

    def surface(self) -> SurfaceSpec:
        return PI_SURFACE

    def materialise(self, tree_dir: Path, spec, ctx: Mapping[str, str]) -> Install:
        """Stage exactly the workspace_pi entries for a copy to the rollout workspace."""
        if spec.install_mode != "workspace_pi":
            raise ValueError(
                f"install_mode {spec.install_mode!r} is not the pi mode; this substrate "
                f"has exactly one: 'workspace_pi'"
            )
        tree_dir = Path(tree_dir)
        if not HT.is_tree(PI_SURFACE, tree_dir):
            raise ValueError(f"{tree_dir} is not a pi harness tree (no AGENTS.md)")
        staged = Path(tempfile.mkdtemp(prefix="h2-pi-root-"))
        for entry in PI_ROOT_ENTRIES:
            src = tree_dir / entry
            if not src.exists():
                continue
            if src.is_dir():
                shutil.copytree(src, staged / entry)
            else:
                shutil.copy2(src, staged / entry)
        return Install(
            staging_dir=staged,
            fingerprint=RM.fingerprint(tree_dir),
            extras={
                "install_mode": "workspace_pi",
                **{k: v for k, v in ctx.items() if not k.startswith("file:")},
            },
        )

    def exec_argv(self, prompt: str, workspace: Path, model: str, *, reasoning_effort: str = "") -> list[str]:
        """The reference `pi -p --mode json` argv; the real launchers build their own.

        Every discovery channel is disabled so only the staged harness — AGENTS.md as the
        appended system prompt, `.pi/skills/*` via `--skill`, `.pi/extensions/*.ts` via `-e`
        — is in effect. `--` keeps a prompt that starts with `-` from being parsed as flags.
        """
        argv = [
            config.PI_BIN,
            "--mode",
            "json",
            "-p",
            "--no-session",
            "--no-mcp",
            "--offline",
            "--no-extensions",
            "--no-skills",
            "--no-prompt-templates",
            "--no-themes",
            "--no-context-files",
            "--model",
            model,
        ]
        if reasoning_effort:
            level = _PI_THINKING.get(reasoning_effort, reasoning_effort)
            argv += ["--thinking", level]
        ws = Path(workspace)
        if (ws / "AGENTS.md").is_file():
            argv += ["--append-system-prompt", str(ws / "AGENTS.md")]
        skills = ws / PI_SURFACE.skill_dir
        if skills.is_dir():
            for d in sorted(p for p in skills.iterdir() if (p / "SKILL.md").is_file()):
                argv += ["--skill", str(d)]
        ext = ws / PI_SURFACE.plugin_dir if PI_SURFACE.plugin_dir else None
        if ext is not None and ext.is_dir():
            for f in sorted(ext.glob("*.ts")):
                argv += ["-e", str(f)]
        return argv + ["--", prompt]

    def exec_env(self, base_env: Mapping[str, str] | None = None, *, model: str = "") -> dict[str, str]:
        """Scrub host secrets, keeping the provider credentials this model needs."""
        return config.scrub_env(base_env, keep=config.provider_keys(model))

    def execute(
        self, task_ref: str, install: Install, run_ids: list[str], timeout: int
    ) -> list[Path]:
        if self._launcher is None:
            raise RuntimeError(
                "PiSubstrate was constructed without a launcher body; the benchmark "
                "adapter must supply one (it owns workspace staging, model flags and "
                "read-back locations)"
            )
        return self._launcher(
            RunRequest(task_ref=task_ref, run_ids=tuple(run_ids), timeout=int(timeout)), install
        )

    def read_trajectory(
        self, stream_path: Path, *, obs_trunc: int, max_chars: int, args_trunc: int = 400
    ) -> str:
        return render_events(
            Path(stream_path), obs_trunc=obs_trunc, max_chars=max_chars, args_trunc=args_trunc
        )

    def preflight(self) -> None:
        """Check the pi CLI is present and runnable before any model call is paid for."""
        binary = config.PI_BIN
        found = shutil.which(binary) or (binary if Path(binary).is_file() else "")
        if not found:
            raise RuntimeError(
                f"pi CLI not found ({binary!r}); install pi or set HARNESS2_PI_BIN"
            )
        try:
            r = subprocess.run(
                [found, "--version"], capture_output=True, text=True, timeout=30
            )
        except (OSError, subprocess.SubprocessError) as exc:
            raise RuntimeError(f"pi CLI at {found} could not be run: {exc}") from exc
        if r.returncode != 0:
            raise RuntimeError(
                f"pi --version failed (rc={r.returncode}): {(r.stderr or r.stdout).strip()[-300:]}"
            )


_TRUNC_FMT = "…(+{n} chars — render truncation)"


def _clip(s, n: int) -> str:
    s = "" if s is None else str(s)
    s = s.replace("\x00", "")
    if n <= 0 or len(s) <= n:
        return s
    return s[:n] + _TRUNC_FMT.format(n=len(s) - n)


def _content_text(content) -> str:
    """Text of a pi message/tool-result content payload (str or list of content blocks)."""
    if content is None:
        return ""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for block in content:
            if isinstance(block, str):
                parts.append(block)
            elif isinstance(block, dict) and block.get("type") == "text":
                t = block.get("text")
                if isinstance(t, str):
                    parts.append(t)
        return "\n".join(p for p in parts if p)
    return ""


def _thinking_text(content) -> str:
    if not isinstance(content, list):
        return ""
    return "\n".join(
        b.get("thinking") or b.get("text") or ""
        for b in content
        if isinstance(b, dict) and b.get("type") == "thinking"
    )


def parse_events(path: Path) -> list[dict]:
    """Read the `pi --mode json` JSONL stream (junk tolerated), in stream order."""
    try:
        raw = Path(path).read_text(encoding="utf-8", errors="replace")
    except OSError as e:
        return [{"type": "_read_error", "message": str(e)}]
    events: list[dict] = []
    for ln in raw.replace("\x00", "").splitlines():
        ln = ln.strip()
        if not ln.startswith("{"):
            continue
        try:
            ev = json.loads(ln)
        except json.JSONDecodeError:
            continue
        if isinstance(ev, dict):
            events.append(ev)
    return events


def render_events(path: Path, *, obs_trunc: int, max_chars: int, args_trunc: int = 400) -> str:
    """Render a `pi --mode json` stream into the shared [ACTION]/[OBSERVATION] grammar.

    `obs_trunc` and `max_chars` come from the cell's BenchSpec; tool input is clipped at
    `args_trunc`, the pi-substrate default.
    """
    lines: list[str] = []

    def emit(line: str) -> None:
        if not lines or lines[-1] != line:
            lines.append(line)

    for ev in parse_events(Path(path)):
        et = ev.get("type", "")

        if et == "_read_error":
            return f"(failed to read trajectory: {ev.get('message')})"

        if et == "message_end":
            msg = ev.get("message")
            if not isinstance(msg, dict):
                continue
            role = msg.get("role", "")
            if role == "user":
                txt = _content_text(msg.get("content"))
                if txt.strip():
                    emit(f"[USER] {_clip(txt, obs_trunc)}")
            elif role == "assistant":
                if msg.get("stopReason") == "error":
                    err = msg.get("errorMessage") or _content_text(msg.get("content")) or "error"
                    emit(f"[ERROR] {_clip(err, 1000)}")
                    continue
                think = _thinking_text(msg.get("content"))
                if think.strip():
                    emit(f"[REASONING] {_clip(think, obs_trunc)}")
                txt = _content_text(msg.get("content"))
                if txt.strip():
                    emit(f"[ASSISTANT] {_clip(txt, obs_trunc)}")
            # toolResult messages are rendered from tool_execution_end, not duplicated here.
            continue

        if et == "tool_execution_start":
            name = ev.get("toolName") or "tool"
            args = ev.get("args")
            if isinstance(args, dict) and name == "bash" and isinstance(args.get("command"), str):
                arg_txt = args["command"]
            else:
                try:
                    arg_txt = json.dumps(args, ensure_ascii=False, separators=(",", ":"))
                except (TypeError, ValueError):
                    arg_txt = str(args)
            emit(f"[ACTION] {name}: {_clip(arg_txt, args_trunc)}")
            continue

        if et == "tool_execution_end":
            name = ev.get("toolName") or "tool"
            result = ev.get("result")
            failed = bool(ev.get("isError"))
            if isinstance(result, dict):
                obs = _content_text(result.get("content"))
                if not obs:
                    sc = result.get("structuredContent")
                    if isinstance(sc, dict) and isinstance(sc.get("output"), str):
                        obs = sc["output"]
                    elif sc is not None:
                        obs = json.dumps(sc, ensure_ascii=False)
                code = None
                sc = result.get("structuredContent")
                if isinstance(sc, dict):
                    code = sc.get("exit_code")
            else:
                obs = _content_text(result) or str(result or "")
                code = None
            suffix = ""
            if code not in (None, 0):
                failed = True
                suffix = f" | exit_code={code}"
            emit(f"[OBSERVATION{' ERROR' if failed else ''}] {_clip(obs, obs_trunc)}{suffix}")
            continue

        if et in ("auto_retry_start", "summarization_retry_scheduled"):
            emit(
                f"[HARNESS] retry {ev.get('attempt')}/{ev.get('maxAttempts')} "
                f"after: {_clip(ev.get('errorMessage'), 300)}"
            )
            continue

        if et == "compaction_end":
            if ev.get("aborted"):
                emit("[HARNESS] compaction aborted")
            elif ev.get("errorMessage"):
                emit(f"[ERROR] compaction failed: {_clip(ev.get('errorMessage'), 500)}")
            else:
                emit("[HARNESS] compaction completed")
            continue

        if et == "agent_end" and ev.get("error"):
            emit(f"[ERROR] {_clip(ev.get('error'), 1000)}")
            continue

        if et == "agent_settled" and ev.get("aborted"):
            emit("[HARNESS] run aborted")
            continue

        if et == "error" or ev.get("error") is not None:
            e = ev.get("error")
            if isinstance(e, dict):
                data = e.get("data") if isinstance(e.get("data"), dict) else {}
                msg = data.get("message") or e.get("message") or e.get("name") or json.dumps(e)
            elif isinstance(e, str):
                msg = e
            else:
                msg = ev.get("message") or json.dumps(ev)[:300]
            emit(f"[ERROR] {_clip(msg, 1000)}")
            continue

    rendered = "\n".join(lines).strip()
    if not rendered:
        return "(no parseable events in trajectory)"
    if len(rendered) > max_chars:
        dropped = len(rendered) - max_chars
        rendered = rendered[:max_chars] + "\n" + _TRUNC_FMT.format(n=dropped)
    return rendered


def final_message(path: Path) -> str:
    """Last non-empty assistant text in the stream: the deliverable summary."""
    last = ""
    for ev in parse_events(Path(path)):
        if ev.get("type") != "message_end":
            continue
        msg = ev.get("message")
        if isinstance(msg, dict) and msg.get("role") == "assistant":
            txt = _content_text(msg.get("content"))
            if txt.strip():
                last = txt
    return last


def cost_usd(path: Path) -> float:
    """Sum provider-reported usage cost over assistant messages (message_end only)."""
    total = 0.0
    for ev in parse_events(Path(path)):
        if ev.get("type") != "message_end":
            continue
        msg = ev.get("message")
        if not isinstance(msg, dict) or msg.get("role") != "assistant":
            continue
        usage = msg.get("usage")
        if isinstance(usage, dict):
            cost = usage.get("cost")
            if isinstance(cost, dict) and isinstance(cost.get("total"), (int, float)):
                total += float(cost["total"])
    return round(total, 6)


def is_error_stream(path: Path) -> bool:
    """True when the last assistant message ended in an error (dead chain, not a zero)."""
    events = [e for e in parse_events(Path(path)) if e.get("type") != "_read_error"]
    for ev in reversed(events):
        if ev.get("type") == "message_end":
            msg = ev.get("message")
            if isinstance(msg, dict) and msg.get("role") == "assistant":
                return msg.get("stopReason") == "error"
    return False


__all__ = [
    "PI_SURFACE",
    "PiSubstrate",
    "parse_events",
    "render_events",
    "final_message",
    "cost_usd",
    "is_error_stream",
]
