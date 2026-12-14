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

"""Cell naming: execution-mode tokens, tags and run namespaces."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

MODES = ("agg", "seq")


MODE_NAMES = {"agg": "parallel", "seq": "sequential"}


_MODE_ALIASES = {"agg": "agg", "seq": "seq", "parallel": "agg", "sequential": "seq"}


def mode_token(name: str) -> str:
    """The on-disk token for a mode name: parallel/agg -> "agg", sequential/seq -> "seq"."""
    key = str(name or "").strip().lower()
    if key not in _MODE_ALIASES:
        raise ValueError(
            f"unknown mode {name!r}; expected parallel | sequential (or the on-disk tokens {MODES})"
        )
    return _MODE_ALIASES[key]


def validate_tag(tag: str) -> None:
    """Check a tag's shape: it becomes a path segment and must not spell a seed segment."""
    if not tag:
        return
    if not re.fullmatch(r"[A-Za-z0-9_.][A-Za-z0-9_.\-]*", tag):
        raise ValueError(
            f"tag {tag!r} must be [A-Za-z0-9_.-] with no leading '-' and "
            f"no '/': it becomes a path segment and a run-id segment"
        )
    if re.match(r"s\d+(-|$)", tag):
        raise ValueError(
            f"tag {tag!r} spells a seed segment; pass --seed instead so "
            f"seeded and tagged namespaces can never collide"
        )


@dataclass(frozen=True)
class Namespace:
    """Every name for one (benchmark, substrate, mode, k, seed, tag) setting."""

    benchmark: str
    substrate: str
    mode: str
    k: int
    seed: int | None = None
    tag: str = ""

    def __str__(self) -> str:
        return ns(self.benchmark, self.substrate, self.mode, self.k, seed=self.seed, tag=self.tag)

    def run_id(self, task_id: str, label: str) -> str:
        return f"{self}/{task_id}/{label}"

    def task_dir(self, root: Path, task_id: str) -> Path:
        return Path(root) / str(self) / task_id.replace("/", "__")

    @classmethod
    def glob(cls, benchmark: str, substrate: str, k: int, *, mode: str = "*") -> tuple[str, str]:
        """The only glob over namespaces; both patterns match seeded, tagged and bare forms."""
        base = f"{benchmark}-{substrate}-{mode}{int(k)}"
        return base, f"{base}-*"


def ns(
    benchmark: str, substrate: str, mode: str, k: int, *, seed: int | None = None, tag: str = ""
) -> str:
    if mode not in MODES:
        raise ValueError(f"unknown mode {mode!r}; the method has exactly two: {MODES}")
    if not substrate:
        raise ValueError(
            "namespace needs a substrate name ('oc' | 'cx'); an empty one would "
            "let the two substrates' caches collide on every label"
        )
    validate_tag(tag)
    out = f"{benchmark}-{substrate}-{mode}{int(k)}"
    if seed is not None:
        out += f"-s{int(seed)}"
    if tag:
        out += f"-{tag}"
    return out
