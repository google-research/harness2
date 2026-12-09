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

import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from harness2.benchmarks import workbuddy as wb


class WorkBuddyJobConfigTests(unittest.TestCase):
    def test_simultaneous_runs_read_their_own_job_config(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            configs = root / "configs" / "jobs"
            configs.mkdir(parents=True)
            outputs = [root / "first", root / "second"]
            workers = threading.Barrier(2, timeout=10)
            reads = {}

            def launch(argv, **kwargs):
                slug = argv[argv.index("--job") + 1]

                class Job:
                    returncode = 0

                    def communicate(self, *, timeout):
                        workers.wait()
                        next_line = (configs / f"{slug}.yaml").read_text(encoding="utf-8")
                        reads[threading.get_ident()] = (slug, next_line)
                        workers.wait()
                        return "", ""

                return Job()

            def run(output):
                wb.run_batch(
                    wb.SUBSETS["office"],
                    "oc",
                    output,
                    "same-label",
                    ["same-task"],
                    None,
                    1,
                    done=lambda _task: False,
                )
                return reads[threading.get_ident()]

            # Each OS process has its own label lock and semaphore.
            with (
                patch.object(wb.config, "wb_repo", return_value=root),
                patch.object(wb, "_label_lock", side_effect=lambda _label: threading.Lock()),
                patch.dict(wb._slots, {"oc": threading.Semaphore(2)}),
                patch.object(wb.subprocess, "Popen", side_effect=launch),
                ThreadPoolExecutor(max_workers=2) as pool,
            ):
                results = list(pool.map(run, outputs))

            self.assertNotEqual(results[0][0], results[1][0])
            for output, (_, config) in zip(outputs, results, strict=True):
                self.assertIn(f"jobs_dir: {output}", config)
            self.assertEqual(list(configs.glob("*.yaml")), [])

    def test_failed_launch_cleans_up_its_config(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            configs = root / "configs" / "jobs"
            configs.mkdir(parents=True)
            with (
                patch.object(wb.config, "wb_repo", return_value=root),
                patch.object(wb.subprocess, "Popen", side_effect=OSError("launch failed")),
                self.assertRaisesRegex(OSError, "launch failed"),
            ):
                wb.run_batch(
                    wb.SUBSETS["office"],
                    "oc",
                    root / "output",
                    "failed",
                    ["task"],
                    None,
                    1,
                    done=lambda _task: False,
                )
            self.assertEqual(list(configs.glob("*.yaml")), [])
