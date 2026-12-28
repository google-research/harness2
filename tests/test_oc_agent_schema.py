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

"""oc_agent opencode.json schema: output limit fallback and proxy key isolation."""

import asyncio
import base64
import importlib.util
import json
import sys
import types
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
OC_AGENT = ROOT / "third_party/wb_runner/agents/oc_agent.py"


def load_oc_agent():
    def package(name):
        module = types.ModuleType(name)
        module.__path__ = []
        return module

    harbor = package("harbor")
    agents = package("harbor.agents")
    installed = package("harbor.agents.installed")
    installed_base = types.ModuleType("harbor.agents.installed.base")
    installed_base.BaseInstalledAgent = type("BaseInstalledAgent", (), {})
    environments = package("harbor.environments")
    environments_base = types.ModuleType("harbor.environments.base")
    environments_base.BaseEnvironment = type("BaseEnvironment", (), {})
    models = package("harbor.models")
    agent = package("harbor.models.agent")
    context = types.ModuleType("harbor.models.agent.context")
    context.AgentContext = type("AgentContext", (), {})
    trajectories = package("harbor.models.trajectories")
    traj_imports = {
        "agent": ["Agent"],
        "final_metrics": ["FinalMetrics"],
        "metrics": ["Metrics"],
        "step": ["Step"],
        "tool_call": ["ToolCall"],
        "trajectory": ["Trajectory"],
    }
    modules = {
        "harbor": harbor,
        "harbor.agents": agents,
        "harbor.agents.installed": installed,
        "harbor.agents.installed.base": installed_base,
        "harbor.environments": environments,
        "harbor.environments.base": environments_base,
        "harbor.models": models,
        "harbor.models.agent": agent,
        "harbor.models.agent.context": context,
        "harbor.models.trajectories": trajectories,
    }
    for name, class_names in traj_imports.items():
        module = types.ModuleType(f"harbor.models.trajectories.{name}")
        for class_name in class_names:
            setattr(module, class_name, type(class_name, (), {}))
        modules[module.__name__] = module
    for package_name in ("workbuddy_bench", "workbuddy_bench.agents"):
        modules[package_name] = package(package_name)
    user_module = types.ModuleType("workbuddy_bench.agents._agent_user")
    async def ensure_agent_user(*args, **kwargs):
        return None
    user_module.ensure_agent_user = ensure_agent_user
    modules["workbuddy_bench.agents._agent_user"] = user_module

    with patch.dict(sys.modules, modules):
        spec = importlib.util.spec_from_file_location("wb_oc_agent_under_test", OC_AGENT)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
    return module


class OcAgentSchemaTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.oc = load_oc_agent()

    def build_agent(
        self,
        *,
        context_window,
        max_output_tokens,
        conn_mode="local_proxy",
        proxy_url="http://host.docker.internal:20000",
        session_id="",
        env_lookup=None,
    ):
        agent = self.oc.OcAgent.__new__(self.oc.OcAgent)
        agent.model_name = "test-route"
        agent._conn_mode = conn_mode
        agent._proxy_url = proxy_url
        agent._session_id = session_id
        agent._native_provider = False
        agent._settings_preset = {"permission": {"bash": "deny"}}
        agent._context_window = context_window
        agent._max_output_tokens = max_output_tokens
        agent._variant = "high"
        agent.render_instruction = lambda text: text
        if env_lookup is None:
            def env_lookup(name):
                raise AssertionError(f"local_proxy must not read {name}")
        agent._get_env = env_lookup
        captured = {}

        async def fake_run(environment, config_b64, *, model_arg, escaped_instruction):
            captured["config"] = json.loads(base64.b64decode(config_b64))
            captured["model_arg"] = model_arg
            captured["escaped_instruction"] = escaped_instruction

        agent._run_opencode = fake_run
        return agent, captured

    def run_agent(self, agent):
        asyncio.run(agent.run("solve the task", object(), object()))

    def test_context_limit_gets_default_output_limit(self):
        agent, captured = self.build_agent(context_window=200000, max_output_tokens=None)
        self.run_agent(agent)
        provider = captured["config"]["provider"][self.oc._PROVIDER_ID]
        model = provider["models"]["test-route"]
        self.assertEqual(model["limit"], {"context": 200000, "output": 32000})
        self.assertEqual(captured["model_arg"], "wbbench/test-route")

    def test_explicit_output_limit_wins(self):
        agent, captured = self.build_agent(context_window=200000, max_output_tokens=64000)
        self.run_agent(agent)
        model = captured["config"]["provider"][self.oc._PROVIDER_ID]["models"]["test-route"]
        self.assertEqual(model["limit"], {"context": 200000, "output": 64000})

    def test_output_limit_without_context_window(self):
        agent, captured = self.build_agent(context_window=None, max_output_tokens=16000)
        self.run_agent(agent)
        model = captured["config"]["provider"][self.oc._PROVIDER_ID]["models"]["test-route"]
        self.assertEqual(model["limit"], {"output": 16000})

        agent, captured = self.build_agent(context_window=None, max_output_tokens=None)
        self.run_agent(agent)
        model = captured["config"]["provider"][self.oc._PROVIDER_ID]["models"]["test-route"]
        self.assertNotIn("limit", model)

    def test_local_proxy_never_embeds_host_key(self):
        agent, captured = self.build_agent(
            context_window=200000, max_output_tokens=None, session_id="trial-42"
        )
        self.run_agent(agent)
        options = captured["config"]["provider"][self.oc._PROVIDER_ID]["options"]
        self.assertEqual(options["apiKey"], "trial-42::test-route")
        self.assertEqual(options["baseURL"], "http://host.docker.internal:20000/v1")

        agent, captured = self.build_agent(
            context_window=200000, max_output_tokens=None, session_id=""
        )
        self.run_agent(agent)
        options = captured["config"]["provider"][self.oc._PROVIDER_ID]["options"]
        self.assertEqual(options["apiKey"], "dummy-for-proxy")

    def test_direct_mode_still_reads_env(self):
        values = {
            "OPENCODE_BASE_URL": "https://provider.example/v1/chat/completions",
            "OPENCODE_API_KEY": "real-provider-key",
        }
        agent, captured = self.build_agent(
            context_window=None,
            max_output_tokens=None,
            conn_mode="direct",
            proxy_url="",
            env_lookup=lambda name: values.get(name, ""),
        )
        self.run_agent(agent)
        options = captured["config"]["provider"][self.oc._PROVIDER_ID]["options"]
        self.assertEqual(options["apiKey"], "real-provider-key")
        self.assertEqual(options["baseURL"], "https://provider.example/v1")
