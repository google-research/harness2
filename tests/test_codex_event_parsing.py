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

from harness2.substrate.codex import CodexSubstrate, final_message


class CodexEventParsingTests(unittest.TestCase):
    def test_event_keys_and_spacing_do_not_hide_evidence(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "events.jsonl"
            records = [
                "runner diagnostic",
                '{"type":',
                json.dumps({"metadata": "not a Codex event"}),
                json.dumps(
                    {
                        "type": "item.completed",
                        "item": {
                            "id": "command_1",
                            "type": "command_execution",
                            "command": "printf sample",
                            "aggregated_output": "sample",
                            "exit_code": 0,
                        },
                    },
                    sort_keys=True,
                ),
                '{ "type" : "turn.completed", "usage": {"input_tokens": 11} }',
                json.dumps(
                    {
                        "timestamp": "2026-12-10T00:00:00Z",
                        "type": "event_msg",
                        "payload": {"type": "agent_message", "message": "Analysis complete."},
                    },
                    sort_keys=True,
                ),
            ]
            path.write_text("\n".join(records), encoding="utf-8")

            text = CodexSubstrate().read_trajectory(path, obs_trunc=500, max_chars=4000)
            self.assertIn("[ACTION] shell: printf sample", text)
            self.assertIn("[OBSERVATION] sample", text)
            self.assertIn("tokens in=11", text)
            self.assertNotIn("runner diagnostic", text)
            self.assertNotIn("not a Codex event", text)
            self.assertEqual(final_message(path), "Analysis complete.")
