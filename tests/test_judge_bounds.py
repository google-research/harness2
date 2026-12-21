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

"""Regression tests for numeric and range validation in core.judge.has_grade."""

import json
import math
import sys
import unittest
from decimal import Decimal
from fractions import Fraction

from harness2.core import judge as J
from harness2.core import report as R


class JudgeGradeBoundsTests(unittest.TestCase):
    def test_valid_integer_and_weighted_float_grades_are_accepted(self):
        cases = [
            (0, 1, 0.0),
            (1, 2, 0.5),
            (2, 2, 1.0),
            (0.0, 10.0, 0.0),
            (7.5, 10.0, 0.75),
            (10.0, 10.0, 1.0),
        ]
        for passed, total, expected in cases:
            with self.subTest(passed=passed, total=total):
                self.assertTrue(J.has_grade(passed, total))
                scored = J.Scored(
                    task_id="t1",
                    mode="agg",
                    k=1,
                    label="agg1",
                    run_id="r1",
                    chosen_is_base=False,
                    n_passed=passed,
                    n_criteria=total,
                )
                self.assertTrue(scored.graded)
                self.assertAlmostEqual(scored.frac, expected)

    def test_invalid_types_nonfinite_and_out_of_range_values_are_ungraded(self):
        cases = [
            ("none-passed", None, 2),
            ("none-criteria", 1, None),
            ("bool-both", True, True),
            ("bool-passed", False, 2),
            ("bool-criteria", 1, True),
            ("string-passed", "1", 2),
            ("string-criteria", 1, "2"),
            ("nan-passed", math.nan, 10),
            ("nan-criteria", 1, math.nan),
            ("inf-passed", math.inf, 10),
            ("inf-criteria", 1, math.inf),
            ("neg-inf-criteria", 0, -math.inf),
            ("zero-criteria", 0, 0),
            ("negative-criteria", 0, -2),
            ("negative-passed", -1, 10),
            ("passed-exceeds-criteria", 11, 10),
            ("float-exceeds-criteria", 10.01, 10.0),
        ]
        for name, passed, total in cases:
            with self.subTest(case=name):
                self.assertFalse(J.has_grade(passed, total))
                scored = J.Scored(
                    task_id="t1",
                    mode="agg",
                    k=1,
                    label="agg1",
                    run_id="r1",
                    chosen_is_base=False,
                    n_passed=passed,
                    n_criteria=total,
                )
                self.assertFalse(scored.graded)
                self.assertIsNone(scored.frac)

    def test_report_excludes_invalid_grades_from_mean(self):
        valid = J.Scored("t1", "agg", 1, "agg1", "r1", False, n_passed=1, n_criteria=2)
        nan_row = J.Scored("t2", "agg", 1, "agg1", "r2", False, n_passed=math.nan, n_criteria=2)
        over_row = J.Scored("t3", "agg", 1, "agg1", "r3", False, n_passed=5, n_criteria=2)
        bool_row = J.Scored("t4", "agg", 1, "agg1", "r4", False, n_passed=True, n_criteria=True)
        [summary] = R.summarise([valid, nan_row, over_row, bool_row])
        self.assertEqual(summary.n, 1)
        self.assertEqual(summary.n_ungraded, 3)
        self.assertEqual(summary.score, 50.0)

    def test_float_overflow_integers_and_exotic_numeric_types_are_ungraded(self):
        cases = [
            ("overflow-passed-10e400", 10**400, 1),
            ("overflow-passed-neg-10e400", -(10**400), 1),
            ("overflow-passed-2e1024", 2**1024, 1),
            ("overflow-passed-neg-2e1024", -(2**1024), 1),
            ("overflow-criteria-10e400", 1, 10**400),
            ("overflow-both-equal", 10**400, 10**400),
            ("overflow-both-in-range", 10**400, 10**401),
            ("complex-passed", complex(1, 0), 2),
            ("decimal-passed", Decimal("1"), 2),
            ("fraction-passed", Fraction(1, 2), 1),
        ]
        for name, passed, total in cases:
            with self.subTest(case=name):
                self.assertFalse(J.has_grade(passed, total))
                scored = J.Scored(
                    task_id="t1",
                    mode="agg",
                    k=1,
                    label="agg1",
                    run_id="r1",
                    chosen_is_base=False,
                    n_passed=passed,
                    n_criteria=total,
                )
                self.assertFalse(scored.graded)
                self.assertIsNone(scored.frac)

        payload = json.loads(json.dumps({"n_passed": 10**400, "n_criteria": 1}))
        self.assertFalse(J.has_grade(**payload))

    def test_representable_large_integers_and_subnormals_are_accepted(self):
        max_float_int = int(sys.float_info.max)
        cases = [
            ("max-float-int", max_float_int, max_float_int, 1.0),
            ("large-int-10e300", 10**300, 2 * 10**300, 0.5),
            ("mixed-large-int-float", 10**18, float(10**18), 1.0),
            ("positive-subnormal", sys.float_info.min / 2, sys.float_info.min, 0.5),
        ]
        for name, passed, total, expected in cases:
            with self.subTest(case=name):
                self.assertTrue(J.has_grade(passed, total))
                scored = J.Scored(
                    task_id="t1",
                    mode="agg",
                    k=1,
                    label="agg1",
                    run_id="r1",
                    chosen_is_base=False,
                    n_passed=passed,
                    n_criteria=total,
                )
                self.assertTrue(scored.graded)
                self.assertAlmostEqual(scored.frac, expected)

    def test_report_excludes_overflow_integer_rows_without_raising(self):
        valid = J.Scored("t1", "agg", 1, "agg1", "r1", False, n_passed=1, n_criteria=2)
        huge_pos = J.Scored("t2", "agg", 1, "agg1", "r2", False, n_passed=10**400, n_criteria=1)
        huge_neg = J.Scored("t3", "agg", 1, "agg1", "r3", False, n_passed=-(10**400), n_criteria=1)
        huge_den = J.Scored("t4", "agg", 1, "agg1", "r4", False, n_passed=1, n_criteria=10**400)
        [summary] = R.summarise([valid, huge_pos, huge_neg, huge_den])
        self.assertEqual(summary.n, 1)
        self.assertEqual(summary.n_ungraded, 3)
        self.assertEqual(summary.score, 50.0)


if __name__ == "__main__":
    unittest.main()
