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

"""Regression tests for harness2.config.load_dotenv encoding handling."""

import os

from harness2.config import load_dotenv


def test_bom_file_loads_first_key(tmp_path, monkeypatch):
    env_file = tmp_path / ".env"
    env_file.write_bytes(
        b"\xef\xbb\xbfTEST_CONFIG_DOTENV_BOM=bom-value\n"
        b"TEST_CONFIG_DOTENV_OTHER=other-value\n"
    )
    monkeypatch.delenv("TEST_CONFIG_DOTENV_BOM", raising=False)
    monkeypatch.delenv("TEST_CONFIG_DOTENV_OTHER", raising=False)

    load_dotenv(env_file)

    assert os.environ["TEST_CONFIG_DOTENV_BOM"] == "bom-value"
    assert os.environ["TEST_CONFIG_DOTENV_OTHER"] == "other-value"


def test_invalid_utf8_bytes_do_not_raise(tmp_path, monkeypatch):
    env_file = tmp_path / ".env"
    # 0xff is never valid UTF-8; a whole-file decode failure must be swallowed.
    env_file.write_bytes(b"TEST_CONFIG_DOTENV_BAD_UTF8=ok\n\xff\xfe\n")
    monkeypatch.delenv("TEST_CONFIG_DOTENV_BAD_UTF8", raising=False)

    load_dotenv(env_file)  # must not raise UnicodeDecodeError

    # The unreadable file is skipped wholesale, matching the missing-file semantics.
    assert "TEST_CONFIG_DOTENV_BAD_UTF8" not in os.environ


def test_plain_key_value_and_comments_still_load(tmp_path, monkeypatch):
    env_file = tmp_path / ".env"
    env_file.write_text(
        "# leading comment\n"
        "\n"
        "TEST_CONFIG_DOTENV_PLAIN=plain-value\n"
        "export TEST_CONFIG_DOTENV_EXPORTED=exported-value\n",
        encoding="utf-8",
    )
    monkeypatch.delenv("TEST_CONFIG_DOTENV_PLAIN", raising=False)
    monkeypatch.delenv("TEST_CONFIG_DOTENV_EXPORTED", raising=False)

    load_dotenv(env_file)

    assert os.environ["TEST_CONFIG_DOTENV_PLAIN"] == "plain-value"
    assert os.environ["TEST_CONFIG_DOTENV_EXPORTED"] == "exported-value"
