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
"""WorkBuddy cached trial ranking."""

import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from harness2.benchmarks.workbuddy import WbAdapter


class WorkBuddyCacheTest(unittest.TestCase):
    def test_truncated_utf8_score_ranks_after_graded_trial(self):
        adapter = WbAdapter()
        with TemporaryDirectory() as root:
            graded = Path(root) / "task__a"
            torn = Path(root) / "task__b"
            for trial in (graded, torn):
                (trial / "verifier").mkdir(parents=True)
            (graded / "verifier/score.json").write_bytes(b'{"reward": 0.75}')
            (torn / "verifier/score.json").write_bytes(b'{"reward": 0.5, "reason": "r\xc3')
            os.utime(graded, (100, 100))
            os.utime(torn, (200, 200))

            with (
                patch.object(adapter, "_label", return_value="batch"),
                patch.object(adapter, "_trials", return_value=[torn, graded]),
                patch.object(adapter, "_reusable", return_value=True),
            ):
                trials = adapter.execute_many("task", None, ["run1", "run2"])

            self.assertEqual(trials, [graded, torn])
            self.assertIsNone(adapter.score(torn, "task"))
