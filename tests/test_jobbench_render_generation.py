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

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from harness2 import config
from harness2.benchmarks.jobbench import JobBenchAdapter
from harness2.core import runmark


class JobBenchRenderingGenerationTests(unittest.TestCase):
    def test_reroll_reloads_rendering_cached_by_another_reader(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            adapter = JobBenchAdapter(store_root=root / "store")
            task_id, label = "accounting/task1", "reference"
            output = adapter._out_dir(task_id, label)
            marker = adapter._traj_dir(task_id, label)
            output.mkdir(parents=True)
            deliverable = output / "answer.txt"
            with (
                patch.object(config, "jb_repo", return_value=root / "absent-dataset"),
                patch.object(adapter, "_raw_extract", wraps=adapter._raw_extract) as extract,
            ):
                deliverable.write_text("original answer", encoding="utf-8")
                with patch.object(runmark.time, "time", return_value=10):
                    runmark.mark_complete(marker, run_id=label)
                self.assertIn("original answer", adapter.deliverable_text(output))
                self.assertEqual(
                    adapter.deliverable_files(output), {"answer.txt": "original answer"}
                )
                self.assertEqual(extract.call_count, 1)

                deliverable.write_text("replacement answer", encoding="utf-8")
                with patch.object(runmark.time, "time", return_value=20):
                    runmark.mark_complete(marker, run_id=label)

                self.assertEqual(
                    adapter.deliverable_files(output), {"answer.txt": "replacement answer"}
                )
                self.assertIn("replacement answer", adapter.deliverable_text(output))
                self.assertEqual(extract.call_count, 2)
