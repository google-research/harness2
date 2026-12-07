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

"""LAB must not publish a completion marker until the runner exits."""

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from harness2 import config
from harness2.benchmarks import lab
from harness2.core import runmark

_RUNNER = """\
import os
import sys
import time
from pathlib import Path

args = sys.argv
root = os.environ.get("ADAPT_LABCX_RESULTS")
if root is None:
    root = args[args.index("--results-root") + 1]
out = Path(root) / args[args.index("--run-id") + 1]
(out / "output").mkdir(parents=True)
(out / "output" / "result.txt").write_text("artifact written before exit")
(out / "metrics.json").write_text('{"finished_cleanly": true}')
"""


class LabRolloutCompletionTests(unittest.TestCase):
    def test_outer_timeout_leaves_metrics_and_output_unmarked(self):
        detach = lab.run_detached

        def shorter_wait(cmd, *, timeout, **kwargs):
            detach(cmd, timeout=min(timeout, 2), **kwargs)

        for substrate, relpath in (
            ("oc", "opencode/run_opencode.py"),
            ("cx", "external/adapt_runs_cx/run_codex_lab.py"),
        ):
            with self.subTest(substrate=substrate), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                runner = root / relpath
                runner.parent.mkdir(parents=True)
                runner.write_text(_RUNNER + "time.sleep(60)\n")
                task = root / "tasks" / "domain" / "task" / "task.json"
                task.parent.mkdir(parents=True)
                task.write_text('{"instructions": "Write the test report."}')
                with (
                    patch.object(config, "lab_repo", return_value=root),
                    patch.object(config, "LAB_PYTHON", Path(sys.executable)),
                    patch.object(config, "RUNS", root / "runs"),
                    patch.object(lab, "_opencode_base_body", return_value="Offline harness."),
                    patch.object(lab, "run_detached", side_effect=shorter_wait) as run_detached,
                ):
                    adapter = lab.LabAdapter(substrate=substrate, timeout=1)
                    run_id = f"lab-{substrate}-agg1/domain__task/base1"
                    out = adapter._run_dir(run_id)
                    with self.assertRaisesRegex(RuntimeError, "LAB runner wall-timeout") as error:
                        adapter.execute("domain/task", None, run_id)
                    self.assertIsInstance(error.exception.__cause__, subprocess.TimeoutExpired)
                    self.assertTrue((out / "metrics.json").is_file())
                    self.assertTrue((out / "output" / "result.txt").is_file())
                    self.assertFalse(runmark.is_complete(out))

                    runner.write_text(_RUNNER)
                    self.assertEqual(adapter.execute("domain/task", None, run_id), out)
                    self.assertTrue(runmark.is_complete(out))
                    self.assertEqual(adapter.execute("domain/task", None, run_id), out)
                    self.assertEqual(run_detached.call_count, 2)
