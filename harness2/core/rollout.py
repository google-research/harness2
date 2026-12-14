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

"""Roll the shared base attempts and run one mode of one task."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from typing import Sequence

from . import library as library_store
from . import recursion, runmark, selection
from . import tree as harness_tree
from .namespace import (
    Namespace,
)
from .proposer import Proposer
from .resume import (
    TaskResult,
)
from .spec import BenchmarkAdapter, RunView

ROLLOUT_PARALLEL = recursion.PHASE_WIDTH


def _tree_is_base(surface, base_tree: harness_tree.Tree, tree: harness_tree.Tree) -> bool:
    chg = harness_tree.diff_summary(surface, base_tree, tree)
    return not (chg["added"] or chg["removed"] or chg["modified"])


def _dead(label: str, rid: str, dead_dir: Path, error: str) -> RunView:
    return RunView(
        label=label, run_id=rid, run_dir=dead_dir, ok=False, delivered=False, error=error
    )


def _roll_bases(
    task_id: str, adapter: BenchmarkAdapter, pending: Sequence[tuple[str, str]], dead_dir: Path
) -> dict[str, RunView]:
    """Roll the pending (label, run_id) reference executions, natively batched when possible."""
    if not pending:
        return {}
    rolled: dict[str, RunView] = {}
    execute_many = getattr(adapter, "execute_many", None)
    if len(pending) > 1 and callable(execute_many):
        try:
            dirs = list(execute_many(task_id, None, [rid for _lbl, rid in pending]))
            for i, (label, rid) in enumerate(pending):
                if i >= len(dirs):
                    rolled[label] = _dead(
                        label, rid, dead_dir, "batch adapter returned too few run directories"
                    )
                    continue
                rd = Path(dirs[i])
                exists = rd.exists()
                rolled[label] = RunView(
                    label=label,
                    run_id=rid,
                    run_dir=rd,
                    ok=exists,
                    delivered=exists and adapter.delivered(rd),
                    error="" if exists else "adapter returned a missing run directory",
                )
        except Exception as exc:
            for label, rid in pending:
                rolled[label] = _dead(label, rid, dead_dir, f"{type(exc).__name__}: {exc}")
        return rolled

    def _one(label_rid: tuple[str, str]) -> RunView:
        label, rid = label_rid
        try:
            rd = adapter.execute(task_id, None, rid)
            return RunView(
                label=label, run_id=rid, run_dir=rd, ok=True, delivered=adapter.delivered(rd)
            )
        except Exception as exc:
            return _dead(label, rid, dead_dir, f"{type(exc).__name__}: {exc}")

    if len(pending) == 1:
        rv = _one(pending[0])
        return {rv.label: rv}
    width = min(len(pending), ROLLOUT_PARALLEL)
    with ThreadPoolExecutor(max_workers=max(1, width)) as pool_r:
        return {rv.label: rv for rv in pool_r.map(_one, pending)}


def _run_one_mode(
    mode: str,
    task_id: str,
    k: int,
    base: list[RunView],
    *,
    adapter: BenchmarkAdapter,
    prop: Proposer,
    selector: Proposer,
    n: Namespace,
    runs_root: Path,
    mode_lib: library_store.Library | None,
    base_tree: harness_tree.Tree,
    surface,
    pool_policy: str,
    res: TaskResult,
) -> None:
    """Run one recursion mode over the shared bases, select a final, and record it on `res`."""
    work_dir = n.task_dir(runs_root, task_id)
    lib_dir = mode_lib.context_dir() if mode_lib else None
    r = recursion.run_mode(
        mode,
        task_id,
        k,
        base,
        adapter=adapter,
        prop=prop,
        work_dir=work_dir,
        run_id_of=lambda lbl, _n=n: _n.run_id(task_id, lbl),
        base_tree=base_tree,
        library_dir=lib_dir,
    )
    res.modes[mode] = r.to_dict()
    res.errors.extend(
        f"{mode}: {stage.label}: proposer execution failed: {stage.error}"
        for stage in r.stages
        if stage.execution_failed
    )
    candidates = selection.selection_pool(mode, k, r.rollouts, base)
    if pool_policy == "finals" and k == 1:
        sel = selection.trivial_selection(
            task_id, k, mode, candidates, adapter=adapter, work_dir=work_dir
        )
    else:
        sel = selection.run_selection(
            task_id,
            k,
            mode,
            candidates,
            adapter=adapter,
            prop=selector,
            work_dir=work_dir,
            pool_kind="finals",
        )
    res.selections[mode] = sel.to_dict()
    if mode_lib and sel.ok:
        try:
            selection.reflect_adoption(
                task_id,
                sel,
                r.rollouts,
                adapter=adapter,
                prop=selector,
                work_dir=work_dir,
                decisions={stage.label: stage.notes or stage.error for stage in r.stages},
            )
        finally:
            res.selections[mode] = sel.to_dict()
    d = sel.to_dict()
    d["selected_at"] = datetime.now(timezone.utc).isoformat()
    d["chosen_run_dir"] = str(
        candidates[sel.chosen_label].run_dir if sel.chosen_label in candidates else ""
    )

    chosen_tree = r.trees.get(sel.chosen_label, base_tree)
    chosen_tree_is_base = _tree_is_base(surface, base_tree, chosen_tree)
    d["chosen_tree_is_base"] = chosen_tree_is_base
    if sel.chosen_label:
        d["harness_fingerprint"] = runmark.fingerprint(work_dir / "harnesses" / sel.chosen_label)
    res.selections[mode] = d
    if not sel.ok:
        res.errors.append(f"{mode}: selection failed: {sel.error}")
    chosen = candidates.get(sel.chosen_label)
    if sel.ok and chosen is not None and not chosen.delivered:
        res.errors.append(f"{mode}: selected run {chosen.run_id} produced no deliverable")
    if mode_lib and sel.ok and library_store.has_experience(sel.experience):
        mode_lib.add(
            task_id,
            chosen_tree,
            why=sel.why,
            label=sel.chosen_label,
            run_id=sel.chosen_run_id,
            experience=sel.experience,
        )
