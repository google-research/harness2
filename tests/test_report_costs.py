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

import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from harness2.cli import report
from harness2.core.judge import Scored


class ReportCosts(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.path = self.root / "task" / "summary.json"
        self.path.parent.mkdir()

    def test_subcent_cells_are_summed_before_display(self):
        rows = [Scored("t", m, 1, "c1", "r", False) for m in ("agg", "seq")]
        self.path.write_text(json.dumps({"selections": {r.mode: {"usd": .004} for r in rows}}))
        with (
            patch.object(report.C, "make_adapter"),
            patch.object(report.C, "runs_root_for", return_value=self.root),
            patch.object(report.C, "summary_namespace", return_value="."),
            patch.object(report, "_load_rows", return_value=rows),
            redirect_stdout(io.StringIO()) as output,
        ):
            report.main(["--bench", "jb", "--modes", "agg,seq"])
        self.assertIn("$0.01", output.getvalue())

    def test_invalid_stage_cost_cannot_poison_total(self):
        for usd in ("NaN", "Infinity", -1, True, "unknown"):
            self.path.write_text(json.dumps({"modes": {"agg": {"stages": [{"usd": usd}]}}}))
            with self.assertRaisesRegex(ValueError, "summary.json: invalid agg spend"):
                report._spend_and_fallbacks(self.root, ("agg",), 1)

    def test_selection_cost_is_validated_only_for_requested_modes(self):
        self.path.write_text(json.dumps({"selections": {"agg": {"usd": -1}, "seq": {"usd": "0.5"}}}))
        _, costs = report._spend_and_fallbacks(self.root, ("seq",), 1)
        self.assertEqual(costs["seq", 1], .5)
        with self.assertRaisesRegex(ValueError, "invalid agg spend"):
            report._spend_and_fallbacks(self.root, ("agg",), 1)
