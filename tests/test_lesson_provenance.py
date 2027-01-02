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

"""Unit tests for lesson provenance enforcement and reuse decay (issue #143 Ask 3)."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from harness2.core.library import (
    Library,
    Provenance,
    decay_provenance,
    decay_tree_provenance,
    has_experience,
    parse_provenance,
)
from harness2.core.tree import SurfaceSpec


_TEST_SURFACE = SurfaceSpec(
    name="test",
    always_on=("AGENTS.md",),
    always_on_max=4000,
    always_on_cap_reason="test cap",
    skill_dir="skills",
    skill_name_rule="kebab-case",
    trigger_hint="mention {name}",
    autotrigger_file="AGENTS.md",
    trigger_line="- {name}",
    subagent_requires_mode=False,
    plugin_dir=None,
    hooks_file=None,
)


def _valid_exp(**overrides) -> dict:
    base = {
        "cue": "when joining role tables",
        "lesson": "reconcile role names explicitly before joining",
        "evidence": "run r1 fixed 3 unmatched rows in trajectory step 4",
        "provenance": Provenance.MEASURED.value,
    }
    base.update(overrides)
    return base


class LessonProvenanceTests(unittest.TestCase):
    def test_parse_provenance_normalizes_and_rejects_unknown(self) -> None:
        self.assertEqual(parse_provenance("measured"), Provenance.MEASURED)
        self.assertEqual(parse_provenance("  UPSTREAM "), Provenance.UPSTREAM)
        self.assertEqual(parse_provenance(Provenance.UNVERIFIED), Provenance.UNVERIFIED)
        self.assertIsNone(parse_provenance(None))
        with self.assertRaises(ValueError):
            parse_provenance("guessed")
        with self.assertRaises(ValueError):
            parse_provenance("   ")

    def test_has_experience_refuses_unverified_and_unknown(self) -> None:
        self.assertTrue(has_experience(_valid_exp(provenance="MEASURED")))
        self.assertTrue(has_experience(_valid_exp(provenance="UPSTREAM")))
        self.assertFalse(has_experience(_valid_exp(provenance="UNVERIFIED")))
        self.assertFalse(has_experience(_valid_exp(provenance="unverified")))
        self.assertFalse(has_experience(_valid_exp(provenance="FABRICATED")))

    def test_has_experience_backward_compatible_and_strict_mode(self) -> None:
        exp_no_prov = _valid_exp()
        exp_no_prov.pop("provenance")
        self.assertTrue(has_experience(exp_no_prov))
        self.assertFalse(has_experience(exp_no_prov, require_provenance=True))
        self.assertTrue(has_experience(_valid_exp(), require_provenance=True))

    def test_library_add_persists_provenance_and_blocks_unverified(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            lib = Library(root=Path(tmp), domain="finance", surface=_TEST_SURFACE)
            tree = {"AGENTS.md": "Always verify role mappings.\n"}

            # UNVERIFIED entry is refused and writes nothing
            refused = lib.add("task-bad", tree, experience=_valid_exp(provenance="UNVERIFIED"))
            self.assertIsNone(refused)
            self.assertEqual(lib.entries(), [])

            # MEASURED entry is stored and readable via provenance_of() and INDEX.md
            added = lib.add(
                "task-01",
                tree,
                why="cut join mismatches to zero",
                label="cand-a",
                run_id="r1",
                experience=_valid_exp(provenance="measured"),
            )
            self.assertIsNotNone(added)
            self.assertEqual(lib.provenance_of("task-01"), Provenance.MEASURED)
            index_text = lib.index.read_text(encoding="utf-8")
            self.assertIn("- provenance: MEASURED", index_text)

    def test_decay_provenance_decays_measured_to_upstream(self) -> None:
        src = _valid_exp(provenance="MEASURED")
        decayed = decay_provenance(src)
        self.assertEqual(decayed["provenance"], "UPSTREAM")
        self.assertEqual(src["provenance"], "MEASURED")  # original not mutated
        self.assertEqual(decay_provenance(_valid_exp(provenance="UPSTREAM"))["provenance"], "UPSTREAM")
        self.assertEqual(decay_provenance(_valid_exp(provenance="UNVERIFIED"))["provenance"], "UNVERIFIED")

    def test_decay_tree_provenance_rewrites_measured_markers_only(self) -> None:
        src_tree = {
            "AGENTS.md": "provenance: MEASURED\n- **provenance**: MEASURED\nkeep: text\n",
            "skills/join-check/SKILL.md": "provenance: UPSTREAM\n",
        }
        decayed = decay_tree_provenance(src_tree)
        self.assertIn("provenance: UPSTREAM", decayed["AGENTS.md"])
        self.assertIn("- **provenance**: UPSTREAM", decayed["AGENTS.md"])
        self.assertNotIn("MEASURED", decayed["AGENTS.md"])
        self.assertEqual(decayed["skills/join-check/SKILL.md"], "provenance: UPSTREAM\n")
        self.assertIn("MEASURED", src_tree["AGENTS.md"])  # original not mutated


if __name__ == "__main__":
    unittest.main()
