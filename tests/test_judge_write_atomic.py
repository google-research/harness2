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

"""core.judge.write replaces judged.json atomically; a failed write keeps the old cache."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from harness2.core import judge


def _row(task_id: str, passed: int | None, criteria: int | None = 2) -> judge.Scored:
    return judge.Scored(
        task_id=task_id,
        mode="agg",
        k=1,
        label="agg1",
        run_id="run-1",
        chosen_is_base=False,
        selected_at="2026-01-01T00:00:00",
        n_passed=passed,
        n_criteria=criteria,
    )


class JudgeWriteAtomicTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.path = Path(self._tmp.name) / "judged.json"
        judge.write([_row("task-1", 1)], self.path)
        self.old_bytes = self.path.read_bytes()

    def _assert_old_cache_intact(self):
        self.assertEqual(self.path.read_bytes(), self.old_bytes)
        rows = json.loads(self.path.read_text(encoding="utf-8"))
        self.assertEqual([row["task_id"] for row in rows], ["task-1"])
        self.assertEqual(rows[0]["n_passed"], 1)
        self.assertEqual(rows[0]["n_criteria"], 2)
        self.assertTrue(rows[0]["graded"])
        # The temp file is created next to the target and removed on failure.
        self.assertEqual(
            sorted(p.name for p in self.path.parent.iterdir()), ["judged.json"]
        )

    def test_failure_during_flush_or_fsync_keeps_previous_cache(self):
        with patch("harness2.core.judge.os.fsync", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                judge.write([_row("task-1", 0)], self.path)
        self._assert_old_cache_intact()

    def test_failure_at_replace_keeps_previous_cache(self):
        with patch("harness2.core.judge.os.replace", side_effect=OSError("busy")):
            with self.assertRaises(OSError):
                judge.write([_row("task-1", 0)], self.path)
        self._assert_old_cache_intact()

    def test_successful_write_replaces_cache_without_leftover_temp(self):
        result = judge.write([_row("task-2", 2)], self.path)
        self.assertEqual(result, self.path)
        rows = json.loads(self.path.read_text(encoding="utf-8"))
        self.assertEqual([row["task_id"] for row in rows], ["task-2"])
        self.assertEqual(rows[0]["n_passed"], 2)
        self.assertEqual(
            sorted(p.name for p in self.path.parent.iterdir()), ["judged.json"]
        )

    def test_write_to_a_new_path_creates_parent_and_readable_json(self):
        path = Path(self._tmp.name) / "nested" / "judged.json"
        judge.write([_row("task-3", 0)], path)
        rows = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(rows[0]["task_id"], "task-3")


if __name__ == "__main__":
    unittest.main()
