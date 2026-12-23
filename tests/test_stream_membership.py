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
from types import SimpleNamespace

from harness2.core.schedule import stream_order, task_stream


class CountingList(list):
    iterations = 0

    def __iter__(self):
        self.iterations += 1
        return super().__iter__()


class StreamMembership(unittest.TestCase):
    def test_duplicate_task_before_cap(self):
        adapter = SimpleNamespace(tasks=lambda split: ["a", "a"], domain_of=lambda t: "d")
        with self.assertRaisesRegex(ValueError, "duplicate task ID"):
            task_stream(adapter, max_tasks=1)

    def test_duplicate_frozen_domain_does_not_replay_a_lane(self):
        with self.assertRaisesRegex(ValueError, "duplicate domains"):
            stream_order({"a": ["x"]}, None, ["a", "a"])

    def test_reference_order_is_not_rescanned_per_domain(self):
        order = CountingList(str(i) for i in range(100))
        result = stream_order({d: ["x"] for d in reversed(order)}, None, order)
        self.assertEqual(order.iterations, 2)
        self.assertEqual([d for d, _ in result], order)

    def test_task_filter_is_indexed_once_before_per_domain_cap(self):
        ids = [str(i) for i in range(100)]
        adapter = SimpleNamespace(tasks=lambda split: ids, domain_of=lambda t: "d")
        wanted = CountingList(ids[1:])
        result = task_stream(adapter, only_tasks=wanted, max_tasks=2, seed=9)
        full = task_stream(adapter, seed=9)["d"]
        self.assertEqual(result["d"], [t for t in full if t != "0"][:2])
        self.assertEqual(wanted.iterations, 1)
