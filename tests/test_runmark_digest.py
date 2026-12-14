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

"""Two different trees never share a rollout fingerprint.

A file's bytes may contain NUL, so a NUL separator alone cannot mark where one file ends and the
next begins: one file `a` holding `x\\0b\\0y` used to digest like two files `a`=`x` and `b`=`y`.
"""

import tempfile
import unittest
from pathlib import Path

from harness2.core import runmark


class DigestBoundaryTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.one = self.root / "one"
        self.one.mkdir()
        (self.one / "a").write_bytes(b"x\0b\0y")
        self.two = self.root / "two"
        self.two.mkdir()
        (self.two / "a").write_bytes(b"x")
        (self.two / "b").write_bytes(b"y")

    def tearDown(self):
        self._tmp.cleanup()

    def test_harness_fingerprint_tells_the_trees_apart(self):
        self.assertNotEqual(runmark.fingerprint(self.one), runmark.fingerprint(self.two))

    def test_inputs_fingerprint_tells_the_trees_apart(self):
        self.assertNotEqual(
            runmark.inputs_fingerprint("Prompt", self.one),
            runmark.inputs_fingerprint("Prompt", self.two),
        )

    def test_same_tree_keeps_the_same_fingerprint(self):
        copy = self.root / "copy"
        copy.mkdir()
        (copy / "a").write_bytes(b"x\0b\0y")
        self.assertEqual(runmark.fingerprint(self.one), runmark.fingerprint(copy))
        self.assertEqual(
            runmark.inputs_fingerprint("Prompt", self.one),
            runmark.inputs_fingerprint("Prompt", copy),
        )

    def test_marker_file_is_not_part_of_the_harness_fingerprint(self):
        before = runmark.fingerprint(self.one)
        runmark.mark_complete(self.one, run_id="r1", harness_dir=self.one)
        self.assertEqual(before, runmark.fingerprint(self.one))


if __name__ == "__main__":
    unittest.main()
