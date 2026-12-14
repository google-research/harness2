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

"""Subprocess environment, JSON reads and runtime-script checks for the LAB modules."""

from __future__ import annotations

import json
import os
from pathlib import Path

from .. import config

# The scrubbed credentials LAB's judge client reads, by --judge-model prefix in the order
# evaluation/judge.py picks its provider; vertex/ models use ADC and keep none.
_JUDGE_KEYS = (
    (("vertex/",), ()),
    (("claude",), ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_BASE_URL")),
    (("gemini",), ("GOOGLE_API_KEY", "GEMINI_API_KEY")),
    (("gpt", "o1", "o3", "o4", "o5"), ("OPENAI_API_KEY",)),
)


def _judge_keys(model: str) -> tuple[str, ...]:
    """The scrubbed credentials the LAB judge needs for `model`; () when it needs none."""
    name = model.lower()
    return next((keys for prefixes, keys in _JUDGE_KEYS if name.startswith(prefixes)), ())


def _lab_env(*, keep: tuple[str, ...] = ()) -> dict[str, str]:
    """LAB subprocess env; `keep` lists the scrubbed credentials the subprocess still needs."""
    return {
        **config.scrub_env(keep=keep),
        "PYTHONPATH": str(config.lab_repo()),
        "PATH": f"{config.LAB_PYTHON.parent}:{config.BUN.parent}:{config.CODEX_DIST}/codex-path:"
        + os.environ.get("PATH", ""),
    }


def _json_or_none(p: Path) -> dict | None:
    """Parse `p` as JSON; None when it is missing or torn."""
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def _runtime_scripts() -> frozenset[str]:
    """Script basenames the LAB opencode runtime puts into every workspace, so a harness may
    not ship them. Derived from the upstream skills directory because a hand-listed set
    goes stale, and the staleness shows up only as fallbacks. An unmaterialised checkout
    yields the empty set, which `_require_runtime_scripts` refuses at preflight."""
    skills = config.lab_repo() / "harness" / "skills"
    return frozenset(p.name for p in skills.glob("*/scripts/*.py"))


def _require_runtime_scripts() -> frozenset[str]:
    """`_runtime_scripts()`, refusing the empty set. Called from preflight, never from the spec."""
    names = _runtime_scripts()
    if not names:
        skills = config.lab_repo() / "harness" / "skills"
        raise FileNotFoundError(
            f"no skill scripts under {skills} — an empty exemption set is precisely the "
            f"condition this derivation exists to prevent, and it fails silently as mass "
            f"fell_back rather than as an error; materialise the LAB checkout with "
            f"scripts/setup_benchmark.py lab"
        )
    return names
