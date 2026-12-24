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

"""Regression tests for atomic marker publication in install.download_jobbench."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from harness2 import install


class DownloadJobBenchTests(unittest.TestCase):
    def _fake_download(self, cmd, **_kwargs):
        tmp = Path(cmd[-1])
        task_dir = tmp / "dataset" / "domain" / "task-1" / "task_folder"
        task_dir.mkdir(parents=True, exist_ok=True)
        (task_dir / "TASK_INSTRUCTIONS.txt").write_text("instructions", encoding="utf-8")
        (tmp / "revision.json").write_text(json.dumps({"revision": "abc123"}), encoding="utf-8")

    def test_marker_failure_does_not_publish_unmarked_dataset(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "job-bench-eval"
            dest = repo / "dataset" / "main"
            with (
                mock.patch("harness2.install.config.jb_repo", return_value=repo),
                mock.patch("harness2.install.run", side_effect=self._fake_download),
                mock.patch("harness2.install.shutil.copy2", side_effect=OSError("disk full")),
            ):
                with self.assertRaises(OSError):
                    install.download_jobbench()

            self.assertFalse(dest.exists())

    def test_missing_revision_json_does_not_publish_unmarked_dataset(self):
        def no_revision(cmd, **_kwargs):
            tmp = Path(cmd[-1])
            task_dir = tmp / "dataset" / "domain" / "task-1" / "task_folder"
            task_dir.mkdir(parents=True, exist_ok=True)
            (task_dir / "TASK_INSTRUCTIONS.txt").write_text("instructions", encoding="utf-8")

        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "job-bench-eval"
            dest = repo / "dataset" / "main"
            with (
                mock.patch("harness2.install.config.jb_repo", return_value=repo),
                mock.patch("harness2.install.run", side_effect=no_revision),
            ):
                with self.assertRaises(FileNotFoundError):
                    install.download_jobbench()

            self.assertFalse(dest.exists())

    def test_successful_download_publishes_dataset_with_marker(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "job-bench-eval"
            dest = repo / "dataset" / "main"
            with (
                mock.patch("harness2.install.config.jb_repo", return_value=repo),
                mock.patch("harness2.install.run", side_effect=self._fake_download),
            ):
                install.download_jobbench()

            marker = dest / ".harness2-download.json"
            self.assertTrue(marker.is_file())
            self.assertEqual(json.loads(marker.read_text(encoding="utf-8")), {"revision": "abc123"})
            self.assertTrue((dest / "domain/task-1/task_folder/TASK_INSTRUCTIONS.txt").is_file())


if __name__ == "__main__":
    unittest.main()
