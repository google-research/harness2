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

"""WorkBuddy batch environment, proxy port allocation, and host-IP resolution."""

import os
import unittest
from unittest.mock import patch

from harness2 import config
from harness2.benchmarks import workbuddy


class ProxyPortTests(unittest.TestCase):
    def test_skips_busy_ports_and_wraps_in_non_ephemeral_range(self):
        with (
            patch.object(workbuddy, "_PROXY_PORT_NEXT", 29999),
            patch.object(
                workbuddy,
                "_proxy_port_available",
                side_effect=lambda port: port == 20000,
            ),
        ):
            self.assertEqual(workbuddy._allocate_proxy_port(), 20000)
            self.assertEqual(workbuddy._PROXY_PORT_NEXT, 20001)

        with (
            patch.object(workbuddy, "_PROXY_PORT_NEXT", 20000),
            patch.object(
                workbuddy, "_proxy_port_available", side_effect=lambda port: port == 20005
            ),
        ):
            self.assertEqual(workbuddy._allocate_proxy_port(), 20005)
            self.assertEqual(workbuddy._PROXY_PORT_NEXT, 20006)

    def test_reports_exhaustion_of_the_whole_range(self):
        with (
            patch.object(workbuddy, "_PROXY_PORT_NEXT", 20000),
            patch.object(workbuddy, "_proxy_port_available", return_value=False),
        ):
            with self.assertRaises(RuntimeError):
                workbuddy._allocate_proxy_port()
            self.assertEqual(workbuddy._PROXY_PORT_NEXT, 20000)


class BatchEnvTests(unittest.TestCase):
    def test_vertex_mode_strips_provider_keys_and_keeps_adc_environment(self):
        host = {
            "HARNESS2_JUDGE_API_KEY": "secret-judge",
            "HARNESS2_SOLVER_API_KEY": "secret-solver",
            "OPENAI_API_KEY": "sk-openai",
            "OPENCODE_API_KEY": "oc-key",
            "HARNESS2_WB_BLOCK_PUBLIC_FORGES": "1",
        }
        with (
            patch.dict(os.environ, host, clear=False),
            patch.object(config, "SOLVER_MODEL_OC", "google-vertex/gemini-2.5-pro"),
            patch.object(config, "JUDGE_MODEL", "gemini-2.5-pro"),
            patch.object(config, "SOLVER_BASE_URL", ""),
            patch.object(config, "JUDGE_BASE_URL", ""),
            patch.object(config, "SOLVER_API_KEY", "secret-solver"),
            patch.object(config, "JUDGE_API_KEY", "secret-judge"),
            patch.object(config, "WB_HOST_IP", ""),
            patch.object(workbuddy, "_allocate_proxy_port", return_value=20042),
        ):
            env = workbuddy._batch_env()
        self.assertEqual(env["PROXY_PORT"], "20042")
        self.assertEqual(env["NO_FORCE_BUILD"], "1")
        self.assertEqual(env["HARNESS2_WB_BLOCK_PUBLIC_FORGES"], "1")
        for key in ("HARNESS2_JUDGE_API_KEY", "HARNESS2_SOLVER_API_KEY", "OPENAI_API_KEY"):
            self.assertNotIn(key, env)
        self.assertNotIn("HARNESS2_SOLVER_BASE_URL", env)
        self.assertNotIn("HARNESS2_JUDGE_BASE_URL", env)
        self.assertNotIn("HARNESS2_WB_HOST_IP", env)

    def test_custom_mode_keeps_canonical_proxy_keys_and_resolves_host_ip(self):
        host = {
            "HARNESS2_JUDGE_API_KEY": "secret-judge",
            "OPENAI_API_KEY": "sk-openai-fallback",
            "OPENCODE_API_KEY": "oc-fallback",
        }
        with (
            patch.dict(os.environ, host, clear=False),
            patch.object(config, "SOLVER_MODEL_OC", "test-provider/solver-model"),
            patch.object(config, "JUDGE_MODEL", "judge-model"),
            patch.object(config, "SOLVER_BASE_URL", "https://solver.example/v1"),
            patch.object(config, "JUDGE_BASE_URL", "https://judge.example/v1"),
            patch.object(config, "SOLVER_API_KEY", "sk-openai-fallback"),
            patch.object(config, "JUDGE_API_KEY", "secret-judge"),
            patch.object(config, "WB_HOST_IP", "auto"),
            patch.object(config, "_detect_host_ip", return_value="198.51.100.9"),
            patch.object(workbuddy, "_allocate_proxy_port", return_value=20043),
        ):
            env = workbuddy._batch_env()
        self.assertEqual(env["PROXY_PORT"], "20043")
        self.assertEqual(env["HARNESS2_SOLVER_API_KEY"], "sk-openai-fallback")
        self.assertEqual(env["HARNESS2_JUDGE_API_KEY"], "secret-judge")
        self.assertEqual(env["HARNESS2_SOLVER_BASE_URL"], "https://solver.example/v1")
        self.assertEqual(env["HARNESS2_JUDGE_BASE_URL"], "https://judge.example/v1")
        self.assertEqual(env["HARNESS2_WB_HOST_IP"], "198.51.100.9")
        self.assertNotIn("OPENAI_API_KEY", env)
