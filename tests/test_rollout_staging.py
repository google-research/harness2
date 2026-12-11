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

from harness2.core import recursion, tree
from harness2.core.ledger import Ledger
from harness2.demo import DemoAdapter


class RolloutStagingTests(unittest.TestCase):
    def test_staging_error_does_not_discard_the_other_rollout(self):
        for width in (1, 2):
            with self.subTest(width=width), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                adapter = DemoAdapter(root)
                harness = tree.read_tree(adapter.substrate.surface(), adapter.base_harness())
                work = root / "mode"
                blocked = work / "harnesses" / "inv1"
                blocked.parent.mkdir(parents=True)
                blocked.write_text("stale file where a harness directory belongs", encoding="utf-8")
                ledger = Ledger(mode="agg", task_id="ledger-1", k=1)

                rollouts = recursion._roll_many(
                    adapter,
                    ledger,
                    "ledger-1",
                    [("inv1", harness), ("dom1", harness)],
                    lambda label: f"batch-{label}",
                    work,
                    width=width,
                )

                self.assertFalse(rollouts["inv1"].ok)
                self.assertFalse(rollouts["inv1"].delivered)
                self.assertEqual(rollouts["inv1"].run_id, "batch-inv1")
                self.assertIn("FileExistsError", rollouts["inv1"].error)
                self.assertTrue(rollouts["dom1"].ok)
                self.assertTrue(rollouts["dom1"].delivered)
                self.assertEqual(rollouts["dom1"].run_id, "batch-dom1")
                self.assertEqual(adapter.execution_count, 1)
                self.assertEqual(ledger.labels("rollout"), ["inv1", "dom1"])
