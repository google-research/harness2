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

"""Regressions for WorkBuddy deliverable allowlist and verifier-provenance quarantine."""

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from harness2.benchmarks import wb_render
from harness2.core import context


class WbRenderQuarantineTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.trial = self.root / "trial"
        self.office_dir = self.trial / "verifier" / "raw_artifacts"
        self.sec_dir = self.trial / "artifacts" / "logs" / "artifacts"
        self.office_dir.mkdir(parents=True)
        self.sec_dir.mkdir(parents=True)

    def test_sec_listing_withholds_verifier_files_and_matches_render(self):
        agent_body = "# Audit Report\n" + ("Validated finding. " * 16)
        (self.sec_dir / "report.md").write_text(agent_body, encoding="utf-8")
        (self.sec_dir / "judge_evidence_01.json").write_text('{"check": true}', encoding="utf-8")
        (self.sec_dir / "notes.txt").write_text(
            "verifier-owned summary of checks", encoding="utf-8"
        )
        nested = self.sec_dir / "judge_evidence"
        nested.mkdir()
        (nested / "trace.txt").write_text("internal trace", encoding="utf-8")

        expected_size = (self.sec_dir / "report.md").stat().st_size
        self.assertEqual(list(wb_render.render(self.trial, "sec")), ["report.md"])
        self.assertEqual(
            wb_render.listing(self.trial, "sec"),
            [f"report.md ({expected_size:,} bytes)"],
        )

    def test_sec_listing_enforces_admit_against_escaping_symlinks(self):
        score_path = self.trial / "verifier" / "score.json"
        score_path.parent.mkdir(parents=True, exist_ok=True)
        score_path.write_text('{"reward": 1.0}', encoding="utf-8")
        (self.sec_dir / "report.md").write_text("agent report", encoding="utf-8")

        link_path = self.sec_dir / "escaped_score.json"
        try:
            os.symlink(score_path, link_path)
        except (OSError, NotImplementedError) as exc:
            self.skipTest(f"symlinks unavailable in this environment: {exc}")

        with self.assertRaises(wb_render.RenderInputError):
            wb_render.listing(self.trial, "sec")

    def test_every_context_grader_verdict_marker_is_quarantined_by_name_and_body(self):
        (self.office_dir / "deliverable.md").write_text(
            "# Budget Summary\nNet total: 420.00\n", encoding="utf-8"
        )
        for index, marker in enumerate(context.GRADER_VERDICT_MARKERS):
            safe_name = marker.replace('"', "") if os.name == "nt" else marker
            (self.office_dir / f"artifact_{index}_{safe_name}.txt").write_text(
                "plain text without verdict body", encoding="utf-8"
            )
            (self.office_dir / f"body_{index}.txt").write_text(
                f"Header line\n{marker}: recorded by verifier\n", encoding="utf-8"
            )
        nested = self.office_dir / "judge_evidence" / "sub"
        nested.mkdir(parents=True)
        (nested / "clean_name.txt").write_text("nested verifier evidence", encoding="utf-8")

        rendered, withheld = wb_render.render_report(self.trial, "office")
        self.assertEqual(list(rendered), ["deliverable.md"])
        self.assertGreaterEqual(len(withheld), 2 * len(context.GRADER_VERDICT_MARKERS) + 1)

        staged = self.root / "context_check"
        (staged / "deliverables" / "base1").mkdir(parents=True)
        for name, body in rendered.items():
            safe = name.replace("/", "__") + ".txt"
            (staged / "deliverables" / "base1" / safe).write_text(body, encoding="utf-8")
        (staged / "flat.md").write_text(wb_render.flat_text(self.trial, "office"), encoding="utf-8")
        context.assert_no_grader_verdicts(staged)

    def test_standalone_cli_invocation_remains_import_free(self):
        (self.office_dir / "clean.md").write_text("clean content", encoding="utf-8")
        (self.office_dir / "deterministic_eval_result.json").write_text("{}", encoding="utf-8")

        proc = subprocess.run(
            [
                sys.executable,
                str(Path(wb_render.__file__).resolve()),
                str(self.trial),
                "office",
                "--report",
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn('"clean.md"', proc.stdout)
        self.assertIn("deterministic_eval_result.json", proc.stdout)

    def test_raw_files_and_body_chars_quarantine_nested_and_marker_binaries(self):
        (self.office_dir / "clean_model.xlsx").write_bytes(b"PK\x03\x04agent-workbook")
        (self.office_dir / "deterministic_eval_summary.xlsx").write_bytes(b"PK\x03\x04verifier")
        nested = self.office_dir / "judge_evidence"
        nested.mkdir(exist_ok=True)
        (nested / "audit.xlsx").write_bytes(b"PK\x03\x04nested-verifier")

        fake_rendered = {
            "clean_model.xlsx": "# Workbook: clean_model.xlsx\nR1: Revenue | 1200",
            "deterministic_eval_summary.xlsx": "# Workbook: deterministic_eval_summary.xlsx\nR1: ok",
            "judge_evidence/audit.xlsx": "# Workbook: audit.xlsx\nR1: internal rubric",
        }
        with patch.object(wb_render, "_render_binaries", return_value=fake_rendered):
            raw = wb_render.raw_files(self.trial, "office")
            chars = wb_render.body_chars(self.trial, "office")

        self.assertEqual([rel for rel, _path in raw], ["clean_model.xlsx"])
        self.assertEqual(chars, len(fake_rendered["clean_model.xlsx"].strip()))


if __name__ == "__main__":
    unittest.main()
