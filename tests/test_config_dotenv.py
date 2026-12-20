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

"""Regression tests for the .env parser in harness2.config."""

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from harness2.config import load_dotenv


class LoadDotenvTests(unittest.TestCase):
    def load(self, text, preset=None):
        keys = [
            "H2_DOUBLE",
            "H2_SINGLE",
            "H2_HASH",
            "H2_EXPORT",
            "H2_PLAIN",
            "H2_SPACES",
            "H2_EMPTY",
            "H2_SHELL",
        ]
        env = {key: value for key, value in os.environ.items() if key not in keys}
        env.update(preset or {})
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / ".env"
            path.write_text(text, encoding="utf-8")
            with mock.patch.dict(os.environ, env, clear=True):
                load_dotenv(path)
                return {key: os.environ.get(key) for key in keys}

    def test_quoted_values_with_inline_comments(self):
        values = self.load(
            "\n".join(
                [
                    'H2_DOUBLE="value" # comment',
                    "H2_SINGLE='value' # comment",
                    'H2_HASH="a#b" # comment',
                    'export H2_EXPORT="value" # comment',
                    "H2_PLAIN=plain # comment",
                    'H2_SPACES="a b # c" # comment',
                    'H2_EMPTY="" # comment',
                ]
            )
            + "\n"
        )
        self.assertEqual(
            values,
            {
                "H2_DOUBLE": "value",
                "H2_SINGLE": "value",
                "H2_HASH": "a#b",
                "H2_EXPORT": "value",
                "H2_PLAIN": "plain",
                "H2_SPACES": "a b # c",
                "H2_EMPTY": "",
                "H2_SHELL": None,
            },
        )

    def test_shell_value_wins_over_quoted_file_value(self):
        values = self.load(
            'H2_SHELL="from-file" # comment\n',
            preset={"H2_SHELL": "from-shell"},
        )
        self.assertEqual(values["H2_SHELL"], "from-shell")


if __name__ == "__main__":
    unittest.main()
