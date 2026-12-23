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

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from harness2.cli import judge


class JudgedIdentity(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "judged.json"
        self.row = dict(task_id="t", mode="agg", k=1, label="agg1", run_id="r",
                        chosen_is_base=False)

    def test_invalid_container_or_row_has_file_context(self):
        for data in ({}, [None], [{}], [dict(self.row, k=True)], [dict(self.row, task_id=[])]):
            self.path.write_text(json.dumps(data))
            with self.assertRaisesRegex(ValueError, "judged.json"):
                judge._load_rows(self.path)

    def test_legacy_key_cannot_double_count_a_task(self):
        legacy = self.row.copy()
        legacy["arm"] = legacy.pop("mode")
        self.path.write_text(json.dumps([legacy, self.row]))
        with self.assertRaisesRegex(ValueError, "row 2: duplicate"):
            judge._load_rows(self.path)

    def test_dual_keys_must_agree(self):
        self.path.write_text(json.dumps([dict(self.row, arm="agg", frac=1, graded=True)]))
        self.assertFalse(judge._load_rows(self.path)[0].graded)
        self.path.write_text(json.dumps([dict(self.row, arm="seq")]))
        with self.assertRaisesRegex(ValueError, "conflicting"):
            judge._load_rows(self.path)

    def test_invalid_cache_fails_before_scoring(self):
        self.path.write_bytes(b"[\xff")
        with (
            patch.object(judge.config, "validate_models"),
            patch.object(judge.C, "make_adapter"),
            patch.object(judge.C, "runs_root_for", return_value=self.path.parent),
            patch.object(judge.C, "summary_namespace", return_value="."),
            patch.object(judge, "collect_selections", return_value=[self.row]),
            patch.object(judge.J, "judge_selections") as score,
            self.assertRaisesRegex(ValueError, "judged.json"),
        ):
            judge.main(["--bench", "jb"])
        score.assert_not_called()
