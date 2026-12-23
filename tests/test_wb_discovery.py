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

import unittest
from unittest.mock import patch

from harness2.benchmarks import workbuddy as wb
from harness2.core.schedule import task_stream


class DiscoveryTests(unittest.TestCase):
    def test_one_scan_including_frozen_order_and_prompts(self):
        adapter = wb.WbAdapter()
        tasks = {f"task-{i}": f"domain-{i % 3}" for i in range(100)}
        with patch.object(wb, "discover", return_value=tasks) as discover:
            stream = task_stream(adapter)
            self.assertEqual(list(stream), sorted(set(tasks.values())))
            for task in tasks:
                adapter.prompts_for(task)
            discover.assert_called_once_with("wb", "office")

    def test_refresh_between_streams_but_not_between_tasks(self):
        adapter = wb.WbAdapter()
        with patch.object(wb, "discover", side_effect=[{"t": "old"}, {"t": "new"}]):
            self.assertEqual(task_stream(adapter), {"old": ["t"]})
            self.assertEqual(adapter.domain_of("t"), "old")
            self.assertEqual(task_stream(adapter), {"new": ["t"]})

    def test_standalone_queries_do_not_share_data_across_adapters(self):
        with patch.object(wb, "discover", side_effect=[{"t": "a"}, {"t": "b"}]):
            first, second = wb.WbAdapter(), wb.WbAdapter("code")
            self.assertEqual(first.domain_of("t"), "a")
            self.assertEqual(second.reference_domain_order(), ["b"])
            self.assertEqual(first.reference_domain_order(), ["a"])
