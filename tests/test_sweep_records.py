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

import contextlib
import io
import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

from harness2.cli import run_sweep
from harness2.demo import DemoAdapter, DemoProposer


class SweepRecordTests(unittest.TestCase):
    def test_same_second_runs_keep_both_sweep_records(self):
        with tempfile.TemporaryDirectory() as temp:
            adapter = DemoAdapter(Path(temp))
            instant = datetime(2026, 12, 13, 9, 0, tzinfo=timezone.utc)
            args = ["--bench", "jb", "--substrate", "oc", "--k", "1", "--max-tasks", "1"]
            with (
                patch.object(run_sweep.C, "make_adapter", return_value=adapter),
                patch("harness2.preflight.require_ready"),
                patch.object(run_sweep, "Proposer", DemoProposer),
                patch.object(run_sweep, "datetime") as clock,
                contextlib.redirect_stdout(io.StringIO()) as stdout,
            ):
                clock.now.return_value = instant
                for mode in ("parallel", "sequential"):
                    self.assertEqual(run_sweep.main([*args, "--modes", mode]), 0)

            reports = sorted((run_sweep.C.runs_root_for(adapter) / "_sweeps").glob("*.json"))
            self.assertEqual(len(reports), 2, "same-second sweep record overwritten")
            records = [json.loads(path.read_text(encoding="utf-8")) for path in reports]
            self.assertEqual({tuple(record["modes"]) for record in records}, {("agg",), ("seq",)})
            for path, record in zip(reports, records):
                self.assertIn(f"record: {path}", stdout.getvalue())
                self.assertEqual(record["domains"][0]["done"], 1)
