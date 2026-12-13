# SPDX-License-Identifier: Apache-2.0

"""Unicode line separators inside a JSON string are part of the event."""

import json
import tempfile
import unittest
from pathlib import Path

from harness2.benchmarks.workbuddy import WbAdapter
from harness2.core.proposer import _opencode_cost, _opencode_stdout
from harness2.substrate.codex import final_message


def stream(*events):
    return "\r\n".join(json.dumps(event, ensure_ascii=False) for event in events)


class JsonlBoundaryTests(unittest.TestCase):
    def test_codex_last_message(self):
        def message(text):
            return {"type": "item.completed", "item": {"type": "agent_message", "text": text}}

        with tempfile.TemporaryDirectory() as tmp:
            run = Path(tmp)
            adapter = WbAdapter(substrate="cx")
            path = adapter.trajectory_path(run)
            path.parent.mkdir()
            for sep in ("\x85", "\u2028", "\u2029"):
                with self.subTest(separator=repr(sep)):
                    answer = f"first{sep}second"
                    path.write_bytes(stream(message("earlier"), message(answer)).encode())
                    self.assertEqual(final_message(path), answer)
                    self.assertIn(answer, adapter.trajectory(run, obs_trunc=500))

    def test_opencode_reply_and_step_cost(self):
        answer = "before\u2028after"
        raw = stream(
            {"type": "text", "part": {"type": "text", "text": answer}},
            {"type": "step_finish", "part": {"type": "step-finish", "cost": 0.25, "note": answer}},
        )
        self.assertEqual(_opencode_stdout(raw), (answer, ""))
        self.assertEqual(_opencode_cost(raw), 0.25)

    def test_terminal_error_without_a_delivery_is_not_a_score(self):
        with tempfile.TemporaryDirectory() as tmp:
            run = Path(tmp)
            adapter = WbAdapter(substrate="oc")
            path = adapter.trajectory_path(run)
            path.parent.mkdir()
            (run / "verifier").mkdir()
            (run / "verifier/score.json").write_text('{"reward":0}', encoding="utf-8")
            error = "provider\u2029unavailable"
            path.write_bytes(stream({"type": "error", "error": {"message": error}}).encode())
            self.assertIn(error, adapter.trajectory(run, obs_trunc=500))
            self.assertIsNone(adapter.score(run, "task"))
