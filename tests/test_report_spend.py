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

from harness2.cli import _common, report
from harness2.core.judge import Scored, write


class ReportSpendTests(unittest.TestCase):
    def test_total_rounds_after_summing_the_reported_scales(self):
        adapter = _common.make_adapter("lab", None, "oc")
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            for k, usd in ((1, 0.004), (2, 0.004), (3, 9.0)):
                namespace = root / _common.summary_namespace(adapter, k, seed=None)
                task = namespace / "sample"
                task.mkdir(parents=True)
                write([Scored("sample", "agg", k, "agg1", "fixture", False)],
                      namespace / "judged.json")
                (task / "summary.json").write_text(
                    json.dumps({"modes": {"agg": {"stages": [{"usd": usd}]}}}),
                    encoding="utf-8",
                )

            with patch.object(_common, "runs_root_for", return_value=root):
                output = io.StringIO()
                with redirect_stdout(output):
                    report.main(["--bench", "lab", "--mode", "parallel", "--k", "1,2"])
                self.assertIn("spend across reported modes: $0.01", output.getvalue())

                output = io.StringIO()
                with redirect_stdout(output):
                    report.main(["--bench", "lab", "--mode", "parallel", "--k", "1"])
                self.assertNotIn("spend across reported modes", output.getvalue())
