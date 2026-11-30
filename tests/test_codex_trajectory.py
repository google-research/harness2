# SPDX-License-Identifier: Apache-2.0

import json
import tempfile
import unittest
from pathlib import Path

from harness2.substrate.codex import CodexSubstrate


class CodexTrajectoryTests(unittest.TestCase):
    def test_custom_tool_call_and_output_in_session(self):
        patch = "*** Begin Patch\n*** Add File: note.txt\n+hello\n*** End Patch"
        result = "Success. Updated the following files:\nA note.txt"
        payloads = [
            {"type": "custom_tool_call", "call_id": "c1", "name": "apply_patch", "input": patch},
            {"type": "custom_tool_call_output", "call_id": "c1", "output": result},
            {
                "type": "message",
                "role": "assistant",
                "content": [{"type": "output_text", "text": "Done."}],
            },
        ]
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "rollout.jsonl"
            path.write_text(
                "\n".join(json.dumps({"type": "response_item", "payload": p}) for p in payloads),
                encoding="utf-8",
            )
            substrate = CodexSubstrate()
            rendered = substrate.read_trajectory(path, obs_trunc=1000, max_chars=10_000)
            self.assertEqual(
                rendered, f"[ACTION] apply_patch: {patch}\n[OBSERVATION] {result}\n[ASSISTANT] Done."
            )

            clipped = substrate.read_trajectory(path, args_trunc=3, obs_trunc=7, max_chars=10_000)
            self.assertIn("[ACTION] apply_patch: ***…", clipped)
            self.assertIn("[OBSERVATION] Success…", clipped)
