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

import io
import tarfile
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from harness2.benchmarks.workbuddy import WbAdapter
from harness2.core.schedule import _roll_bases


class BaseBatchInspectionTests(unittest.TestCase):
    def test_unreadable_web_artifact_does_not_discard_sibling_bases(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            healthy = root / "healthy"
            failed = root / "failed"
            for trial in (healthy, failed):
                (trial / "verifier").mkdir(parents=True)
            workspace = healthy / "verifier" / "agent.workspace.tar.gz"
            body = b"documented test result\n" * 20
            with tarfile.open(workspace, "w:gz") as archive:
                artifact = tarfile.TarInfo("answer.txt")
                artifact.size = len(body)
                archive.addfile(artifact, io.BytesIO(body))
            (failed / "verifier" / workspace.name).write_bytes(b"incomplete workspace archive")

            adapter = WbAdapter("web")
            pending = [("base1", "run-1"), ("base2", "run-2"), ("base3", "run-3")]
            for trials, bad_label in (
                ([failed, healthy, healthy], "base1"),
                ([healthy, failed, healthy], "base2"),
            ):
                with (
                    self.subTest(bad_label=bad_label),
                    patch.object(adapter, "execute_many", return_value=trials) as execute,
                ):
                    rolled = _roll_bases("task", adapter, pending, root / "missing")
                    execute.assert_called_once_with("task", None, ["run-1", "run-2", "run-3"])
                    self.assertEqual(list(rolled), ["base1", "base2", "base3"])
                    self.assertTrue(rolled["base3"].delivered, "healthy sibling lost")
                    self.assertFalse(rolled[bad_label].ok)
                    self.assertIn("workspace tarball unreadable", rolled[bad_label].error)
                    for label, run_id in pending:
                        self.assertEqual(rolled[label].run_id, run_id)
                        if label != bad_label:
                            self.assertTrue(rolled[label].ok)
                            self.assertTrue(rolled[label].delivered)
                            self.assertEqual(rolled[label].run_dir, healthy)
