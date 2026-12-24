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

"""Regression tests for Library path containment, atomic updates, and verdict guards."""

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from harness2.core import context
from harness2.core.library import Library
from harness2.substrate.opencode import OPENCODE_SURFACE

EXPERIENCE = {"cue": "matching invoice", "lesson": "check signs first", "evidence": "base1 step 2"}


class LibrarySafetyTests(unittest.TestCase):
    def _make_lib(self, tmp: str) -> Library:
        return Library(root=Path(tmp), domain="accounting", surface=OPENCODE_SURFACE)

    def test_traversal_task_ids_are_rejected_and_cannot_wipe_library(self):
        with tempfile.TemporaryDirectory() as tmp:
            lib = self._make_lib(tmp)
            lib.add("task-1", {"AGENTS.md": "good"}, why="kept", experience=EXPERIENCE)

            for bad in ("", ".", "..", "a\\b", "task\x00id"):
                with self.subTest(bad=bad):
                    with self.assertRaises(ValueError):
                        lib.entry_dir(bad)
                    with self.assertRaises(ValueError):
                        lib.forget([bad])
                    with self.assertRaises(ValueError):
                        lib.add(bad, {"AGENTS.md": "bad"}, why="x", experience=EXPERIENCE)

            self.assertEqual(lib.entries(), ["task-1"])
            self.assertTrue((lib.entry_dir("task-1") / "harness" / "AGENTS.md").is_file())

    def test_failed_add_preserves_existing_entry_and_index(self):
        with tempfile.TemporaryDirectory() as tmp:
            lib = self._make_lib(tmp)
            lib.add("task-1", {"AGENTS.md": "original"}, why="v1", experience=EXPERIENCE)
            original_index = lib.index.read_text(encoding="utf-8")
            original_exp = (lib.entry_dir("task-1") / "EXPERIENCE.md").read_text(encoding="utf-8")

            with self.assertRaises(ValueError):
                lib.add(
                    "task-1",
                    {"AGENTS.md": "updated", "../escape.md": "bad"},
                    why="v2",
                    experience=EXPERIENCE,
                )

            self.assertEqual(
                (lib.entry_dir("task-1") / "harness" / "AGENTS.md").read_text(encoding="utf-8"),
                "original",
            )
            self.assertEqual(
                (lib.entry_dir("task-1") / "EXPERIENCE.md").read_text(encoding="utf-8"),
                original_exp,
            )
            self.assertEqual(lib.index.read_text(encoding="utf-8"), original_index)

    def test_rendered_experience_checks_all_fields_for_grader_verdicts(self):
        with tempfile.TemporaryDirectory() as tmp:
            lib = self._make_lib(tmp)
            marker = '"passed_count":9'
            cases = [
                ("task-id", marker, "agg1", "run-1", "ok"),
                ("label", "task-a", marker, "run-1", "ok"),
                ("run_id", "task-b", "agg1", marker, "ok"),
                ("why", "task-c", "agg1", "run-1", f"saw {marker}"),
            ]
            for name, tid, label, run_id, why in cases:
                with self.subTest(field=name):
                    with self.assertRaises(ValueError):
                        lib.add(
                            tid,
                            {"AGENTS.md": "ok"},
                            label=label,
                            run_id=run_id,
                            why=why,
                            experience=EXPERIENCE,
                        )
            self.assertEqual(lib.entries(), [])
            context.assert_no_grader_verdicts(lib.dir)

    def test_valid_update_replaces_existing_entry_cleanly(self):
        with tempfile.TemporaryDirectory() as tmp:
            lib = self._make_lib(tmp)
            lib.add(
                "domain/task-1",
                {"AGENTS.md": "v1"},
                label="agg1",
                why="v1",
                experience=EXPERIENCE,
            )
            lib.add(
                "domain/task-1",
                {"AGENTS.md": "v2"},
                label="agg2",
                why="v2",
                experience=EXPERIENCE,
            )

            self.assertEqual(lib.entries(), ["domain__task-1"])
            self.assertEqual(
                (lib.entry_dir("domain/task-1") / "harness" / "AGENTS.md").read_text(
                    encoding="utf-8"
                ),
                "v2",
            )
            self.assertIn("agg2", (lib.entry_dir("domain/task-1") / "EXPERIENCE.md").read_text())
            self.assertEqual(
                [p.name for p in lib.dir.iterdir() if p.name.startswith(".staging")], []
            )

    def test_forget_validates_all_task_ids_before_deleting_any(self):
        with tempfile.TemporaryDirectory() as tmp:
            lib = self._make_lib(tmp)
            lib.add("task-1", {"AGENTS.md": "keep"}, why="v1", experience=EXPERIENCE)
            original_index = lib.index.read_text(encoding="utf-8")

            with self.assertRaises(ValueError):
                lib.forget(["task-1", ".."])

            self.assertEqual(lib.entries(), ["task-1"])
            self.assertEqual(lib.index.read_text(encoding="utf-8"), original_index)

    def test_symlink_entries_and_domains_are_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            lib = self._make_lib(tmp)
            lib.add("victim", {"AGENTS.md": "keep"}, why="v1", experience=EXPERIENCE)
            outside = Path(tmp) / "outside"
            outside.mkdir()
            (outside / "keep.txt").write_text("safe", encoding="utf-8")

            (lib.dir / "harnesses" / "sibling-link").symlink_to(lib.entry_dir("victim"))
            (lib.dir / "harnesses" / "outside-link").symlink_to(outside)
            for name in ("sibling-link", "outside-link"):
                with self.subTest(entry=name):
                    with self.assertRaises(ValueError):
                        lib.entry_dir(name)
                    with self.assertRaises(ValueError):
                        lib.forget([name])
            self.assertTrue((lib.entry_dir("victim") / "harness" / "AGENTS.md").is_file())
            self.assertTrue((outside / "keep.txt").is_file())

            root = Path(tmp) / "libroot"
            root.mkdir()
            (root / "linked-domain").symlink_to(outside)
            for domain in (".", "..", "linked-domain"):
                with self.subTest(domain=domain):
                    with self.assertRaises(ValueError):
                        _ = Library(root=root, domain=domain, surface=OPENCODE_SURFACE).dir

    def test_failed_swap_rolls_back_previous_entry(self):
        with tempfile.TemporaryDirectory() as tmp:
            lib = self._make_lib(tmp)
            lib.add("task-1", {"AGENTS.md": "v1"}, why="v1", experience=EXPERIENCE)
            real_replace = os.replace
            calls = {"n": 0}

            def flaky_replace(src, dst):
                calls["n"] += 1
                if calls["n"] == 2:
                    raise OSError("simulated rename failure")
                return real_replace(src, dst)

            with mock.patch("harness2.core.library.os.replace", side_effect=flaky_replace):
                with self.assertRaises(OSError):
                    lib.add("task-1", {"AGENTS.md": "v2"}, why="v2", experience=EXPERIENCE)

            self.assertEqual(
                (lib.entry_dir("task-1") / "harness" / "AGENTS.md").read_text(encoding="utf-8"),
                "v1",
            )

    def test_symlinked_harnesses_dir_and_index_and_rebuild_symlinks_are_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            outside = Path(tmp) / "outside"
            outside.mkdir()
            (outside / "task-escape").mkdir()
            (outside / "task-escape" / "EXPERIENCE.md").write_text(
                "- **cue**: leaked\n", encoding="utf-8"
            )
            outside_target = outside / "index-target.md"
            outside_target.write_text("do-not-overwrite", encoding="utf-8")

            lib = self._make_lib(tmp)
            lib.dir.mkdir(parents=True)
            (lib.dir / "harnesses").symlink_to(outside)

            with self.assertRaises(ValueError):
                lib.entry_dir("task-escape")
            with self.assertRaises(ValueError):
                lib.entries()
            with self.assertRaises(ValueError):
                lib.forget(["task-escape"])
            with self.assertRaises(ValueError):
                lib.add("task-escape", {"AGENTS.md": "x"}, why="x", experience=EXPERIENCE)
            with self.assertRaises(ValueError):
                lib.rebuild_index()
            self.assertTrue((outside / "task-escape" / "EXPERIENCE.md").is_file())

            (lib.dir / "harnesses").unlink()
            (lib.dir / "harnesses").mkdir()
            (lib.dir / "harnesses" / "linked-entry").symlink_to(outside / "task-escape")
            with self.assertRaises(ValueError):
                lib.rebuild_index()

            (lib.dir / "harnesses" / "linked-entry").unlink()
            lib.index.symlink_to(outside_target)
            with self.assertRaises(ValueError):
                lib.rebuild_index()
            self.assertEqual(outside_target.read_text(encoding="utf-8"), "do-not-overwrite")

    def test_symlinked_index_prevents_add_and_forget_mutations(self):
        with tempfile.TemporaryDirectory() as tmp:
            outside_target = Path(tmp) / "outside-index.md"
            outside_target.write_text("do-not-overwrite", encoding="utf-8")
            lib = Library(root=Path(tmp) / "root", domain="accounting", surface=OPENCODE_SURFACE)
            lib.add("task-1", {"AGENTS.md": "v1"}, why="v1", experience=EXPERIENCE)

            lib.index.unlink()
            lib.index.symlink_to(outside_target)

            with self.assertRaises(ValueError):
                lib.add("task-1", {"AGENTS.md": "v2"}, why="v2", experience=EXPERIENCE)
            self.assertEqual(
                (lib.entry_dir("task-1") / "harness" / "AGENTS.md").read_text(encoding="utf-8"),
                "v1",
            )

            with self.assertRaises(ValueError):
                lib.forget(["task-1"])
            self.assertTrue((lib.entry_dir("task-1") / "harness" / "AGENTS.md").is_file())
            self.assertEqual(outside_target.read_text(encoding="utf-8"), "do-not-overwrite")


if __name__ == "__main__":
    unittest.main()
