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

"""LAB harness-tree and tool-gate validation."""

from __future__ import annotations

import json
import subprocess
import tempfile
from pathlib import Path

from .. import config
from ..core import tree as HT
from ..substrate.codex import CODEX_SURFACE, CodexSubstrate
from ..substrate.opencode import OPENCODE_SURFACE, OpencodeSubstrate
from .lab_env import (
    _json_or_none,
    _lab_env,
)
from .lab_scripts import (
    _RENDER_CHECK_SRC,
)


class ValidationMixin:
    """Validation methods of LabAdapter."""

    substrate: OpencodeSubstrate | CodexSubstrate
    skill_mode: str

    def validate_tree(self, tree: dict[str, str]) -> None:
        """LAB environment invariants: deliverables go to output/, binary documents are read
        via scripts/read_doc.py. oc checks the RENDERED prompt, cx the AGENTS.md body."""
        if self.substrate.name == "oc":
            self._validate_oc(tree)
        else:
            self._validate_cx(tree)

    def _validate_oc(self, tree: dict[str, str]) -> None:
        with tempfile.TemporaryDirectory() as td:
            d = HT.write_tree(OPENCODE_SURFACE, tree, Path(td) / "h", stubs=False)
            try:
                r = subprocess.run(
                    [str(config.LAB_PYTHON), "-c", _RENDER_CHECK_SRC, str(d), self.skill_mode],
                    cwd=config.lab_repo(),
                    env=_lab_env(),
                    capture_output=True,
                    text=True,
                    timeout=300,
                )
                got = json.loads(r.stdout)
            except (OSError, subprocess.TimeoutExpired, json.JSONDecodeError) as exc:
                raise ValueError(f"harness does not render: {exc}") from exc
        if got.get("error"):
            raise ValueError(f"harness does not render: {got['error']}")
        errs = []
        if "output/" in got.get("missing", []):
            errs.append(
                "the rendered prompt must say deliverables go to `output/<filename>` "
                "explicitly -- relative write/edit paths are NOT auto-routed and "
                "anything outside output/ is invisible to grading"
            )
        if "read_doc.py" in got.get("missing", []):
            errs.append(
                "the rendered prompt must say .docx/.pdf/.pptx/.xlsx are readable only "
                "via `python3 scripts/read_doc.py <path>` -- the `read` tool cannot "
                "parse them and the agent will silently 'read' binary noise"
            )
        if errs:
            raise ValueError(" | ".join(errs))

    def _validate_cx(self, tree: dict[str, str]) -> None:
        body = HT.always_on_text(CODEX_SURFACE, tree)
        errs = []
        if "output/" not in body:
            errs.append(
                "AGENTS.md must say deliverables go to `output/<filename>` "
                "explicitly -- under codex nothing routes relative paths, and "
                "anything left outside output/ is invisible to grading. Add the "
                "output/ rule back to AGENTS.md."
            )
        if "read_doc.py" not in body:
            errs.append(
                "AGENTS.md must say .docx/.pdf/.pptx/.xlsx are readable only via "
                "`python3 scripts/read_doc.py <path>` -- shell reads of binary "
                "documents return noise, silently. Add the read_doc.py rule back "
                "to AGENTS.md."
            )
        if errs:
            raise ValueError(" | ".join(errs))

    def _tool_gate_problems(self, run_dir: Path) -> list[str]:
        """Disagreement between the emitted permission and tools allowlists; no config file
        is not a conflict."""
        cfg = Path(run_dir) / "workspace" / "opencode.json"
        if not cfg.is_file():
            return []
        c = _json_or_none(cfg)
        if c is None:
            return []
        perm = c.get("permission") or {}
        tools = c.get("tools") or {}
        problems = []
        for name, enabled in tools.items():
            want = "allow" if enabled else "deny"
            if perm.get(name) != want:
                problems.append(
                    f"tool gate conflict for {name!r}: tools={enabled!r}, "
                    f"permission={perm.get(name)!r}; expected {want!r}"
                )
        return problems

    def _check_tool_gate(self, run_dir: Path) -> None:
        if problems := self._tool_gate_problems(run_dir):
            raise RuntimeError(" | ".join(problems))
