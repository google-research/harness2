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

"""WorkBuddy OpenAI-compatible routing: env resolution, route YAML, preflight."""

import contextlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from harness2 import config, install, preflight

ROOT = Path(__file__).resolve().parents[1]


def clean_env(**extra):
    env = {
        key: value
        for key, value in os.environ.items()
        if not key.startswith(
            ("HARNESS2_", "OPENAI", "OPENCODE", "GOOGLE_CLOUD", "GOOGLE_APPLICATION")
        )
    }
    env["PYTHONPATH"] = str(ROOT)
    env.update(extra)
    return env


class EnvResolutionTests(unittest.TestCase):
    def snapshot(self, **extra):
        code = (
            "import json; from harness2 import config; "
            "print(json.dumps({'solver_key': config.SOLVER_API_KEY, "
            "'judge_key': config.JUDGE_API_KEY, "
            "'vertex': config.wb_uses_vertex_routes(), "
            "'solver_name': config.wb_solver_model_name(), "
            "'max_jobs': config.WB_MAX_JOBS, 'max_trials': config.WB_MAX_TRIALS, "
            "'host_ip': config.wb_host_ip()}))"
        )
        result = subprocess.run(
            [sys.executable, "-c", code],
            cwd=ROOT,
            env=clean_env(**extra),
            capture_output=True,
            text=True,
            check=True,
        )
        return json.loads(result.stdout.strip().splitlines()[-1])

    def test_solver_key_fallback_and_vertex_default(self):
        vertex = {
            "HARNESS2_SOLVER_MODEL": "google-vertex/gemini-2.5-pro",
            "HARNESS2_JUDGE_MODEL": "gemini-2.5-pro",
        }
        snap = self.snapshot(**vertex)
        self.assertEqual(snap["solver_key"], "")
        self.assertEqual(snap["judge_key"], "")
        self.assertTrue(snap["vertex"])
        self.assertEqual(snap["solver_name"], "gemini-2.5-pro")
        self.assertEqual(snap["max_jobs"], {"oc": 1, "cx": 1})
        self.assertEqual(snap["max_trials"], {"oc": 2, "cx": 2})
        self.assertEqual(snap["host_ip"], "")

        snap = self.snapshot(
            **vertex,
            HARNESS2_SOLVER_BASE_URL="https://solver.example/v1",
            HARNESS2_JUDGE_BASE_URL="https://judge.example/v1",
        )
        self.assertFalse(snap["vertex"])

        snap = self.snapshot(**vertex, OPENAI_API_KEY="sk-openai-fallback")
        self.assertEqual(snap["solver_key"], "sk-openai-fallback")

        snap = self.snapshot(
            **vertex,
            OPENCODE_API_KEY="oc-fallback",
            OPENAI_API_KEY="sk-openai-fallback",
        )
        self.assertEqual(snap["solver_key"], "oc-fallback")

        snap = self.snapshot(
            **vertex,
            HARNESS2_SOLVER_API_KEY="primary-solver",
            OPENCODE_API_KEY="oc-fallback",
            OPENAI_API_KEY="sk-openai-fallback",
        )
        self.assertEqual(snap["solver_key"], "primary-solver")

    def test_custom_models_disable_vertex_routes_and_env_overrides(self):
        snap = self.snapshot(
            HARNESS2_SOLVER_MODEL="test-provider/solver-model",
            HARNESS2_JUDGE_MODEL="judge-model",
            HARNESS2_SOLVER_BASE_URL="https://solver.example/v1",
            HARNESS2_JUDGE_BASE_URL="https://judge.example/v1",
            HARNESS2_JUDGE_API_KEY="judge-key",
            HARNESS2_WB_MAX_JOBS="3",
            HARNESS2_WB_MAX_TRIALS="7",
            HARNESS2_WB_HOST_IP="203.0.113.5",
        )
        self.assertFalse(snap["vertex"])
        self.assertEqual(snap["solver_name"], "solver-model")
        self.assertEqual(snap["judge_key"], "judge-key")
        self.assertEqual(snap["max_jobs"], {"oc": 3, "cx": 3})
        self.assertEqual(snap["max_trials"], {"oc": 7, "cx": 7})
        self.assertEqual(snap["host_ip"], "203.0.113.5")

    def test_host_ip_auto_and_empty(self):
        with patch.object(config, "WB_HOST_IP", "auto"), patch.object(
            config, "_detect_host_ip", return_value="198.51.100.9"
        ):
            self.assertEqual(config.wb_host_ip(), "198.51.100.9")
        with patch.object(config, "WB_HOST_IP", ""):
            self.assertEqual(config.wb_host_ip(), "")
        with patch.object(config, "WB_HOST_IP", "203.0.113.5"):
            self.assertEqual(config.wb_host_ip(), "203.0.113.5")


class WorkBuddyModelsTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.wb = self.root / "workbuddy-bench"
        self.wb.mkdir()

    def _write(self, **config_attrs):
        defaults = {
            "wb_repo": self.wb,
            "VERTEX_PROJECT": "",
            "SOLVER_MODEL_OC": "",
            "JUDGE_MODEL": "",
            "SOLVER_BASE_URL": "",
            "JUDGE_BASE_URL": "",
            "SOLVER_API_KEY": "",
            "JUDGE_API_KEY": "",
        }
        defaults.update(config_attrs)
        with contextlib.ExitStack() as stack:
            for key, value in defaults.items():
                target = config.wb_repo if key == "wb_repo" else None
                if target is not None:
                    stack.enter_context(patch.object(config, key, return_value=value))
                else:
                    stack.enter_context(patch.object(config, key, value))
            install.workbuddy_models()
        solver = json.loads(
            (self.wb / "configs/models/harness2/solver.yaml").read_text(encoding="utf-8")
        )
        judge = json.loads(
            (self.wb / "configs/models/harness2/judge.yaml").read_text(encoding="utf-8")
        )
        return solver["model"], judge["model"]

    def test_vertex_payload_matches_upstream_shape(self):
        solver, judge = self._write(
            VERTEX_PROJECT="project-a",
            SOLVER_MODEL_OC="google-vertex/gemini-2.5-pro",
            JUDGE_MODEL="gemini-2.5-pro",
        )
        self.assertEqual(solver["name"], "google/gemini-2.5-pro")
        self.assertEqual(judge["name"], "google/gemini-2.5-pro")
        for route in (solver, judge):
            self.assertEqual(route["protocols"], ["openai"])
            self.assertEqual(route["backend_url_env"], "HARNESS2_WB_VERTEX_URL")
            self.assertEqual(
                route["backend_key_command"],
                "gcloud auth application-default print-access-token",
            )
            self.assertTrue(route["thought_signature_passback"])
        self.assertEqual(solver["params"]["max_output_tokens"], 64000)
        self.assertEqual(judge["params"]["max_output_tokens"], 16384)

    def test_custom_payload_uses_env_names_never_secrets(self):
        solver, judge = self._write(
            SOLVER_MODEL_OC="test-provider/solver-model",
            JUDGE_MODEL="judge-model",
            SOLVER_BASE_URL="https://solver.example/v1",
            JUDGE_BASE_URL="https://judge.example/v1",
            SOLVER_API_KEY="secret-solver-value",
            JUDGE_API_KEY="secret-judge-value",
        )
        self.assertEqual(
            solver,
            {
                "name": "solver-model",
                "protocols": ["openai"],
                "backend_url_env": "HARNESS2_SOLVER_BASE_URL",
                "backend_key_env": "HARNESS2_SOLVER_API_KEY",
            },
        )
        self.assertEqual(
            judge,
            {
                "name": "judge-model",
                "protocols": ["openai"],
                "backend_url_env": "HARNESS2_JUDGE_BASE_URL",
                "backend_key_env": "HARNESS2_JUDGE_API_KEY",
            },
        )
        written = (
            (self.wb / "configs/models/harness2/solver.yaml").read_text(encoding="utf-8")
            + (self.wb / "configs/models/harness2/judge.yaml").read_text(encoding="utf-8")
        )
        self.assertNotIn("secret-solver-value", written)
        self.assertNotIn("secret-judge-value", written)

    def test_custom_payload_requires_both_base_urls(self):
        for missing, message in (
            ({"SOLVER_BASE_URL": ""}, "HARNESS2_SOLVER_BASE_URL"),
            ({"JUDGE_BASE_URL": ""}, "HARNESS2_JUDGE_BASE_URL"),
        ):
            attrs = {
                "SOLVER_MODEL_OC": "test-provider/solver-model",
                "JUDGE_MODEL": "judge-model",
                "SOLVER_BASE_URL": "https://solver.example/v1",
                "JUDGE_BASE_URL": "https://judge.example/v1",
            }
            attrs.update(missing)
            with self.subTest(message=message), contextlib.ExitStack() as stack:
                for key, value in attrs.items():
                    stack.enter_context(patch.object(config, key, value))
                stack.enter_context(patch.object(config, "wb_repo", return_value=self.wb))
                with self.assertRaises(config.ConfigError) as raised:
                    install.workbuddy_models()
                self.assertIn(message, str(raised.exception))


class PreflightRoutingTests(unittest.TestCase):
    def check_routes(self, *, solver_model, judge_model, solver_base, judge_base,
                     solver_key, judge_key, project="", judge=True):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            wb = root / "workbuddy-bench"
            (root / "opencode" / "node_modules").mkdir(parents=True)
            commands = []

            def fake_run(cmd, **kwargs):
                commands.append([str(part) for part in cmd])
                return SimpleNamespace(returncode=0, stdout="", stderr="")

            adapter = SimpleNamespace(
                spec=SimpleNamespace(name="wb-code"),
                tasks=lambda: None,
                preflight=lambda: None,
            )
            attrs = {
                "DEPENDENCIES": root,
                "OPENCODE_DIR": root / "opencode",
                "THIRD_PARTY": root / "third_party",
                "VERTEX_PROJECT": project,
                "SOLVER_MODEL_OC": solver_model,
                "IMPROVER_MODEL": solver_model,
                "JUDGE_MODEL": judge_model,
                "SOLVER_BASE_URL": solver_base,
                "JUDGE_BASE_URL": judge_base,
                "SOLVER_API_KEY": solver_key,
                "JUDGE_API_KEY": judge_key,
            }
            with contextlib.ExitStack() as stack:
                for key, value in attrs.items():
                    stack.enter_context(patch.object(config, key, value))
                stack.enter_context(patch.object(config, "wb_repo", return_value=wb))
                stack.enter_context(
                    patch.object(config, "validate_models", lambda judge=False: None)
                )
                stack.enter_context(patch.object(preflight, "missing_runners", lambda: ""))
                stack.enter_context(
                    patch.object(preflight.OpencodeSubstrate, "preflight", lambda self: None)
                )
                stack.enter_context(patch.object(preflight.subprocess, "run", side_effect=fake_run))
                install.workbuddy_models()
                errors = preflight.check(adapter, judge=judge)
        return errors, commands

    def test_custom_routes_skip_adc_and_validate_keys(self):
        errors, commands = self.check_routes(
            solver_model="test-provider/solver-model",
            judge_model="judge-model",
            solver_base="https://solver.example/v1",
            judge_base="https://judge.example/v1",
            solver_key="solver-key",
            judge_key="judge-key",
        )
        self.assertEqual(errors, [])
        self.assertFalse(any("application-default" in " ".join(cmd) for cmd in commands))

        errors, commands = self.check_routes(
            solver_model="test-provider/solver-model",
            judge_model="judge-model",
            solver_base="https://solver.example/v1",
            judge_base="https://judge.example/v1",
            solver_key="",
            judge_key="judge-key",
        )
        self.assertTrue(any("HARNESS2_SOLVER_API_KEY" in error for error in errors))
        self.assertFalse(any("application-default" in " ".join(cmd) for cmd in commands))

    def test_vertex_routes_still_probe_adc(self):
        errors, commands = self.check_routes(
            solver_model="google-vertex/gemini-2.5-pro",
            judge_model="gemini-2.5-pro",
            solver_base="",
            judge_base="",
            solver_key="",
            judge_key="",
            project="project-a",
        )
        self.assertEqual(errors, [])
        self.assertTrue(any("application-default" in " ".join(cmd) for cmd in commands))
