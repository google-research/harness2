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

"""Atomic publication through the reference judge CLI with offline cached grades."""

import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from stat import S_IMODE
from unittest.mock import patch

from harness2 import config
from harness2.cli.judge import main
from harness2.core.schedule import Namespace, TaskResult, _write_summary


class BaselineJudgePublicationTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        self.enterContext(
            patch.multiple(
                config,
                RUNS=root,
                SOLVER_MODEL_OC="fixture/executor",
                IMPROVER_MODEL="fixture/improver",
                JUDGE_MODEL="fixture-judge",
            )
        )
        self.enterContext(
            patch.dict(
                os.environ,
                {
                    "HARNESS2_SOLVER_MODEL": "fixture/executor",
                    "HARNESS2_JUDGE_MODEL": "fixture-judge",
                },
            )
        )
        namespace = Namespace("lab", "oc", "agg", 1)
        runs = root / "lab" / "adapt"
        task_id = "contracts/task-1"
        task = namespace.task_dir(runs, task_id)
        task.mkdir(parents=True)
        run = root / "local-run"
        run.mkdir()
        self.score = run / "scores.json"
        _write_summary(
            task / "summary.json",
            TaskResult(
                task_id=task_id,
                domain="contracts",
                k=1,
                status="ok",
                modes={"agg": {"ok": True}},
                base=[{"label": "base1", "run_id": "reference-1", "run_dir": str(run)}],
            ),
        )
        self.output = runs / str(namespace) / "base_judged.json"

    def run_judge(self):
        return main(["--bench", "lab", "--k", "1", "--mode", "parallel", "--bases"])

    def score_run(self, passed):
        self.score.write_text(
            json.dumps({"n_passed": passed, "n_criteria": 2, "all_pass": passed == 2}),
            encoding="utf-8",
        )

    def prep_previous_grade(self):
        self.score_run(1)
        self.assertEqual(self.run_judge(), 0)
        previous = self.output.read_bytes()
        self.assertEqual(json.loads(previous)[0]["score"]["n_passed"], 1)
        self.score_run(2)
        return previous

    def test_short_write_keeps_previous_result_and_leaves_no_stage(self):
        previous = self.prep_previous_grade()
        self.output.chmod(0o600)
        self.addCleanup(os.umask, os.umask(0o022))
        before_files = set(self.output.parent.iterdir())
        staged_modes = []
        real_open = io.open

        class InterruptedWrite:
            def __init__(self, stream):
                self.stream = stream

            def __enter__(self):
                self.stream.__enter__()
                return self

            def __exit__(self, *exc):
                return self.stream.__exit__(*exc)

            def write(self, text):
                self.stream.write(text[:8])
                raise OSError("injected short write")

        def interrupt_publish(file, mode="r", *args, **kwargs):
            stream = real_open(file, mode, *args, **kwargs)
            if mode in {"w", "x"} and (
                isinstance(file, int) or Path(file).parent == self.output.parent
            ):
                staged_modes.append(S_IMODE(os.fstat(stream.fileno()).st_mode))
                return InterruptedWrite(stream)
            return stream

        with patch("io.open", side_effect=interrupt_publish):
            with self.assertRaisesRegex(OSError, "injected short write"):
                self.run_judge()

        self.assertEqual(staged_modes, [0o600])
        self.assertEqual(self.output.read_bytes(), previous)
        self.assertEqual(set(self.output.parent.iterdir()), before_files)

    def test_replace_error_cleans_stage_and_preserves_previous_result(self):
        previous = self.prep_previous_grade()
        before_files = set(self.output.parent.iterdir())

        with patch.object(Path, "replace", side_effect=OSError("injected replace failure")):
            with self.assertRaisesRegex(OSError, "injected replace failure"):
                self.run_judge()

        self.assertEqual(self.output.read_bytes(), previous)
        self.assertEqual(set(self.output.parent.iterdir()), before_files)
        self.assertEqual(self.run_judge(), 0)
        self.assertEqual(json.loads(self.output.read_bytes())[0]["score"]["n_passed"], 2)

    def test_successful_replacement_keeps_existing_mode_and_result_shape(self):
        old = self.prep_previous_grade()
        self.output.chmod(0o640)
        expected = json.loads(old)
        expected[0]["score"]["n_passed"] = 2
        expected[0]["score"]["all_pass"] = True
        self.assertEqual(self.run_judge(), 0)
        self.assertEqual(self.output.read_text(encoding="utf-8"), json.dumps(expected, indent=1))
        self.assertEqual(S_IMODE(self.output.stat().st_mode), 0o640)

    def test_first_write_uses_normal_file_permissions(self):
        control = self.output.with_suffix(".control")
        control.touch()
        self.score_run(1)
        self.assertEqual(self.run_judge(), 0)
        self.assertEqual(S_IMODE(self.output.stat().st_mode), S_IMODE(control.stat().st_mode))
