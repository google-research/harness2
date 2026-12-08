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

"""WorkBuddy scoring distinguishes interrupted rollouts from earned zeros."""

import json
import tempfile
import unittest
from pathlib import Path

from harness2.benchmarks.workbuddy import WbAdapter


class WorkBuddyScoringTests(unittest.TestCase):
    def test_provider_error_with_partial_artifact_is_ungraded(self):
        with tempfile.TemporaryDirectory() as temporary:
            run_dir = Path(temporary)
            artifacts = run_dir / "verifier" / "raw_artifacts"
            artifacts.mkdir(parents=True)
            (artifacts / "draft.txt").write_text("Partially prepared draft material. " * 10)
            (artifacts.parent / "score.json").write_text(json.dumps({"reward": 0}))
            adapter = WbAdapter("office")
            trajectory = adapter.trajectory_path(run_dir)
            trajectory.parent.mkdir()
            trajectory.write_text(json.dumps({"type": "error", "error": {"message": "unavailable"}}))

            self.assertTrue(adapter.delivered(run_dir))
            self.assertIsNone(adapter.score(run_dir, "office-task"))

            trajectory.write_text(json.dumps({"type": "step_finish"}))
            complete = adapter.score(run_dir, "office-task")
            self.assertIsNotNone(complete)
            self.assertEqual(complete["n_passed"], 0)
            self.assertEqual(complete["n_criteria"], 100)
