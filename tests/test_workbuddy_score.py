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

"""Cached WorkBuddy batches preserve healthy trials when a score file is torn."""

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from harness2 import config
from harness2.benchmarks import workbuddy
from harness2.core import runmark
from harness2.core.schedule import Namespace


class WorkBuddyScoreTests(unittest.TestCase):
    def test_batch_ranks_a_score_truncated_mid_character_as_ungraded(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(config, "RUNS", root / "runs"))
        self.enterContext(patch.object(config, "DEPENDENCIES", root / "dependencies"))
        for cached_lookup in (workbuddy.resolve_task, workbuddy._exact_index):
            cached_lookup.cache_clear()
            self.addCleanup(cached_lookup.cache_clear)

        task_id = "sample-ledger"
        task_dir = config.wb_repo() / "datasets/wb-bench-office-v1.0/tasks" / task_id
        task_dir.mkdir(parents=True)
        (task_dir / "task.toml").write_text('[metadata]\ncategory = "accounting"\n', encoding="utf-8")
        (task_dir / "instruction.md").write_text("Reconcile the ledger.\n", encoding="utf-8")

        adapter = workbuddy.WbAdapter("office")
        namespace = Namespace("wb-office", "oc", "agg", 1)
        run_ids = [namespace.run_id(task_id, name) for name in ("base1", "base2")]
        batch = adapter._label_dir(adapter._label(run_ids[0], len(run_ids))) / "batch"
        healthy = batch / f"{task_id}__healthy"
        newer = batch / f"{task_id}__newer"
        for trial in (healthy, newer):
            (trial / "verifier").mkdir(parents=True)
            runmark.mark_complete(
                trial, run_id=run_ids[0], harness_dir=None, extra=adapter._cell_identity()
            )
        os.utime(healthy, (1_700_000_000, 1_700_000_000))
        os.utime(newer, (1_700_000_001, 1_700_000_001))
        (healthy / "verifier/score.json").write_bytes(b'{"reward": 0.75}')
        score = newer / "verifier/score.json"

        score.write_text('{"reward": 0.5, "reason": "résumé"}', encoding="utf-8")
        self.assertEqual(adapter.execute_many(task_id, None, run_ids), [newer, healthy])

        with self.subTest("truncated JSON"):
            score.write_bytes(b'{"reward": 0.5, "reason": "unfinished')
            self.assertEqual(adapter.execute_many(task_id, None, run_ids), [healthy, newer])

        with self.subTest("truncated UTF-8"):
            score.write_bytes(b'{"reward": 0.5, "reason": "r\xc3')
            self.assertEqual(adapter.execute_many(task_id, None, run_ids), [healthy, newer])
