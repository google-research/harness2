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

"""LAB run outputs: fingerprints, trajectory and deliverable text."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

from .. import config
from ..core import runmark as RM
from ..substrate.codex import CodexSubstrate
from ..substrate.opencode import OpencodeSubstrate
from .lab_env import (
    _lab_env,
)
from .lab_scripts import (
    _EXTRACT_SRC,
)


class DeliverablesMixin:
    """Run-output methods of LabAdapter."""

    substrate: OpencodeSubstrate | CodexSubstrate
    _deliverables: dict[str, dict[str, str]]

    def _output_fingerprint(self, run_dir: Path) -> str | None:
        return RM.fingerprint(Path(run_dir) / "output") if self.delivered(run_dir) else None

    def artifacts_intact(self, run_dir: Path) -> bool:
        marker = RM.read_mark(run_dir) or {}
        return (
            (run_dir / "metrics.json").is_file()
            and "output_fingerprint" in marker
            and marker["output_fingerprint"] == self._output_fingerprint(run_dir)
        )

    def delivered(self, run_dir: Path) -> bool:
        output_dir = Path(run_dir) / "output"
        return any(path.is_file() for path in output_dir.rglob("*"))

    def trajectory(self, run_dir: Path, *, obs_trunc: int) -> str:
        """The substrate's ONE renderer over the raw session stream, effectively uncapped."""
        name = "opencode_session.jsonl" if self.substrate.name == "oc" else "codex_session.jsonl"
        stream = Path(run_dir) / name
        if not stream.is_file():
            return f"(no trajectory recorded for {Path(run_dir).name})"
        return self.substrate.read_trajectory(stream, obs_trunc=obs_trunc, max_chars=10**9)

    def deliverable_files(self, run_dir: Path) -> dict[str, str]:
        """filename -> extracted text via the JUDGE's own reader, in a subprocess inside
        the upstream repo (cached per run dir). An extraction failure RAISES."""
        key = str(Path(run_dir).resolve())
        if key in self._deliverables:
            return dict(self._deliverables[key])
        try:
            r = subprocess.run(
                [
                    str(config.LAB_PYTHON),
                    "-c",
                    _EXTRACT_SRC,
                    str(Path(run_dir) / "output"),
                    str(config.LAB_DELIV_CAP),
                ],
                cwd=config.lab_repo(),
                env=_lab_env(),
                capture_output=True,
                text=True,
                timeout=600,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise RuntimeError(f"deliverable extraction failed for {run_dir}: {exc}") from exc
        if r.returncode != 0:
            raise RuntimeError(
                f"deliverable extraction failed for {run_dir} "
                f"(rc={r.returncode}): {r.stderr.strip()[-500:]}"
            )
        files = json.loads(r.stdout)
        self._deliverables[key] = files
        return dict(files)

    def deliverable_text(self, run_dir: Path) -> str:
        """The CONTENTS, not the file names."""
        files = self.deliverable_files(run_dir)
        if not files:
            return "(this run produced NO deliverables)"
        return "\n\n".join(
            f"----- FILE: {name} -----\n{text.strip() or '(empty file)'}"
            for name, text in files.items()
        )

    def deliverable_images(self, run_dir: Path) -> list[Path]:
        exts = {".png", ".jpg", ".jpeg", ".gif", ".webp"}
        for sub in ("output", "workspace/output"):
            d = Path(run_dir) / sub
            if d.is_dir():
                return [
                    p for p in sorted(d.rglob("*")) if p.is_file() and p.suffix.lower() in exts
                ][:8]
        return []
