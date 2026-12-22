# Copyright 2026 Google LLC
# SPDX-License-Identifier: Apache-2.0
"""Tests for harness2.config.load_dotenv edge cases."""

import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from harness2.config import load_dotenv


class LoadDotenvTest(unittest.TestCase):
    def test_utf8_bom_preserves_first_key(self):
        key1 = "HARNESS2_TEST_BOM_FIRST"
        key2 = "HARNESS2_TEST_BOM_SECOND"
        os.environ.pop(key1, None)
        os.environ.pop(key2, None)
        try:
            with TemporaryDirectory() as root:
                env_file = Path(root) / ".env"
                env_file.write_bytes(
                    f"\ufeff{key1}=hello\n{key2}=world\n".encode("utf-8")
                )
                load_dotenv(env_file)
            self.assertEqual(os.environ.get(key1), "hello")
            self.assertEqual(os.environ.get(key2), "world")
        finally:
            os.environ.pop(key1, None)
            os.environ.pop(key2, None)

    def test_invalid_utf8_file_is_ignored(self):
        with TemporaryDirectory() as root:
            env_file = Path(root) / ".env"
            env_file.write_bytes(b"FOO=\xff\xfe\n")
            load_dotenv(env_file)


if __name__ == "__main__":
    unittest.main()
