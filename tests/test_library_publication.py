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

"""Only complete library entries should reach the next task's proposer."""

import json
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from harness2.core import schedule
from harness2.core.library import Library
from harness2.demo import DemoAdapter, DemoProposer


class LibraryPublicationTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.adapter = DemoAdapter(self.root)
        self.library = Library(
            self.root / "library/agg", "accounting", self.adapter.substrate.surface()
        )

    def test_failed_entry_is_absent_from_next_task_context(self):
        # The first task keeps the library active even when the second write fails.
        shutil.copytree(self.adapter.task_files("ledger-2"), self.adapter.task_files("ledger-3"))
        write = Path.write_text

        def fail_lesson(path, text, **kwargs):
            if path.name == "EXPERIENCE.md" and text.startswith("# ledger-2\n"):
                raise OSError("lesson write failed")
            return write(path, text, **kwargs)

        with patch.object(Path, "write_text", fail_lesson):
            result = schedule.run_domain(
                "accounting",
                ["ledger-1", "ledger-2", "ledger-3"],
                1,
                adapter=self.adapter,
                prop=DemoProposer(self.adapter.spec.channels["proposer"]),
                runs_root=self.adapter.spec.runs_root,
                library_root=self.root / "library",
                modes=("agg",),
            )
        rows = result["tasks"]
        self.assertEqual([r["status"] for r in rows], ["ok", "partial", "ok"])
        self.assertIn("lesson write failed", rows[1]["error"])
        work = self.adapter.spec.runs_root / "demo-oc-agg1"
        summary = json.loads((work / "ledger-2/summary.json").read_text())
        self.assertFalse(summary["selections"]["agg"]["ok"])
        context = work / "ledger-3/context/inv1/library"
        self.assertTrue((context / "harnesses/ledger-1/EXPERIENCE.md").is_file())
        self.assertFalse((context / "harnesses/ledger-2").exists())
        self.assertNotIn("ledger-2", self.library.index.read_text())

    def add(self, name, value):
        return self.library.add(
            name,
            {"systemprompt.md": value},
            experience={"cue": value, "lesson": value, "evidence": value},
        )

    def snapshot(self):
        root = self.library.dir
        return {p.relative_to(root): p.read_bytes() for p in root.rglob("*") if p.is_file()}

    def test_index_write_failure_preserves_prior_files_and_retry(self):
        self.add("first", "original")
        before = self.snapshot()
        write = Path.write_text

        def fail_index(path, text, **kwargs):
            if path.name == "INDEX.md":
                write(path, text[:5], **kwargs)
                raise OSError("short index write")
            return write(path, text, **kwargs)

        with patch.object(Path, "write_text", fail_index):
            with self.assertRaisesRegex(OSError, "short index write"):
                self.add("second", "replacement")
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(self.library.entries(), ["first"])
        self.add("second", "replacement")
        self.assertEqual(self.library.entries(), ["first", "second"])
        self.assertEqual(self.library.index.read_text().count("## `harnesses/second/`"), 1)

    def test_failed_lesson_replacement_keeps_matching_harness(self):
        self.add("first", "original")
        before = self.snapshot()
        write = Path.write_text

        def fail_update(path, text, **kwargs):
            if path.name == "EXPERIENCE.md":
                raise OSError("lesson update failed")
            return write(path, text, **kwargs)

        with patch.object(Path, "write_text", fail_update):
            with self.assertRaisesRegex(OSError, "lesson update failed"):
                self.add("first", "replacement")
        self.assertEqual(self.snapshot(), before)

    def test_index_replace_failure_restores_previous_adoption(self):
        self.add("first", "original")
        before = self.snapshot()
        replace = Path.replace

        def fail_publish(path, target):
            if target == self.library.index:
                raise OSError("index publication failed")
            return replace(path, target)

        with patch.object(Path, "replace", fail_publish):
            for name in ("second", "first"):
                with self.assertRaisesRegex(OSError, "index publication failed"):
                    self.add(name, "replacement")
                self.assertEqual(self.snapshot(), before)
                self.assertEqual(self.library.entries(), ["first"])
        self.add("first", "replacement")
        self.assertEqual(self.library.tree_of("first")["systemprompt.md"], "replacement")
        self.assertIn("replacement", self.library.index.read_text())
