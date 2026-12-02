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

"""Tests for library NO_ENTRY / malformed / session_failed tombstones."""

import tempfile
import unittest
from pathlib import Path

from harness2.core import schedule, selection
from harness2.core.library import Library, has_experience, has_tombstone
from harness2.core.proposer import ProposerError, Reply
from harness2.demo import DemoAdapter, DemoProposer


EDITS_BLOCK = (
    "component: scripts/summarize.py\n"
    "candidates: inv1\n"
    "change: kept sign handling unchanged\n"
    "observed: identical output to base\n"
    "verdict: no observed effect"
)


class _ScriptedProposer(DemoProposer):
    def __init__(self, spec, *, reply_text: str | None = None, error: ProposerError | None = None):
        super().__init__(spec)
        self._reply_text = reply_text
        self._error = error

    def call(self, mission, context_dir, label, **kwargs) -> Reply:
        if self._error is not None:
            raise self._error
        return Reply(label=label, text=self._reply_text or "", ok=True, attempts=1, cost_usd=0.25)


class LibraryTombstoneTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.adapter = DemoAdapter(self.root)
        self.surface = self.adapter.substrate.surface()
        self.lib = Library(self.root / "library", "accounting", self.surface)

    def _run_distil(self, *, reply_text: str | None = None, error: ProposerError | None = None):
        ctx = self.root / "reflect"
        ctx.mkdir(parents=True, exist_ok=True)
        sel = selection.Selection(
            task_id="ledger-1",
            mode="agg",
            k=1,
            chosen_label="c1",
            chosen_run_id="run-1",
            why="matched ledger total",
        )
        prop = _ScriptedProposer(
            self.adapter.spec.channels["proposer"],
            reply_text=reply_text,
            error=error,
        )
        exp = selection._distil(
            "ledger-1",
            sel,
            {},
            adapter=self.adapter,
            prop=prop,
            root=ctx,
            layout="",
        )
        return sel, exp

    def test_distil_declined_preserves_edits(self):
        sel, exp = self._run_distil(
            reply_text=f"<edits>\n{EDITS_BLOCK}\n</edits>\n\nNO_ENTRY\n",
        )
        self.assertEqual(exp["status"], "declined")
        self.assertEqual(exp["edits"], EDITS_BLOCK)
        self.assertFalse(has_experience(exp))
        self.assertTrue(has_tombstone(exp))
        self.assertAlmostEqual(sel.usd, 0.25)

    def test_distil_malformed_cases(self):
        for reply_text in (
            f"<edits>\n{EDITS_BLOCK}\n</edits>\n\nNo structured block here.",
            f"<edits>\n{EDITS_BLOCK}\n</edits>\n\n<experience>\ncue: only cue\n</experience>",
        ):
            with self.subTest(reply_text=reply_text):
                _, exp = self._run_distil(reply_text=reply_text)
                self.assertEqual(exp["status"], "malformed")
                self.assertEqual(exp["edits"], EDITS_BLOCK)
                self.assertTrue(has_tombstone(exp))

    def test_distil_session_failed_records_error_and_cost(self):
        sel, exp = self._run_distil(
            error=ProposerError("backend timeout", attempts=2, cost_usd=1.5),
        )
        self.assertEqual(
            exp,
            {"status": "session_failed", "attempts": 2, "error": "backend timeout"},
        )
        self.assertAlmostEqual(sel.usd, 1.5)
        self.assertTrue(has_tombstone(exp))

    def test_library_writes_tombstone_and_renders_index_distinctly(self):
        out = self.lib.add(
            "ledger-1",
            {},
            label="c1",
            run_id="run-1",
            experience={"status": "declined", "edits": EDITS_BLOCK},
        )
        self.assertIsNotNone(out)
        self.assertEqual(self.lib.entries(), [])
        self.assertEqual(self.lib.tombstones(), ["ledger-1"])
        self.assertEqual(self.lib.context_dir(), self.lib.dir)

        tombstone_md = (self.lib.entry_dir("ledger-1") / "NO_ENTRY.md").read_text(encoding="utf-8")
        self.assertIn("- **reason**: declined", tombstone_md)
        self.assertIn("## What each edit did", tombstone_md)
        self.assertIn(EDITS_BLOCK, tombstone_md)
        self.assertFalse((self.lib.entry_dir("ledger-1") / "EXPERIENCE.md").exists())
        self.assertFalse((self.lib.entry_dir("ledger-1") / "harness").exists())

        index_md = self.lib.index.read_text(encoding="utf-8")
        self.assertIn("## Tasks without a transferable entry", index_md)
        self.assertIn("`ledger-1` — declined (`harnesses/ledger-1/NO_ENTRY.md`)", index_md)

    def test_library_bare_empty_experience_still_returns_none(self):
        self.assertIsNone(self.lib.add("ledger-1", {}, experience=None))
        self.assertIsNone(self.lib.add("ledger-1", {}, experience={}))
        self.assertEqual(self.lib.entries(), [])
        self.assertEqual(self.lib.tombstones(), [])

    def test_library_transitions_between_tombstone_and_entry_and_retain(self):
        self.lib.add("ledger-1", {}, experience={"status": "declined"})
        self.lib.add(
            "ledger-2",
            {},
            experience={"status": "session_failed", "attempts": 2, "error": "boom"},
        )
        self.assertEqual(self.lib.tombstones(), ["ledger-1", "ledger-2"])

        # Promoting ledger-1 to a real entry removes its NO_ENTRY.md.
        self.lib.add(
            "ledger-1",
            {"scripts/summarize.py": "print('ok')\n"},
            label="c1",
            experience={
                "cue": "when summing credits and debits",
                "lesson": "include negative amounts in scripts/summarize.py",
                "evidence": "probe included credits omitted by base",
            },
        )
        self.assertEqual(self.lib.entries(), ["ledger-1"])
        self.assertEqual(self.lib.tombstones(), ["ledger-2"])
        self.assertFalse((self.lib.entry_dir("ledger-1") / "NO_ENTRY.md").exists())

        # retain() drops tombstones outside the prefix just like entries.
        self.lib.retain(["ledger-1"])
        self.assertEqual(self.lib.entries(), ["ledger-1"])
        self.assertEqual(self.lib.tombstones(), [])

    def test_tombstone_rejects_grader_verdicts(self):
        with self.assertRaises(ValueError):
            self.lib.add(
                "ledger-1",
                {},
                experience={"status": "declined", "edits": '"pass_rate": 1'},
            )

    def test_restore_libraries_replays_tombstone_without_harness_tree(self):
        schedule._restore_libraries(
            "ledger-1",
            1,
            self.adapter,
            self.adapter.spec.runs_root,
            ("agg",),
            None,
            "",
            {"agg": self.lib},
            {
                "agg": {
                    "ok": True,
                    "chosen_label": "c1",
                    "chosen_run_id": "run-1",
                    "why": "matched",
                    "experience": {"status": "declined", "edits": EDITS_BLOCK},
                }
            },
        )
        self.assertEqual(self.lib.entries(), [])
        self.assertEqual(self.lib.tombstones(), ["ledger-1"])
        self.assertIn(
            EDITS_BLOCK,
            (self.lib.entry_dir("ledger-1") / "NO_ENTRY.md").read_text(encoding="utf-8"),
        )


if __name__ == "__main__":
    unittest.main()
