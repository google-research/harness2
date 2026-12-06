# Copyright 2026 Google LLC
# SPDX-License-Identifier: Apache-2.0

"""Offline regressions for judging and reporting across task summaries."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from harness2.core.schedule import Namespace


class TaskSummaryConsumerTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.namespace = self.root / "lab" / "adapt" / str(Namespace("lab", "oc", "agg", 1))
        rollout = self.root / "cached-rollout"
        rollout.mkdir()
        score = {"n_passed": 1, "n_criteria": 1, "all_pass": True}
        (rollout / "scores.json").write_text(json.dumps(score), encoding="utf-8")
        selection = {
            "ok": True,
            "task_id": "contracts/healthy",
            "arm": "agg",
            "k": 1,
            "chosen_run_dir": str(rollout),
            "chosen_label": "agg1",
            "chosen_run_id": "healthy/agg1",
        }
        summary = {
            "task_id": selection["task_id"],
            "arms": {"agg": {"stages": [{"usd": 0.5}]}},
            "base": ["old-base", {"label": "base1", "run_id": "base1", "run_dir": str(rollout)}],
            "selections": {"agg": selection},
        }
        self.write_summary("z-healthy", json.dumps(summary).encode("utf-8"))
        self.write_summary("empty", b"{}")
        self.bad_paths = [
            self.write_summary(name, payload)
            for name, payload in (
                ("array", b"[]"),
                ("null", b"null"),
                ("string", b'"incomplete"'),
                ("truncated", b"{"),
                ("encoding", b'"\xff"'),
            )
        ]

    def write_summary(self, task, payload):
        path = self.namespace / task / "summary.json"
        path.parent.mkdir(parents=True)
        path.write_bytes(payload)
        return path

    def run_cell(self, module, *flags):
        env = {key: os.environ[key] for key in ("PATH", "LANG", "LC_ALL") if key in os.environ}
        env.update(
            HARNESS2_RUNS_DIR=str(self.root),
            HARNESS2_SOLVER_MODEL="fixture/executor",
            HARNESS2_JUDGE_MODEL="fixture-judge",
            PYTHONDONTWRITEBYTECODE="1",
        )
        result = subprocess.run(
            [sys.executable, "-m", module, "--bench", "lab", "--modes", "parallel", *flags],
            env=env,
            capture_output=True,
            text=True,
            timeout=20,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        for path in self.bad_paths:
            self.assertIn(f"skipping unreadable {path}:", result.stdout)
        empty = self.namespace / "empty" / "summary.json"
        self.assertNotIn(f"skipping unreadable {empty}:", result.stdout)
        return result.stdout

    def test_selected_judge_skips_malformed_siblings(self):
        stdout = self.run_cell("harness2.cli.judge")
        self.assertIn("1 row(s), 1 graded", stdout)
        [row] = json.loads((self.namespace / "judged.json").read_text(encoding="utf-8"))
        self.assertEqual((row["task_id"], row["n_passed"]), ("contracts/healthy", 1))

    def test_reference_judge_skips_malformed_siblings(self):
        stdout = self.run_cell("harness2.cli.judge", "--bases")
        self.assertIn("1 reference execution(s) predate run-directory recording", stdout)
        [row] = json.loads((self.namespace / "base_judged.json").read_text(encoding="utf-8"))
        self.assertEqual((row["task"], row["score"]["n_passed"]), ("contracts/healthy", 1))

    def test_report_skips_malformed_siblings_and_counts_legacy_mode_spend(self):
        judged = [
            {
                "task_id": "contracts/healthy",
                "mode": "agg",
                "k": 1,
                "label": "agg1",
                "run_id": "healthy/agg1",
                "chosen_is_base": False,
                "n_passed": 1,
                "n_criteria": 1,
                "all_pass": True,
            }
        ]
        (self.namespace / "judged.json").write_text(json.dumps(judged), encoding="utf-8")
        stdout = self.run_cell("harness2.cli.report")
        self.assertIn("n=  1 | partial 100.00%", stdout)
        self.assertIn("$0.50", stdout)


if __name__ == "__main__":
    unittest.main()
