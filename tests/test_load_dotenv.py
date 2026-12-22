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

"""`load_dotenv` handles a BOM-prefixed or non-UTF-8 `.env` the same as a missing one."""

import os
import tempfile
import unittest
from pathlib import Path

from harness2 import config


class LoadDotenvTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.env_path = self.root / ".env"
        os.environ.pop("HARNESS2_LOAD_DOTENV_TEST_KEY", None)
        self.addCleanup(os.environ.pop, "HARNESS2_LOAD_DOTENV_TEST_KEY", None)

    def test_utf8_bom_does_not_drop_the_first_key(self):
        self.env_path.write_bytes("\ufeffHARNESS2_LOAD_DOTENV_TEST_KEY=value\n".encode("utf-8"))
        config.load_dotenv(self.env_path)
        self.assertEqual(os.environ.get("HARNESS2_LOAD_DOTENV_TEST_KEY"), "value")

    def test_non_utf8_file_is_treated_as_unreadable(self):
        # A lone continuation byte: not valid UTF-8, and not a BOM either.
        self.env_path.write_bytes(b"HARNESS2_LOAD_DOTENV_TEST_KEY=\xff\n")
        try:
            config.load_dotenv(self.env_path)
        except UnicodeDecodeError:
            self.fail("load_dotenv must not raise on a non-UTF-8 .env file")
        self.assertNotIn("HARNESS2_LOAD_DOTENV_TEST_KEY", os.environ)


if __name__ == "__main__":
    unittest.main()
