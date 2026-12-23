"""Tests that ``write_tree`` gates ``sub_agents/`` stubs on ``allow_subagents``."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from harness2.core import tree as harness_tree
from harness2.substrate.codex import CODEX_SURFACE
from harness2.substrate.opencode import OPENCODE_SURFACE


class SubagentStubGatingTests(unittest.TestCase):
    def test_write_tree_omits_subagent_stub_when_disallowed(self) -> None:
        for surface, base in (
            (CODEX_SURFACE, {"AGENTS.md": "Base instructions."}),
            (OPENCODE_SURFACE, {"systemprompt.md": "Base instructions."}),
        ):
            with self.subTest(surface=surface.name), tempfile.TemporaryDirectory() as td:
                dest = Path(td) / "harness"
                harness_tree.write_tree(surface, base, dest, stubs=True, allow_subagents=False)
                self.assertFalse((dest / "sub_agents" / "README.md").exists())
                # Other non-subagent stubs are still written.
                self.assertTrue((dest / "scripts" / "README.md").exists())

    def test_write_tree_keeps_subagent_stub_when_allowed(self) -> None:
        for surface, base in (
            (CODEX_SURFACE, {"AGENTS.md": "Base instructions."}),
            (OPENCODE_SURFACE, {"systemprompt.md": "Base instructions."}),
        ):
            with self.subTest(surface=surface.name), tempfile.TemporaryDirectory() as td:
                dest = Path(td) / "harness"
                harness_tree.write_tree(surface, base, dest, stubs=True, allow_subagents=True)
                self.assertTrue((dest / "sub_agents" / "README.md").exists())
                self.assertTrue((dest / "scripts" / "README.md").exists())

    def test_write_tree_removes_stale_subagent_stub_when_rewritten_disallowed(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            dest = Path(td) / "harness"
            harness_tree.write_tree(
                CODEX_SURFACE,
                {"AGENTS.md": "Base instructions."},
                dest,
                stubs=True,
                allow_subagents=True,
            )
            self.assertTrue((dest / "sub_agents" / "README.md").exists())

            harness_tree.write_tree(
                CODEX_SURFACE,
                {"AGENTS.md": "Base instructions."},
                dest,
                stubs=True,
                allow_subagents=False,
            )
            self.assertFalse((dest / "sub_agents" / "README.md").exists())


if __name__ == "__main__":
    unittest.main()
