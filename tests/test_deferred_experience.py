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

"""Delivery-gated experience using the credential-free demo workflow."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from harness2.core import schedule
from harness2.core.library import Library
from harness2.core.proposer import ProposerError
from harness2.core.schedule import run_task
from harness2.demo import DemoAdapter, DemoProposer


class DeferredExperienceTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        self.adapter = DemoAdapter(root)
        self.proposer = DemoProposer(self.adapter.spec.channels["proposer"])
        self.libraries = {
            mode: Library(root / mode, "accounting", self.adapter.substrate.surface())
            for mode in ("agg", "seq")
        }

    def task(self, task_id="ledger-1", *, modes=("agg",), **kwargs):
        return run_task(
            task_id,
            1,
            adapter=self.adapter,
            prop=self.proposer,
            runs_root=self.adapter.spec.runs_root,
            modes=modes,
            libraries={mode: self.libraries[mode] for mode in modes},
            **kwargs,
        )

    def test_failed_edit_keeps_deliverable_and_withholds_lesson_from_next_task(self):
        class FailedEdit(DemoProposer):
            def call(self, mission, context_dir, label, **kwargs):
                if label == "dom1.a1":
                    raise ProposerError("simulated editor outage", attempts=1)
                return super().call(mission, context_dir, label, **kwargs)

        self.proposer = FailedEdit(self.proposer.spec)
        result = self.task(defer_learning=True)
        self.assertEqual(result.status, "partial")
        selected = result.selections["agg"]
        self.assertTrue(self.adapter.delivered(Path(selected["chosen_run_dir"])))
        self.assertIn("agg", result.pending_experience)
        self.assertIsNone(self.libraries["agg"].context_dir())

        self.proposer = DemoProposer(self.proposer.spec)
        self.assertEqual(self.task("ledger-2").status, "ok")
        self.assertEqual(self.libraries["agg"].entries(), ["ledger-2"])

    def test_resume_requires_confirmation_for_each_mode(self):
        self.task(modes=("agg", "seq"), defer_learning=True)
        count = self.adapter.execution_count
        resumed = self.task(modes=("agg", "seq"))
        self.assertEqual(resumed.status, "skipped")
        self.assertEqual(set(resumed.pending_experience), {"agg", "seq"})
        self.assertTrue(all(lib.entries() == [] for lib in self.libraries.values()))
        lesson = resumed.pending_experience["seq"]
        lesson.confirm()
        lesson.confirm()
        self.assertEqual(self.libraries["seq"].entries(), ["ledger-1"])
        self.libraries["seq"].forget(["ledger-1"])
        recovered = self.task(modes=("agg", "seq"))
        self.assertEqual(set(recovered.pending_experience), {"agg"})
        self.assertEqual(self.libraries["agg"].entries(), [])
        self.assertEqual(self.libraries["seq"].entries(), ["ledger-1"])
        self.assertEqual(self.adapter.execution_count, count)

    def test_stale_confirmation_cannot_publish_replaced_selection(self):
        old = self.task(defer_learning=True)
        (self.adapter.task_files("ledger-1") / "note.txt").write_text("corrected inputs")
        new = self.task(defer_learning=True)
        with self.assertRaisesRegex(ValueError, "superseded"):
            old.pending_experience["agg"].confirm()
        self.assertEqual(self.libraries["agg"].entries(), [])
        new.pending_experience["agg"].confirm()
        self.assertEqual(self.libraries["agg"].entries(), ["ledger-1"])

    def test_confirmed_write_can_be_recovered_after_io_failure(self):
        lesson = self.task(defer_learning=True).pending_experience["agg"]
        lib = self.libraries["agg"]
        with patch.object(lib, "add", side_effect=OSError("unable to write library")):
            with self.assertRaises(OSError):
                lesson.confirm()
        self.assertEqual(lib.entries(), [])
        self.assertEqual(self.task().status, "skipped")
        self.assertEqual(lib.entries(), ["ledger-1"])

    def test_late_checkpoint_preserves_delivery_confirmation(self):
        result = self.task(defer_learning=True)
        result.pending_experience["agg"].confirm()
        summary_path = self.adapter.spec.runs_root / "demo-oc-agg1/ledger-1/summary.json"
        schedule._write_summary(summary_path, result)
        self.libraries["agg"].forget(["ledger-1"])
        self.assertFalse(self.task().pending_experience)
        self.assertEqual(self.libraries["agg"].entries(), ["ledger-1"])
