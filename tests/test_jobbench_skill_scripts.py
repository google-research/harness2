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

"""A JobBench OpenCode workspace holds every script a validated harness invokes.

The tree validator accepts a skill's own helper only when it is invoked as
`skills/<name>/scripts/<file>.py`, and OpenCode runs the agent with the workspace as its
working directory, so that path has to exist in the workspace.
"""

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from harness2.benchmarks import jb_opencode_runner as runner
from harness2.benchmarks.jobbench import render_opencode_tree
from harness2.core import tree as harness_tree
from harness2.substrate.opencode import OPENCODE_SURFACE

SKILL = (
    "---\nname: xlsx-check\ndescription: verify a written workbook\n---\n"
    "Run `python3 skills/xlsx-check/scripts/verify.py` before delivering.\n"
)

HARNESS = {
    "systemprompt.md": "You are a careful analyst.\n",
    "guardrails.md": (
        "- When a workbook deliverable is written, load the `xlsx-check` skill.\n"
        "- Run `python3 scripts/totals.py` to check the totals.\n"
    ),
    "skills/xlsx-check/SKILL.md": SKILL,
    "skills/xlsx-check/scripts/verify.py": 'print("verify ran")\n',
    "scripts/totals.py": '"""Check the totals."""\nprint("totals ran")\n',
}


class SkillScriptStagingTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.task_dir = self.root / "task_folder"
        self.task_dir.mkdir()
        (self.task_dir / "TASK_INSTRUCTIONS.txt").write_text("do the task\n")

    def stage(self, tree: dict[str, str]) -> Path:
        """Validate, render and stage `tree` the way a JobBench OpenCode rollout does."""
        harness_tree.validate(OPENCODE_SURFACE, tree)
        staged = harness_tree.write_tree(OPENCODE_SURFACE, tree, self.root / "staged")
        render_dir = self.root / "render"
        render_opencode_tree(staged, render_dir, {})
        workspace = self.root / "ws"
        runner._stage(self.task_dir, render_dir, workspace)
        return workspace

    def run_in(self, workspace: Path, script: str) -> str:
        done = subprocess.run(
            [sys.executable, script], cwd=workspace, capture_output=True, text=True, check=False
        )
        self.assertEqual(done.returncode, 0, done.stderr)
        return done.stdout.strip()

    def test_skill_helper_runs_by_the_path_its_skill_names(self):
        workspace = self.stage(HARNESS)

        self.assertEqual(
            self.run_in(workspace, "skills/xlsx-check/scripts/verify.py"), "verify ran"
        )
        self.assertEqual(self.run_in(workspace, "scripts/totals.py"), "totals ran")
        self.assertEqual(
            (workspace / ".opencode" / "skills" / "xlsx-check" / "SKILL.md").read_text(), SKILL
        )

    def test_skill_without_helpers_adds_no_skills_directory(self):
        tree = {k: v for k, v in HARNESS.items() if not k.startswith("skills/xlsx-check/scripts/")}
        tree["skills/xlsx-check/SKILL.md"] = SKILL.replace(
            "Run `python3 skills/xlsx-check/scripts/verify.py` before delivering.",
            "Open the workbook and check every sheet before delivering.",
        )
        workspace = self.stage(tree)

        self.assertFalse((workspace / "skills").exists())
        self.assertTrue((workspace / ".opencode" / "skills" / "xlsx-check" / "SKILL.md").is_file())


if __name__ == "__main__":
    unittest.main()
