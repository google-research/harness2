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

"""WorkBuddy-Bench subsets, label sanitising and task id resolution."""

from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from .. import config
from .tasks import discover


@dataclass(frozen=True)
class Subset:
    """One WB subset: its dataset, domain unit, deliverable and scoring."""

    name: str
    dataset_id: str
    domain_field: str
    deliverable: str
    scoring: str
    leak_globs: tuple[str, ...]
    llm_judge_model: str = ""

    @property
    def tasks_dir(self) -> Path:
        return config.wb_repo() / "datasets" / self.dataset_id / "tasks"


SUBSETS: dict[str, Subset] = {
    "code": Subset(
        name="code",
        dataset_id="wb-bench-code-v1.0",
        domain_field="role",
        deliverable="a diff against a real repository",
        scoring="rule",
        leak_globs=("tests/**", "solution/**", "environment/**"),
    ),
    "web": Subset(
        name="web",
        dataset_id="wb-bench-web-v1.0",
        domain_field="category",
        deliverable="a working web page or app",
        scoring="llm_judge",
        leak_globs=("tests/**", "environment/**"),
        llm_judge_model=config.WB_WEB_JUDGE,
    ),
    "office": Subset(
        name="office",
        dataset_id="wb-bench-office-v1.0",
        domain_field="category",
        deliverable="office documents (spreadsheets, docs) written to disk",
        scoring="rubric",
        leak_globs=("tests/**", "environment/**"),
    ),
}


def label_sanitize(s: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]", "-", s)


def _task_universe(subset: str) -> tuple[str, ...]:
    return tuple(discover("wb", subset))


_HARBOR_NAME_MAX = 32


@lru_cache(maxsize=8)
def _exact_index(subset: str) -> dict[str, str]:
    idx: dict[str, str] = {}
    for tid in _task_universe(subset):
        idx.setdefault(tid, tid)
        idx.setdefault(tid[:_HARBOR_NAME_MAX], tid)
    return idx


@lru_cache(maxsize=4096)
def resolve_task(name: str, subset: str) -> str | None:
    hit = _exact_index(subset).get(name)
    if hit is not None:
        return hit
    cands = [t for t in _task_universe(subset) if t.startswith(name)]
    if len(cands) == 1:
        return cands[0]
    if len(cands) > 1:
        raise RuntimeError(
            f"trial name {name!r} is ambiguous across {len(cands)} tasks: {cands[:3]}"
        )
    return None
