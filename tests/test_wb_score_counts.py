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

from harness2.benchmarks.workbuddy import WbAdapter, _trial_graded, score_from_payload


class VerifierCounts(unittest.TestCase):
    def test_impossible_counts_are_ungraded(self):
        for passed, total in [(-1, 2), (3, 2), (1.9, 2), (1, 2.9), (True, 2), (1, True)]:
            with self.subTest(passed=passed, total=total):
                self.assertIsNone(score_from_payload(dict(tests_passed=passed, tests_total=total)))

    def test_scalar_precedence_and_overflow(self):
        for invalid in (False, True, 10**400):
            self.assertEqual(score_from_payload(dict(reward=invalid, overall=0.25)), 0.25)
        self.assertIsNone(score_from_payload(dict(tests_passed=float("inf"), tests_total=3)))
        self.assertEqual(score_from_payload(dict(reward=0, overall=1)), 0)

    def test_valid_numeric_encodings(self):
        for passed, total in [(1, 2), ("1", "2"), (1.0, 2.0)]:
            self.assertEqual(score_from_payload(dict(tests_passed=passed, tests_total=total)), 0.5)

    def test_bad_counts_do_not_promote_a_trial_or_create_a_grade(self):
        with tempfile.TemporaryDirectory() as tmp:
            trial = Path(tmp)
            (trial / "verifier").mkdir()
            score = trial / "verifier" / "score.json"
            score.write_text(json.dumps(dict(tests_passed=3, tests_total=2)))
            self.assertFalse(_trial_graded(trial))
            self.assertIsNone(WbAdapter().score(trial, "task"))
