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

"""Namespacing, the seeded stream order, and the drivers: one task, one domain, a sweep.

`ns()` is the only function that builds a run namespace; `Namespace` is the only thing that
globs over one. Scheme: <bench>-<substrate>-<mode><k>[-s<seed>][-<tag>].
"""

from __future__ import annotations

import random
import traceback
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path
from typing import Mapping, Sequence

from . import library as library_store
from . import selection
from . import tree as harness_tree
from .namespace import MODE_NAMES as MODE_NAMES
from .namespace import (
    MODES,
    Namespace,
)
from .namespace import mode_token as mode_token
from .namespace import ns as ns
from .namespace import validate_tag as validate_tag
from .proposer import Proposer
from .resume import (
    TaskResult,
    _merged_status,
    _resolve_libraries,
    _resume,
    _task_inputs,
    _write_summary,
)
from .resume import _modes_of as _modes_of
from .rollout import ROLLOUT_PARALLEL as ROLLOUT_PARALLEL
from .rollout import (
    _roll_bases,
    _run_one_mode,
)
from .spec import BenchmarkAdapter, RunView


def stream_order(
    tasks_by_domain: Mapping[str, Sequence[str]],
    seed: int | None,
    reference_domain_order: Sequence[str],
) -> list[tuple[str, str]]:
    """The full (domain, task_id) stream, the one constructor of continual-learning order.

    seed=None is the reference order: `reference_domain_order`, tasks sorted. An int seed
    shuffles under Random(f"{seed}:__domains__") and Random(f"{seed}:{domain}").

    Each shuffle starts from the SORTED order, so the result depends ONLY on (seed, domain,
    task set) - never on dict iteration order, PYTHONHASHSEED, or which other domains are
    present: dropping one domain from a sweep leaves every other domain's stream identical.
    """
    domains = sorted(tasks_by_domain)
    if seed is None:
        missing = [d for d in domains if d not in set(reference_domain_order)]
        if missing:
            raise ValueError(
                f"reference_domain_order does not cover domain(s) {missing}; the frozen "
                f"order list is stale — regenerate it rather than letting an unlisted domain "
                f"land in an arbitrary position"
            )
        ordered_domains = [d for d in reference_domain_order if d in tasks_by_domain]
    else:
        ordered_domains = list(domains)
        random.Random(f"{seed}:__domains__").shuffle(ordered_domains)
    out: list[tuple[str, str]] = []
    for d in ordered_domains:
        tasks = sorted(tasks_by_domain[d])
        if seed is not None:
            random.Random(f"{seed}:{d}").shuffle(tasks)
        out.extend((d, t) for t in tasks)
    return out


def _default_reference_domain_order(by_domain: Mapping[str, Sequence[str]]) -> list[str]:
    """Descending task count, then name."""
    return sorted(by_domain, key=lambda d: (-len(by_domain[d]), d))


def _reference_domain_order(
    adapter: BenchmarkAdapter, by_domain: Mapping[str, Sequence[str]]
) -> list[str]:
    """The adapter's frozen domain order when it has one, else the count-then-name default."""
    fn = getattr(adapter, "reference_domain_order", None)
    if callable(fn):
        return [str(d) for d in fn()]
    return _default_reference_domain_order(by_domain)


def _selector_for(
    adapter: BenchmarkAdapter, prop: Proposer, selector_prop: Proposer | None
) -> Proposer:
    """Honor the selector channel while preserving fake/custom proposers when specs match."""
    if selector_prop is not None:
        return selector_prop
    spec = adapter.spec.channels["selector"]
    if prop.spec == spec:
        return prop
    audit = Path(prop.audit_dir) / "selector" if prop.audit_dir else None
    return Proposer(
        spec, audit_dir=audit, attempts=prop.attempts, project=prop.project, region=prop.region
    )


def run_task(
    task_id: str,
    k: int,
    *,
    adapter: BenchmarkAdapter,
    prop: Proposer,
    runs_root: Path,
    modes: Sequence[str] = MODES,
    seed: int | None = None,
    tag: str = "",
    library: library_store.Library | None = None,
    libraries: dict[str, library_store.Library] | None = None,
    selector_prop: Proposer | None = None,
    pool_policy: str = "finals",
) -> TaskResult:
    """k shared reference executions -> every mode -> blind selection per mode -> summary.json.

    `seed` enters every namespace and the summary metadata; ordering tasks by it is the
    caller's job. `pool_policy` is "finals" -- exactly the k finals per mode, the published
    convention and the only pool this release builds; it is a parameter rather than a literal
    only so the cost claim at k=1 (no selector session) stays legible at the call site.
    """
    if int(k) < 1:
        raise ValueError(f"k must be positive, got {k!r}")
    if not modes or len(set(modes)) != len(modes):
        raise ValueError("modes must contain at least one distinct recursion mode")
    unknown = sorted(set(modes) - set(MODES))
    if unknown:
        raise ValueError(f"unknown modes {unknown}; expected a subset of {MODES}")
    if pool_policy != "finals":
        raise ValueError(
            f"unknown pool_policy {pool_policy!r}; this release builds exactly "
            f"one selection pool, 'finals' (the k composed finals)"
        )
    mode_libs = _resolve_libraries(library, libraries, modes)
    selector = _selector_for(adapter, prop, selector_prop)
    bench, sub = adapter.spec.name, adapter.substrate.name

    domain = adapter.domain_of(task_id)
    res = TaskResult(task_id=task_id, domain=domain, k=k, seed=seed)
    base_ns = Namespace(bench, sub, "agg", k, seed, tag)
    work = base_ns.task_dir(runs_root, task_id)
    work.mkdir(parents=True, exist_ok=True)
    summary_path = work / "summary.json"
    res.inputs = _task_inputs(adapter, task_id)

    if summary_path.is_file() and _resume(
        summary_path, task_id, k, adapter, runs_root, modes, seed, tag, mode_libs, res
    ):
        return res

    surface = adapter.substrate.surface()
    base_tree = harness_tree.read_tree(surface, adapter.base_harness())

    labels = [f"base{i}" for i in range(1, k + 1)]
    run_ids = [base_ns.run_id(task_id, label) for label in labels]

    dead_dir = work / "missing"

    pending = list(zip(labels, run_ids))
    rolled = _roll_bases(task_id, adapter, pending, dead_dir)
    base: list[RunView] = [rolled[label] for label in labels]

    res.base = [{"label": b.label, "run_id": b.run_id, "run_dir": str(b.run_dir)} for b in base]
    if not any(b.ok for b in base):
        err = "no base rollout produced anything"
        res.status = "base-failed"
        res.errors.append(err)
        for mode in modes:
            res.modes[mode] = {"ok": False, "error": err}
            res.selections[mode] = selection.Selection(
                task_id=task_id, mode=mode, k=k, error=err
            ).to_dict()
        _write_summary(summary_path, res)
        return res

    for mode in modes:
        n = Namespace(bench, sub, mode, k, seed, tag)
        try:
            _run_one_mode(
                mode,
                task_id,
                k,
                base,
                adapter=adapter,
                prop=prop,
                selector=selector,
                n=n,
                runs_root=runs_root,
                mode_lib=mode_libs.get(mode),
                base_tree=base_tree,
                surface=surface,
                pool_policy=pool_policy,
                res=res,
            )
        except Exception as exc:
            err = f"{type(exc).__name__}: {exc}"
            res.modes[mode] = {
                "ok": False,
                "error": err,
                "traceback": traceback.format_exc()[-1500:],
            }
            res.selections[mode] = selection.Selection(
                task_id=task_id,
                mode=mode,
                k=k,
                error=err,
                usd=float((res.selections.get(mode) or {}).get("usd") or 0.0),
            ).to_dict()
            res.errors.append(f"{mode}: {err}")
        res.status = "partial"
        _write_summary(summary_path, res)

    res.status = _merged_status(res.to_dict())
    _write_summary(summary_path, res)
    return res


def run_domain(
    domain: str,
    task_ids: Sequence[str],
    k: int,
    *,
    adapter: BenchmarkAdapter,
    prop: Proposer,
    runs_root: Path,
    library_root: Path,
    modes: Sequence[str] = MODES,
    seed: int | None = None,
    tag: str = "",
    selector_prop: Proposer | None = None,
    pool_policy: str = "finals",
) -> dict:
    """Every task in one domain, in `stream_order()` order, threading the library forward."""
    surface = adapter.substrate.surface()
    libs = {
        mode: library_store.Library(root=Path(library_root) / mode, domain=domain, surface=surface)
        for mode in modes
    }
    out = {
        "domain": domain,
        "n_tasks": len(task_ids),
        "seed": seed,
        "done": 0,
        "failed": 0,
        "tasks": [],
    }
    for i, tid in enumerate(task_ids, 1):
        try:
            for lib in libs.values():
                lib.retain(task_ids[: i - 1])
            before = {mode: len(lib.entries()) for mode, lib in libs.items()}
            r = run_task(
                tid,
                k,
                adapter=adapter,
                prop=prop,
                runs_root=runs_root,
                modes=modes,
                seed=seed,
                tag=tag,
                libraries=libs,
                selector_prop=selector_prop,
                pool_policy=pool_policy,
            )
            if r.status in ("ok", "skipped"):
                out["done"] += 1
                row = {"task": tid, "status": r.status, "library_entries_before": before}
            else:
                out["failed"] += 1
                row = {
                    "task": tid,
                    "status": r.status,
                    "error": "; ".join(r.errors) if r.errors else r.status,
                    "library_entries_before": before,
                }
        except Exception as exc:
            out["failed"] += 1
            row = {"task": tid, "status": "exception", "error": f"{type(exc).__name__}: {exc}"}
        out["tasks"].append(row)
        err = f"  :: {row['error']}" if row.get("error") else ""
        print(f"  [{domain}] {i}/{len(task_ids)} {row['status']:<12} {tid}{err}", flush=True)
    return out


def task_stream(
    adapter: BenchmarkAdapter,
    *,
    split: str = "all",
    seed: int | None = None,
    only_domains: Sequence[str] = (),
    only_tasks: Sequence[str] = (),
    max_tasks: int | None = None,
) -> dict[str, list[str]]:
    """Resolve the ordered task stream for execution, previews, and resume identity."""
    by_domain: dict[str, list[str]] = defaultdict(list)
    for t in adapter.tasks(split):
        by_domain[adapter.domain_of(t)].append(t)
    if only_domains:
        keep = set(only_domains)
        missing = sorted(keep - set(by_domain))
        if missing:
            raise ValueError(
                f"only_domains names unknown domain(s) {missing}; split "
                f"{split!r} has {sorted(by_domain)}"
            )
        by_domain = {d: v for d, v in by_domain.items() if d in keep}
    if only_tasks:
        wanted = set(only_tasks)
        missing_t = sorted(wanted - {t for v in by_domain.values() for t in v})
        if missing_t:
            raise ValueError(
                f"only_tasks names unknown task id(s) {missing_t} for split "
                f"{split!r}" + (f" / domains {sorted(by_domain)}" if only_domains else "")
            )
    if max_tasks is not None and int(max_tasks) < 1:
        raise ValueError(f"max_tasks must be positive, got {max_tasks!r}")

    stream = stream_order(by_domain, seed, _reference_domain_order(adapter, by_domain))
    ordered_tasks: dict[str, list[str]] = defaultdict(list)
    for d, t in stream:
        if only_tasks and t not in set(only_tasks):
            continue
        if max_tasks is not None and len(ordered_tasks[d]) >= int(max_tasks):
            continue
        ordered_tasks[d].append(t)
    return dict(ordered_tasks)


def run_sweep(
    k: int,
    *,
    adapter: BenchmarkAdapter,
    prop: Proposer,
    runs_root: Path,
    library_root: Path,
    split: str = "all",
    modes: Sequence[str] = MODES,
    seed: int | None = None,
    tag: str = "",
    domain_parallel: int = 1,
    only_domains: Sequence[str] = (),
    selector_prop: Proposer | None = None,
    pool_policy: str = "finals",
    max_tasks: int | None = None,
    only_tasks: Sequence[str] = (),
) -> dict:
    """Run domains concurrently, preserving task order after stream filters are applied."""
    ordered_tasks = task_stream(
        adapter,
        split=split,
        seed=seed,
        only_domains=only_domains,
        only_tasks=only_tasks,
        max_tasks=max_tasks,
    )
    order = list(ordered_tasks)

    started = datetime.now(timezone.utc).isoformat()
    rows = []
    selector = _selector_for(adapter, prop, selector_prop)
    with ThreadPoolExecutor(max_workers=domain_parallel) as pool:
        futs = {
            pool.submit(
                run_domain,
                d,
                ordered_tasks[d],
                k,
                adapter=adapter,
                prop=prop,
                runs_root=runs_root,
                library_root=library_root,
                modes=modes,
                seed=seed,
                tag=tag,
                selector_prop=selector,
                pool_policy=pool_policy,
            ): d
            for d in order
        }
        for f in as_completed(futs):
            try:
                rows.append(f.result())
            except Exception as exc:
                rows.append({"domain": futs[f], "error": f"{type(exc).__name__}: {exc}"})
    return {
        "benchmark": adapter.spec.name,
        "substrate": adapter.substrate.name,
        "k": k,
        "modes": list(modes),
        "seed": seed,
        "tag": tag,
        "domain_order": order,
        "max_tasks": max_tasks,
        "only_tasks": list(only_tasks),
        "started_at": started,
        "finished_at": datetime.now(timezone.utc).isoformat(),
        "n_domains": len(order),
        "domains": rows,
    }
