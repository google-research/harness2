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

"""WorkBuddy task preparation: host gateway, HOST_IP, and opt-in forge blocking."""

import importlib.util
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import yaml

ROOT = Path(__file__).resolve().parents[1]
PREPARE = ROOT / "third_party/wb_runner/runner/prepare_tasks.py"


def load_prepare_tasks():
    spec = importlib.util.spec_from_file_location("wb_prepare_tasks_under_test", PREPARE)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class PrepareTasksTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.tasks = self.root / "tasks"
        self.task = self.tasks / "task-1"
        self.task.mkdir(parents=True)
        (self.task / "task.toml").write_text("version = \"1.0\"\n", encoding="utf-8")
        self.prepare = load_prepare_tasks()

    def compose(self):
        return yaml.safe_load(
            (self.task / "environment/docker-compose.yaml").read_text(encoding="utf-8")
        )

    def test_default_keeps_host_gateway_and_no_forge_blocklist(self):
        with patch.dict(
            os.environ,
            {"HARNESS2_WB_HOST_IP": "", "HARNESS2_WB_BLOCK_PUBLIC_FORGES": ""},
            clear=False,
        ):
            changed = self.prepare.ensure_host_gateway_compose(self.tasks)
        self.assertEqual(changed, 1)
        extra = self.compose()["services"]["main"]["extra_hosts"]
        self.assertEqual(extra, ["host.docker.internal:host-gateway"])
        self.assertFalse(any("github.com" in entry for entry in extra))
        self.assertFalse(any("huggingface.co" in entry for entry in extra))
        with patch.dict(
            os.environ,
            {"HARNESS2_WB_HOST_IP": "", "HARNESS2_WB_BLOCK_PUBLIC_FORGES": ""},
            clear=False,
        ):
            self.assertEqual(self.prepare.ensure_host_gateway_compose(self.tasks), 0)

    def test_explicit_and_auto_host_ip(self):
        with patch.dict(
            os.environ,
            {"HARNESS2_WB_HOST_IP": "203.0.113.7", "HARNESS2_WB_BLOCK_PUBLIC_FORGES": ""},
            clear=False,
        ):
            self.prepare.ensure_host_gateway_compose(self.tasks)
        self.assertEqual(
            self.compose()["services"]["main"]["extra_hosts"],
            ["host.docker.internal:203.0.113.7"],
        )
        with patch.dict(
            os.environ,
            {"HARNESS2_WB_HOST_IP": "auto", "HARNESS2_WB_BLOCK_PUBLIC_FORGES": ""},
            clear=False,
        ), patch.object(self.prepare, "_detect_host_ip", return_value="198.51.100.8"):
            self.prepare.ensure_host_gateway_compose(self.tasks)
        self.assertEqual(
            self.compose()["services"]["main"]["extra_hosts"],
            ["host.docker.internal:198.51.100.8"],
        )

    def test_forge_blocklist_is_opt_in_and_removed_when_disabled(self):
        with patch.dict(
            os.environ,
            {"HARNESS2_WB_HOST_IP": "", "HARNESS2_WB_BLOCK_PUBLIC_FORGES": "1"},
            clear=False,
        ):
            self.prepare.ensure_host_gateway_compose(self.tasks)
        extra = self.compose()["services"]["main"]["extra_hosts"]
        self.assertIn("host.docker.internal:host-gateway", extra)
        self.assertIn("github.com:127.0.0.1", extra)
        self.assertIn("github.com:::1", extra)
        self.assertIn("huggingface.co:127.0.0.1", extra)
        with patch.dict(
            os.environ,
            {"HARNESS2_WB_HOST_IP": "", "HARNESS2_WB_BLOCK_PUBLIC_FORGES": ""},
            clear=False,
        ):
            changed = self.prepare.ensure_host_gateway_compose(self.tasks)
        self.assertEqual(changed, 1)
        extra = self.compose()["services"]["main"]["extra_hosts"]
        self.assertEqual(extra, ["host.docker.internal:host-gateway"])
