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

"""Pi substrate: surface, materialise, argv contract, trajectory renderer, proposer channel."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from harness2 import config
from harness2.core import prompts, tree
from harness2.core.proposer import Proposer, _pi_cost, _pi_stdout
from harness2.core.spec import ChannelSpec, resolve_channel_model
from harness2.substrate.pi import (
    PI_SURFACE,
    PiSubstrate,
    cost_usd,
    final_message,
    parse_events,
    render_events,
)


def _good_tree() -> dict[str, str]:
    return {
        "AGENTS.md": "Follow the task. When reconciling invoices, load the `reconcile` skill.\n",
        ".pi/skills/reconcile/SKILL.md": (
            "---\nname: reconcile\ndescription: Reconcile two records\n---\n\nDo it carefully.\n"
        ),
        ".pi/agents/reader.md": (
            "---\nname: reader\ndescription: reads documents\n---\n\nReturn a table.\n"
        ),
        "scripts/helper.py": "print('ok')\n",
        ".pi/extensions/guard.ts": (
            "export default function (pi) {\n"
            '  pi.on("tool_call", async () => undefined);\n}\n'
        ),
    }


def _stream() -> list[dict]:
    return [
        {"type": "session", "version": 3, "id": "s", "cwd": "/w"},
        {"type": "agent_start"},
        {"type": "turn_start"},
        {"type": "message_end", "message": {"role": "user", "content": "Make hello.txt"}},
        {
            "type": "message_end",
            "message": {
                "role": "assistant",
                "content": [{"type": "toolCall", "id": "c1", "name": "bash", "arguments": {}}],
                "stopReason": "toolUse",
                "usage": {"cost": {"total": 0.0002}},
            },
        },
        {
            "type": "tool_execution_start",
            "toolName": "bash",
            "args": {"command": "printf 'HELLO\\n' > hello.txt"},
        },
        {
            "type": "tool_execution_end",
            "toolName": "bash",
            "result": {
                "content": [{"type": "text", "text": "HELLO\n"}],
                "structuredContent": {"output": "HELLO\n", "exit_code": 0},
            },
            "isError": False,
        },
        {
            "type": "message_end",
            "message": {
                "role": "assistant",
                "content": [{"type": "text", "text": "DONE"}],
                "stopReason": "stop",
                "usage": {"cost": {"total": 0.00003}},
            },
        },
        {"type": "turn_end"},
        {"type": "agent_end"},
        {"type": "agent_settled", "aborted": False},
    ]


class PiSurfaceTests(unittest.TestCase):
    def test_good_tree_validates_and_census(self):
        census = tree.validate(PI_SURFACE, _good_tree(), allow_subagents=True)
        self.assertEqual(census["skills"], 1)
        self.assertEqual(census["sub_agents"], 1)
        self.assertEqual(census["scripts"], 1)
        self.assertEqual(census["plugins"], 1)

    def test_editable_paths(self):
        ok = [
            "AGENTS.md",
            ".pi/skills/reconcile/SKILL.md",
            ".pi/skills/reconcile/scripts/run.py",
            ".pi/agents/reader.md",
            "scripts/helper.py",
            ".pi/extensions/guard.ts",
        ]
        for rel in ok:
            self.assertTrue(tree.is_allowed(PI_SURFACE, rel), rel)
        bad = [
            ".pi/extensions/sub/guard.ts",
            ".pi/agents/nested/reader.md",
            "sub_agents/reader/AGENT.md",
            "systemprompt.md",
            "skills/x/SKILL.md",
            "../AGENTS.md",
        ]
        for rel in bad:
            self.assertFalse(tree.is_allowed(PI_SURFACE, rel), rel)
        self.assertEqual(tree.subagent_rel(PI_SURFACE, "reader"), ".pi/agents/reader.md")

    def test_validation_rejects_pi_pitfalls(self):
        cases = {}
        t = _good_tree()
        t[".pi/skills/reconcile/SKILL.md"] = "---\nname: reconcile\n---\n\nNo description.\n"
        cases["skill without description"] = t
        t = _good_tree()
        t[".pi/skills/reconcile/SKILL.md"] = (
            "---\nname: other\ndescription: Reconcile two records\n---\n\nBody.\n"
        )
        cases["skill name overrides dir"] = t
        t = _good_tree()
        t["AGENTS.md"] = "Follow the task.\n"
        cases["untriggered skill"] = t
        t = _good_tree()
        t[".pi/agents/reader.md"] = "---\ndescription: reads documents\n---\n\nBody.\n"
        cases["subagent without name"] = t
        t = _good_tree()
        t[".pi/agents/reader.md"] = "---\nname: reader\n---\n\nBody.\n"
        cases["subagent without description"] = t
        t = _good_tree()
        t["AGENTS.md"] = ""
        t.pop(".pi/skills/reconcile/SKILL.md")
        cases["empty always-on"] = t
        t = _good_tree()
        t["scripts/broken.py"] = "def (:\n"
        cases["bad script"] = t
        for name, bad in cases.items():
            with self.subTest(name=name):
                with self.assertRaises(ValueError):
                    tree.validate(PI_SURFACE, bad, allow_subagents=True)

    def test_subagents_refused_when_not_allowed(self):
        with self.assertRaises(ValueError):
            tree.validate(PI_SURFACE, _good_tree(), allow_subagents=False)

    def test_write_read_round_trip(self):
        with tempfile.TemporaryDirectory() as td:
            d = tree.write_tree(PI_SURFACE, _good_tree(), Path(td) / "h")
            got = tree.read_tree(PI_SURFACE, d)
            self.assertEqual(got, _good_tree())
            # README stubs are present on disk but excluded from the tree.
            self.assertTrue((d / ".pi/extensions/README.md").is_file())
            self.assertNotIn(".pi/extensions/README.md", got)


class PiSubstrateTests(unittest.TestCase):
    def test_materialise_stages_workspace_entries(self):
        with tempfile.TemporaryDirectory() as td:
            src = tree.write_tree(PI_SURFACE, _good_tree(), Path(td) / "h")
            spec = type("S", (), {"install_mode": "workspace_pi"})()
            install = PiSubstrate().materialise(src, spec, {})
            self.assertTrue((install.staging_dir / "AGENTS.md").is_file())
            self.assertTrue((install.staging_dir / ".pi" / "extensions" / "guard.ts").is_file())
            self.assertTrue((install.staging_dir / "scripts" / "helper.py").is_file())
            self.assertEqual(install.extras["install_mode"], "workspace_pi")
            self.assertTrue(install.fingerprint)
            # Wrong install mode and non-trees are rejected.
            with self.assertRaises(ValueError):
                PiSubstrate().materialise(src, type("S", (), {"install_mode": "codex_root"})(), {})
            with self.assertRaises(ValueError):
                PiSubstrate().materialise(Path(td) / "missing", spec, {})

    def test_exec_argv_is_hermetic_and_explicit(self):
        with tempfile.TemporaryDirectory() as td:
            ws = tree.write_tree(PI_SURFACE, _good_tree(), Path(td) / "ws")
            argv = PiSubstrate().exec_argv("do the task", ws, "opencode-go/deepseek-v4.1-flash")
        joined = " ".join(argv)
        for flag in (
            "--mode json",
            "-p",
            "--no-session",
            "--no-mcp",
            "--offline",
            "--no-extensions",
            "--no-skills",
            "--no-context-files",
            "--no-prompt-templates",
            "--no-themes",
            "--model opencode-go/deepseek-v4.1-flash",
        ):
            self.assertIn(flag, joined)
        self.assertIn("--append-system-prompt", argv)
        self.assertIn(str(ws / "AGENTS.md"), argv)
        self.assertIn("--skill", argv)
        self.assertIn(str(ws / ".pi/skills/reconcile"), argv)
        self.assertIn("-e", argv)
        self.assertIn(str(ws / ".pi/extensions/guard.ts"), argv)
        self.assertEqual(argv[-2:], ["--", "do the task"])
        self.assertNotIn("--thinking", argv)

    def test_execute_requires_launcher(self):
        with self.assertRaises(RuntimeError):
            PiSubstrate().execute("t", None, ["r"], 10)

    def test_preflight_checks_pi_binary(self):
        with patch.object(config, "PI_BIN", "/nonexistent/pi-bin-xyz"):
            with self.assertRaises(RuntimeError) as ctx:
                PiSubstrate().preflight()
        self.assertIn("pi CLI not found", str(ctx.exception))

    def test_preflight_passes_on_installed_pi(self):
        import shutil

        if not shutil.which(config.PI_BIN):
            self.skipTest("pi CLI not installed on this machine")
        PiSubstrate().preflight()


class PiTrajectoryTests(unittest.TestCase):
    def test_parse_and_render_stream(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "events.jsonl"
            p.write_text("\n".join(json.dumps(e) for e in _stream()) + "\nnot json\n")
            self.assertEqual(len(parse_events(p)), len(_stream()))
            rendered = render_events(p, obs_trunc=2000, max_chars=100000)
            self.assertIn("[USER] Make hello.txt", rendered)
            self.assertIn("[ACTION] bash: printf 'HELLO\\n' > hello.txt", rendered)
            self.assertIn("[OBSERVATION] HELLO", rendered)
            self.assertIn("[ASSISTANT] DONE", rendered)
            self.assertNotIn("[OBSERVATION ERROR]", rendered)
            self.assertEqual(final_message(p), "DONE")
            self.assertAlmostEqual(cost_usd(p), 0.00023, places=6)

    def test_tool_error_and_assistant_error(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "events.jsonl"
            events = [
                {
                    "type": "tool_execution_end",
                    "toolName": "bash",
                    "result": {
                        "content": [{"type": "text", "text": "boom"}],
                        "structuredContent": {"exit_code": 2},
                    },
                    "isError": True,
                },
                {
                    "type": "message_end",
                    "message": {
                        "role": "assistant",
                        "content": [],
                        "stopReason": "error",
                        "errorMessage": "529 overloaded",
                    },
                },
                {"type": "error", "error": {"name": "X", "data": {"message": "boom event"}}},
            ]
            p.write_text("\n".join(json.dumps(e) for e in events) + "\n")
            rendered = render_events(p, obs_trunc=500, max_chars=100000)
            self.assertIn("[OBSERVATION ERROR] boom | exit_code=2", rendered)
            self.assertIn("[ERROR] 529 overloaded", rendered)
            self.assertIn("[ERROR] boom event", rendered)

    def test_empty_stream_placeholder(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "events.jsonl"
            p.write_text("")
            self.assertEqual(
                render_events(p, obs_trunc=100, max_chars=100), "(no parseable events in trajectory)"
            )


class PiProposerChannelTests(unittest.TestCase):
    def test_channel_resolution(self):
        spec = resolve_channel_model("pi", "opencode-go/deepseek-v4.1-flash")
        self.assertEqual(spec.kind, "pi")
        self.assertEqual(spec.model, "opencode-go/deepseek-v4.1-flash")
        with self.assertRaises(ValueError):
            resolve_channel_model("pi", "bare-model-without-provider")

    def test_stdout_and_cost_parsing(self):
        raw = "\n".join(json.dumps(e) for e in _stream())
        text, err = _pi_stdout(raw)
        self.assertEqual(text, "DONE")
        self.assertEqual(err, "")
        self.assertAlmostEqual(_pi_cost(raw), 0.00023, places=6)

    def test_stdout_error_event(self):
        raw = json.dumps(
            {
                "type": "message_end",
                "message": {"role": "assistant", "content": [], "stopReason": "error",
                            "errorMessage": "401 no key"},
            }
        )
        text, err = _pi_stdout(raw)
        self.assertEqual(text, "")
        self.assertIn("401 no key", err)

    def test_pi_channel_invocation_with_stubbed_process(self):
        usage_msg = {
            "type": "message_end",
            "message": {
                "role": "assistant",
                "content": [{"type": "text", "text": "the answer"}],
                "stopReason": "stop",
                "usage": {"cost": {"total": 0.01}},
            },
        }
        fake = type(
            "R",
            (),
            {
                "stdout": json.dumps(usage_msg) + "\n",
                "stderr": "",
                "returncode": 0,
            },
        )()
        prop = Proposer(spec=ChannelSpec(kind="pi", model="opencode-go/deepseek-v4.1-flash"))
        with tempfile.TemporaryDirectory() as td:
            with patch("harness2.core.proposer.subprocess.run", return_value=fake) as run:
                text, cost, err = prop._pi(Path(td), "do the mission", "system text", 60)
                argv = run.call_args.kwargs.get("argv") or run.call_args.args[0]
                kwargs = run.call_args.kwargs
            self.assertEqual((text, cost, err), ("the answer", 0.01, ""))
            self.assertIn("--mode", argv)
            self.assertIn("json", argv)
            self.assertIn("--no-skills", argv)
            self.assertIn("--append-system-prompt", argv)
            self.assertIn(str(Path(td) / "SYSTEM.md"), argv)
            self.assertIn("--thinking", argv)
            self.assertEqual(kwargs.get("input"), "do the mission")
            self.assertTrue((Path(td) / "SYSTEM.md").is_file())

    def test_pi_env_keeps_provider_keys(self):
        prop = Proposer(spec=ChannelSpec(kind="pi", model="openai/gpt-x"))
        with patch.dict(
            "os.environ", {"OPENAI_API_KEY": "k", "GITHUB_TOKEN": "secret"}, clear=False
        ):
            env = prop.env()
        self.assertEqual(env.get("OPENAI_API_KEY"), "k")
        self.assertNotIn("GITHUB_TOKEN", env)


class PiWiringTests(unittest.TestCase):
    def test_jobbench_pi_adapter_wiring(self):
        from harness2.benchmarks import jobbench

        spec = jobbench.make_spec("pi")
        self.assertEqual(spec.install_mode, "workspace_pi")
        self.assertTrue(spec.allow_subagents)
        adapter = jobbench.JobBenchAdapter(substrate="pi", store_root=Path("/tmp/jb-store"))
        self.assertEqual(adapter.substrate.name, "pi")
        self.assertIsInstance(adapter.substrate, PiSubstrate)
        base = adapter.base_harness()
        self.assertTrue((base / "AGENTS.md").is_file())
        self.assertIsInstance(tree.read_tree(PI_SURFACE, base), dict)
        self.assertTrue(tree.is_tree(PI_SURFACE, base))
        self.assertIn(".pi/extensions/subagent.ts", tree.read_tree(PI_SURFACE, base))

    def test_lab_and_workbuddy_reject_pi(self):
        from harness2.benchmarks import lab, workbuddy

        with self.assertRaises(ValueError) as ctx:
            lab.lab_spec("pi")
        self.assertIn("not implemented for LAB", str(ctx.exception))
        with self.assertRaises(ValueError) as ctx:
            workbuddy.spec_for("office", "pi")
        self.assertIn("not implemented for WorkBuddy", str(ctx.exception))

    def test_pi_prompt_surface_exists(self):
        st = prompts._st("pi")
        self.assertIn("WHAT YOU CAN CHANGE", st.surface_md)
        self.assertIn(".pi/extensions/", st.surface_md)
        self.assertIn("pi", prompts._SURFACE_TEXTS)
        self.assertTrue(st.tts_surface)


if __name__ == "__main__":
    unittest.main()
