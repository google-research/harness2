# Copyright 2026 Google LLC
# SPDX-License-Identifier: Apache-2.0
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

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from harness2.benchmarks import jobbench
from harness2.core import context
from harness2.core.spec import RunView


class ContextDeliverableTests(unittest.TestCase):
    def test_preserves_text_when_rendered_names_collide(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            task_id = "accounting/task1"
            task = root / "dataset/main" / task_id / "task_folder"
            task.mkdir(parents=True)
            (task / "TASK_INSTRUCTIONS.txt").write_text("Write the two reports.")
            adapter = jobbench.JobBenchAdapter(store_root=root / "runs")
            run = adapter.store / task_id / "model_output/base1"
            cases = {
                "daily/report.txt": "nested report",
                "daily__report.txt": "top-level report",
                "daily__report-2.txt": "another report",
                "notes": "extensionless notes",
                "notes.txt": "plain-text notes",
            }
            for name, body in cases.items():
                artifact = run / name
                artifact.parent.mkdir(parents=True, exist_ok=True)
                artifact.write_text(body)

            rollout = RunView("base1", "run-1", run, ok=True, delivered=True)
            dest = root / "context"
            with (
                patch.object(jobbench.config, "jb_repo", return_value=root),
                patch.object(adapter, "_extract", wraps=adapter._raw_extract),
            ):
                context.build(dest, adapter, task_id, [rollout])

            output = dest / "deliverables/base1"
            rendered = {path.name: path.read_text() for path in output.glob("*.txt")}
            self.assertCountEqual(rendered.values(), cases.values())
            self.assertEqual(rendered["daily__report-2.txt"], "another report")
            index = (output / "INDEX.md").read_text()
            for name in ("daily__report-3.txt", "notes-2.txt"):
                self.assertIn(f"`{name}`", index)
