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

"""The evidence tree retains trajectories and sibling deliverables on extraction failure."""

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from harness2 import config
from harness2.benchmarks.lab import LabAdapter
from harness2.core import context
from harness2.core.spec import RunView

_READER = """\
import sys
from pathlib import Path

if Path(sys.argv[1]).parent.name == "base1":
    raise ImportError("offline LAB extractor failure")

def _read_file_as_text(path):
    return path.read_text(encoding="utf-8")
"""


class RolloutEvidenceTests(unittest.TestCase):
    def test_lab_per_file_extraction_failure_preserves_other_evidence(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            reader = root / "evaluation" / "scoring.py"
            reader.parent.mkdir()
            reader.write_text(_READER, encoding="utf-8")
            task = root / "tasks" / "domain" / "task" / "task.json"
            task.parent.mkdir(parents=True)
            task.write_text('{"instructions": "Write the test report."}', encoding="utf-8")
            rollouts = []
            for label in ("base1", "base2"):
                run_dir = root / label
                (run_dir / "output").mkdir(parents=True)
                (run_dir / "output" / "result.txt").write_text(f"report for {label}")
                (run_dir / "codex_session.jsonl").write_text(
                    json.dumps(
                        {
                            "type": "item.completed",
                            "item": {"type": "agent_message", "text": f"reasoning for {label}"},
                        }
                    )
                    + "\n"
                )
                rollouts.append(RunView(label, label, run_dir, ok=True, delivered=True))

            dest = root / "context"
            with (
                patch.object(config, "lab_repo", return_value=root),
                patch.object(config, "LAB_PYTHON", Path(sys.executable)),
            ):
                result = context.build(dest, LabAdapter(substrate="cx"), "domain/task", rollouts)

            self.assertEqual(result.rollouts, ["base1", "base2"])
            self.assertEqual(result.failed, [])
            self.assertIn(
                "offline LAB extractor failure",
                (dest / "deliverables" / "base1.md").read_text(),
            )
            self.assertEqual(
                (dest / "deliverables" / "base2" / "result.txt").read_text(), "report for base2"
            )
            for label in result.rollouts:
                self.assertIn(
                    f"reasoning for {label}", (dest / "rollouts" / f"{label}.md").read_text()
                )
