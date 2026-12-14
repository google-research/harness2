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

"""WorkBuddy-Bench harness-tree validation and executor preflight."""

from __future__ import annotations

import shutil
import tempfile
from pathlib import Path

from .. import config
from ..core import tree as HT
from ..substrate import opencode as OC
from ..substrate.codex import CodexSubstrate
from ..substrate.opencode import OPENCODE_SURFACE, OpencodeSubstrate
from .wb_jobs import (
    _harness_cx,
    _harness_oc,
)


class ChecksMixin:
    """Validation methods of WbAdapter."""

    substrate: OpencodeSubstrate | CodexSubstrate

    def validate_tree(self, tree: dict[str, str]) -> None:
        """oc: check the Jinja invariant on the COMPOSED template, so a brace in a skill's
        `description:` is a rejected proposal rather than a dead trial. cx: nothing."""
        if self.substrate.name != "oc":
            return
        with tempfile.TemporaryDirectory() as td:
            staged = HT.write_tree(OPENCODE_SURFACE, tree, Path(td) / "h")
            OC.assert_jinja_safe(OC.compose_prompt(staged))

    def preflight(self) -> None:
        """Check the benchmark checkout and executor before starting containers."""
        if shutil.which("uv") is None:
            raise RuntimeError(
                "`uv` is not on PATH; WB batches run as `uv run ./scripts/run.sh` inside "
                "the benchmark repo (see docs/BENCHMARKS.md)"
            )
        repo = config.wb_repo()
        if not (repo / "scripts" / "run.sh").is_file():
            raise RuntimeError(
                f"the WorkBuddy-Bench checkout at {repo} has no scripts/run.sh — run "
                f"scripts/setup_benchmark.py wb"
            )
        slugs = (
            [_harness_oc(fork=False), _harness_oc(fork=True)]
            if self.substrate.name == "oc"
            else [_harness_cx()]
        )
        for slug in slugs:
            family, _, ver = slug.partition("/")
            entry = repo / "configs" / "harnesses" / family / "versions" / f"{ver}.yaml"
            if not entry.is_file():
                raise RuntimeError(
                    f"harness entry {slug!r} is missing at {entry} — the harness configs "
                    f"ship as third_party/wb_runner/configs/harnesses/; run "
                    f"python scripts/setup_benchmark.py wb"
                )
        if self.substrate.name == "cx":
            self.substrate.preflight(require_dist=True, require_bridge=True)
        else:
            self.substrate.preflight()
