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

import unittest

from harness2.core.judge import Scored
from harness2.core.report import _kind, render, summarise


def row(mode="seq", k=2, label="c1", base=False):
    return Scored("task", mode, k, label, "run", base, n_passed=1, n_criteria=2)


class ReportGrouping(unittest.TestCase):
    def test_one_scan_across_cells(self):
        class Rows(list):
            scans = 0

            def __iter__(self):
                self.scans += 1
                return super().__iter__()

        rows = Rows([row(k=k) for k in range(20, 0, -1)])
        summaries = summarise(rows)
        self.assertEqual(rows.scans, 1)
        self.assertEqual([s.k for s in summaries], list(range(1, 21)))

    def test_canonical_checkpoint_bounds(self):
        for label in ("c1", "c10", "c11"):
            self.assertEqual(_kind(row(k=11, label=label)), "final")
        for label in ("1", "c", "c0", "c01", "c12", "c+1", "c１", "c" + "9" * 5000):
            self.assertEqual(_kind(row(k=11, label=label)), "candidate")

    def test_each_pick_contributes_to_exactly_one_bucket(self):
        s, = summarise([row(base=True), row(label="base1"), row(), row(label="dom1")])
        self.assertEqual((s.kept_base, s.chose_final, s.chose_candidate), (2, 1, 1))

    def test_noise_note_requires_the_actual_mode_pair(self):
        rows = [row("other", 1), row("seq", 1)]
        self.assertNotIn("NOISE FLOOR", render(summarise(rows)))
        self.assertIn("NOISE FLOOR", render(summarise(rows + [row("agg", 1)])))
