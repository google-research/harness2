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


import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from harness2.core import schedule, tree
from harness2.core.library import Library
from harness2.demo import DemoAdapter, DemoProposer


class LibraryPruningTests(unittest.TestCase):
    def test_domain_stops_task_when_library_cannot_be_pruned(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        adapter = DemoAdapter(root)
        proposer = DemoProposer(adapter.spec.channels["proposer"])
        library_root = root / "library"
        surface = adapter.substrate.surface()
        library = Library(root=library_root / "agg", domain="accounting", surface=surface)
        blocked = library.add(
            "ledger-2",
            tree.read_tree(surface, adapter.base_harness()),
            experience={"cue": "Credit entries", "lesson": "Balance the ledger", "evidence": "45"},
        )
        self.assertIsNotNone(blocked)
        remove = shutil.rmtree

        def fail_pruning(path, *args, **kwargs):
            if Path(path) == blocked:
                if not kwargs.get("ignore_errors"):
                    raise PermissionError("fixture prevents removing the later entry")
                return
            return remove(path, *args, **kwargs)

        with patch("harness2.core.library.shutil.rmtree", side_effect=fail_pruning):
            result = schedule.run_domain(
                "accounting",
                ["ledger-1"],
                1,
                adapter=adapter,
                prop=proposer,
                runs_root=adapter.spec.runs_root,
                library_root=library_root,
                modes=("agg",),
            )

        self.assertEqual((result["done"], result["failed"]), (0, 1))
        self.assertIn("fixture prevents removing the later entry", result["tasks"][0]["error"])
        self.assertEqual(adapter.execution_count, 0)
        self.assertEqual(library.entries(), ["ledger-2"])
