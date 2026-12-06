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

"""Tests for Substrate.materialise `file:<rel>` injection and staging cleanup."""

from __future__ import annotations

import shutil
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from harness2.substrate import CodexSubstrate, OpencodeSubstrate
from harness2.substrate.base import write_context_files


class SubstrateMaterialiseTests(unittest.TestCase):
    def _make_codex_tree(self, root: Path) -> Path:
        tree = root / "cx-tree"
        (tree / ".agents" / "skills" / "demo").mkdir(parents=True)
        (tree / "AGENTS.md").write_text("# Agents\n", encoding="utf-8")
        (tree / ".agents" / "skills" / "demo" / "SKILL.md").write_text(
            "---\nname: demo\ndescription: demo skill\n---\nbody\n",
            encoding="utf-8",
        )
        (tree / "outside_surface.txt").write_text("should not be staged", encoding="utf-8")
        return tree

    def _make_opencode_tree(self, root: Path) -> Path:
        tree = root / "oc-tree"
        tree.mkdir(parents=True)
        (tree / "systemprompt.md").write_text("# System\n", encoding="utf-8")
        return tree

    def test_codex_materialises_context_files_and_filters_extras(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tree = self._make_codex_tree(Path(td))
            ctx = {
                "file:.codex/hooks.json": '{"hooks": {}}\n',
                "file:integration/note.md": "benchmark note",
                "custom_slot": "value",
            }
            install = CodexSubstrate().materialise(
                tree, SimpleNamespace(install_mode="codex_root"), ctx
            )
            try:
                self.assertEqual(
                    (install.staging_dir / "AGENTS.md").read_text(encoding="utf-8"),
                    "# Agents\n",
                )
                self.assertFalse((install.staging_dir / "outside_surface.txt").exists())
                self.assertEqual(
                    (install.staging_dir / ".codex" / "hooks.json").read_text(encoding="utf-8"),
                    '{"hooks": {}}\n',
                )
                self.assertEqual(
                    (install.staging_dir / "integration" / "note.md").read_text(encoding="utf-8"),
                    "benchmark note",
                )
                self.assertEqual(
                    install.extras,
                    {"install_mode": "codex_root", "custom_slot": "value"},
                )
            finally:
                shutil.rmtree(install.staging_dir, ignore_errors=True)

    def test_codex_and_opencode_both_materialise_context_files(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            cx_tree = self._make_codex_tree(root)
            oc_tree = self._make_opencode_tree(root)
            ctx = {"file:sub/dir/context.txt": "shared payload"}

            cx_install = CodexSubstrate().materialise(
                cx_tree, SimpleNamespace(install_mode="codex_root"), ctx
            )
            oc_install = OpencodeSubstrate().materialise(
                oc_tree, SimpleNamespace(install_mode="workspace_agents_md"), ctx
            )
            try:
                for inst in (cx_install, oc_install):
                    self.assertEqual(
                        (inst.staging_dir / "sub" / "dir" / "context.txt").read_text(
                            encoding="utf-8"
                        ),
                        "shared payload",
                    )
                self.assertEqual(oc_install.extras, {"install_mode": "workspace_agents_md"})
            finally:
                shutil.rmtree(cx_install.staging_dir, ignore_errors=True)
                shutil.rmtree(oc_install.staging_dir, ignore_errors=True)

    def test_invalid_file_keys_raise_and_do_not_leak_staging_dir(self) -> None:
        bad_keys = (
            "file:",
            "file:   ",
            "file:.",
            "file:./",
            "file:/etc/passwd",
            "file:../escape.txt",
            "file:a/../../escape.txt",
        )
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            cx_tree = self._make_codex_tree(root)
            oc_tree = self._make_opencode_tree(root)
            cases = [
                (CodexSubstrate(), cx_tree, SimpleNamespace(install_mode="codex_root")),
                (OpencodeSubstrate(), oc_tree, SimpleNamespace(install_mode="workspace_agents_md")),
            ]
            real_mkdtemp = tempfile.mkdtemp
            for substrate, tree, spec in cases:
                for key in bad_keys:
                    created: list[Path] = []

                    def track_mkdtemp(*args, **kwargs):
                        d = Path(real_mkdtemp(*args, **kwargs))
                        created.append(d)
                        return str(d)

                    with patch("tempfile.mkdtemp", side_effect=track_mkdtemp):
                        with self.assertRaises(ValueError, msg=f"{substrate.name} {key!r}"):
                            substrate.materialise(tree, spec, {key: "bad"})
                    self.assertEqual(len(created), 1)
                    self.assertFalse(
                        created[0].exists(),
                        f"{substrate.name} leaked staging dir {created[0]} on {key!r}",
                    )

    def test_codex_cleans_staging_dir_if_copy_or_fingerprint_fails(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tree = self._make_codex_tree(Path(td))
            created: list[Path] = []
            real_mkdtemp = tempfile.mkdtemp

            def track_mkdtemp(*args, **kwargs):
                d = Path(real_mkdtemp(*args, **kwargs))
                created.append(d)
                return str(d)

            with (
                patch("tempfile.mkdtemp", side_effect=track_mkdtemp),
                patch("harness2.core.runmark.fingerprint", side_effect=RuntimeError("boom")),
            ):
                with self.assertRaises(RuntimeError):
                    CodexSubstrate().materialise(
                        tree, SimpleNamespace(install_mode="codex_root"), {}
                    )
            self.assertEqual(len(created), 1)
            self.assertFalse(created[0].exists())

    def test_write_context_files_rejects_symlinks(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            staged = Path(td) / "staged"
            staged.mkdir()
            target = staged / "link.txt"
            with patch.object(Path, "is_symlink", return_value=True):
                with self.assertRaises(ValueError):
                    write_context_files(staged, {"file:link.txt": "payload"})
            self.assertFalse(target.exists())


if __name__ == "__main__":
    unittest.main()
