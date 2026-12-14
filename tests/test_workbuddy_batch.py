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

"""WorkBuddy must only mark the trials produced by the returning batch."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from harness2.benchmarks import workbuddy as wb


class WorkBuddyBatchTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.jobs = root / "configs" / "jobs"
        self.jobs.mkdir(parents=True)
        self.enterContext(patch.object(wb.config, "wb_repo", return_value=root))
        self.enterContext(patch.object(wb.config, "RUNS", root / "runs"))
        self.enterContext(patch.object(wb, "resolve_task", side_effect=lambda name, _: name))
        self.adapter = wb.WbAdapter("code", substrate="oc")
        self.run_id = "wb-code-oc-sweep/task/base1"

    def trial(self, run, suffix="Ab12345"):
        trial = run / f"task__{suffix}"
        (trial / "verifier").mkdir(parents=True)
        (trial / "verifier" / "score.json").write_text('{"reward": 0.75}')
        return trial

    def test_failed_batch_does_not_adopt_a_concurrent_trial(self):
        label = self.adapter._label(self.run_id)
        root = self.adapter._label_dir(label)
        other = root / "2026-01-02__03-04-05" / "task__Ab12345"

        def wait(*, timeout):
            # A different launcher writes its score before this empty batch returns.
            self.trial(other.parent)
            return "", "failed"

        proc = Mock(returncode=1, communicate=wait)
        with patch.object(wb.subprocess, "Popen", return_value=proc):
            with self.assertRaisesRegex(RuntimeError, "no finished trial"):
                self.adapter.execute("task", None, self.run_id)
        self.assertIsNone(wb.RM.read_mark(other))
        self.assertEqual(list(self.jobs.iterdir()), [])

    def test_resume_combines_legacy_and_new_runs_without_moving_trials(self):
        ids = [self.run_id, "wb-code-oc-sweep/task/base2"]
        root = self.adapter._label_dir(self.adapter._label(ids[0], 2))
        stamp = "2026-01-02__03-04-05"
        old = self.trial(root / stamp)
        wb.RM.mark_complete(
            old, run_id=ids[0], harness_dir=None, extra=self.adapter._cell_identity()
        )
        marker = (old / ".adapt_complete").read_bytes()
        fresh = []

        def launch(argv, **kwargs):
            job = (self.jobs / f"{argv[-1]}.yaml").read_text().splitlines()
            self.assertIn("n_attempts: 1", job)
            dest = Path(
                next(line.split(": ", 1)[1] for line in job if line.startswith("jobs_dir:"))
            )
            fresh.append(self.trial(dest / stamp, "New9876"))
            self.trial(dest / ".launches")
            self.trial(dest / "sharded-launch-old")
            return Mock(returncode=1, communicate=Mock(return_value=("", "partial")))

        with patch.object(wb.subprocess, "Popen", side_effect=launch) as popen:
            for _ in range(2):
                result = self.adapter.execute_many("task", None, ids)
                self.assertCountEqual(result, [old, *fresh])
            popen.assert_called_once()
        self.assertCountEqual(self.adapter._trials(self.adapter._label(ids[0], 2), "task"), result)
        self.assertEqual((old / ".adapt_complete").read_bytes(), marker)
        self.assertEqual(list(self.jobs.iterdir()), [])
