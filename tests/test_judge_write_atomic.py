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

"""Publishing the judged rows: what survives a write that does not finish.

The measurement here is the file left on disk, not the value `write()` returns.
"""

from __future__ import annotations

import json
import pathlib
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from harness2.core import judge
from harness2.core.judge import Scored


def scored(**overrides) -> Scored:
    fields = dict(
        task_id="contracts/task-1",
        mode="agg",
        k=1,
        label="agg1",
        run_id="run-1",
        chosen_is_base=False,
        n_passed=1,
        n_criteria=2,
    )
    fields.update(overrides)
    return Scored(**fields)


class JudgeWriteAtomicTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.dest = self.root / "runs/lab/agg1/judged.json"

    def seed(self, text: str) -> str:
        self.dest.parent.mkdir(parents=True, exist_ok=True)
        self.dest.write_text(text, encoding="utf-8")
        return text

    def test_failed_publish_keeps_the_previous_result_file(self):
        previous = self.seed(json.dumps([{"task_id": "previous", "graded": True}], indent=2))
        real_write_text = pathlib.Path.write_text

        def truncate_then_fail(path, data, *args, **kwargs):
            # A write that stops partway: some bytes land, then the device reports failure.
            real_write_text(path, data[: max(1, len(data) // 2)], *args, **kwargs)
            raise OSError(28, "No space left on device")

        with mock.patch.object(pathlib.Path, "write_text", truncate_then_fail):
            with self.assertRaises(OSError):
                judge.write([scored(), scored(task_id="contracts/task-2")], self.dest)

        self.assertEqual(self.dest.read_text(encoding="utf-8"), previous)
        self.assertEqual(json.loads(self.dest.read_text(encoding="utf-8"))[0]["task_id"], "previous")
        # And it takes its staging file with it: the directory holds the previous result
        # and nothing else, so a failed publish leaves no half-written sibling behind.
        self.assertEqual(sorted(p.name for p in self.dest.parent.glob("*.tmp")), [])

    def test_successful_write_replaces_the_previous_contents(self):
        self.seed('[{"task_id": "previous"}]')

        judge.write([scored(task_id="contracts/task-9")], self.dest)

        rows = json.loads(self.dest.read_text(encoding="utf-8"))
        self.assertEqual([r["task_id"] for r in rows], ["contracts/task-9"])
        self.assertEqual(rows[0]["frac"], 0.5)
        self.assertTrue(rows[0]["graded"])
        self.assertEqual(
            sorted(p.name for p in self.dest.parent.iterdir()), ["judged.json"]
        )

    def test_first_write_creates_the_missing_parent(self):
        self.assertFalse(self.dest.parent.exists())

        judge.write([scored()], self.dest)

        self.assertTrue(self.dest.is_file())
        self.assertEqual(len(json.loads(self.dest.read_text(encoding="utf-8"))), 1)


if __name__ == "__main__":
    unittest.main()
