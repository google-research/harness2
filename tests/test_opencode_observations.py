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

import json
import tempfile
import unittest
from pathlib import Path

from harness2.substrate.opencode import render_events


class OpencodeObservationTests(unittest.TestCase):
    def test_render_outputs_that_are_present_but_falsy(self):
        parts = [
            {"tool": "silent_command", "state": {"status": "completed", "output": ""}},
            {"tool": "check_count", "state": {"status": "completed", "result": 0}},
            {"tool": "check_flag", "state": {"status": "completed", "output": False}},
            {"tool": "running_command", "state": {"status": "running"}},
        ]
        events = [{"type": "tool_use", "part": part} for part in parts]
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "trajectory.jsonl"
            path.write_text("\n".join(map(json.dumps, events)), encoding="utf-8")
            rendered = render_events(path, obs_trunc=200, max_chars=5000)

        self.assertEqual(
            rendered.splitlines(),
            [
                "[ACTION] silent_command()",
                "[OBSERVATION] (empty output)",
                "[ACTION] check_count()",
                "[OBSERVATION] 0",
                "[ACTION] check_flag()",
                "[OBSERVATION] False",
                "[ACTION] running_command()",
            ],
        )
