"""FS-RSI adapter: run the Harness² recursion against the sealed EFS lodging replay.

The adapter shells out to the Node bridge in the agent-console repo for the
executor (Claude + fs-replay MCP) and the business-outcome judge. The editable
surface is a single ``methods.md`` guidance file; the base harness is empty (v0).
"""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

from . import config
from .core import tree as harness_tree
from .core.proposer import Proposer, Reply
from .core.spec import BenchSpec, BenchPrompts, ChannelSpec
from .core.tree import SurfaceSpec

BRIDGE = "/Users/qujiangtao/Workplace/tron/agent-console/tools/fs-rsi/fs-rsi-bridge.mjs"
FINANCE = "/private/tmp/fs-rsi-all-finance.json"
INDEX = "/private/tmp/fs-rsi-all-snapshot-index-ocr3.json"
MATERIAL = "/private/tmp/fs-rsi-all-material-ocr3"
NODE = "node"

FSRSI_SURFACE = SurfaceSpec(
    name="fs-rsi",
    always_on=("methods.md",),
    always_on_max=4000,
    always_on_cap_reason="guidance competes with the review report budget",
    skill_dir="skills",
    skill_name_rule="must_match",
    trigger_hint="Add the method text to methods.md.",
    autotrigger_file="methods.md",
    trigger_line="- {desc}\n",
    subagent_requires_mode=False,
    plugin_dir=None,
    hooks_file=None,
)

# v0 carries no extra guidance; the recursion proposes method text.
BASE_GUIDANCE = ""


class FsRsiSubstrate:
    name = "fs-rsi"

    def surface(self) -> SurfaceSpec:
        return FSRSI_SURFACE


def _bridge(*args):
    out = subprocess.run(
        [NODE, BRIDGE, FINANCE, INDEX, MATERIAL, *map(str, args)],
        capture_output=True,
        text=True,
        timeout=900,
    )
    if out.returncode != 0:
        raise RuntimeError((out.stderr or out.stdout or "bridge failed").strip()[:800])
    return json.loads(out.stdout.strip())


class FsRsiAdapter:
    def __init__(self, root: Path):
        self.root = root
        self._task_domains: dict[str, str] = {}
        self.substrate = FsRsiSubstrate()
        channel = ChannelSpec("claude_cli", "claude-opus-5-5", effort="low", steps=120, timeout=3600)
        self.spec = BenchSpec(
            name="fs-rsi",
            runs_root=root / "runs",
            install_mode="workspace_config",
            prompts=BenchPrompts(
                work=(
                    "review a sealed FS reimbursement claim and issue a verdict with "
                    "the approved amount and any over-standard deduction"
                ),
                domain_word="claim",
            ),
            channels={"proposer": channel, "selector": channel},
        )
        base = {name: "" for name in self.substrate.surface().always_on}
        base["methods.md"] = BASE_GUIDANCE
        harness_tree.write_tree(self.substrate.surface(), base, self.base_harness(), stubs=False)

    def tasks(self, split: str = "validation") -> list[str]:
        # FS recursion trains on the validation partition only; holdout is
        # reserved for the pairing/evaluation step and must never reach here.
        return _bridge("tasks", split)

    def domain_of(self, task_id: str) -> str:
        if not self._task_domains:
            self._task_domains = _bridge("task-domains")
        try:
            return self._task_domains[task_id]
        except KeyError:
            raise ValueError("Unknown FS task " + task_id) from None

    def task_prompt(self, task_id: str) -> str:
        return f"Review the sealed {self.domain_of(task_id)} reimbursement claim {task_id}."

    def task_files(self, task_id: str) -> Path | None:
        return None

    def base_harness(self) -> Path:
        return self.root / "base"

    def validate_tree(self, h: dict[str, str]) -> None:
        if "methods.md" not in h:
            raise ValueError("methods.md is required on the fs-rsi surface")

    def execute(self, task_id: str, harness_dir: Path | None, run_id: str, *, timeout: int | None = None) -> Path:
        run_dir = self.root / "executions" / run_id
        run_dir.mkdir(parents=True, exist_ok=True)
        guidance = (harness_dir or self.base_harness()) / "methods.md"
        _bridge("execute", task_id, guidance, run_dir)
        return run_dir

    def delivered(self, run_dir: Path) -> bool:
        # Prefer the executor's own delivery verdict (parsed/account-validated),
        # falling back to file presence only for legacy run directories.
        bridge = run_dir / "bridge.json"
        if bridge.is_file():
            try:
                return bool(json.loads(bridge.read_text(encoding="utf-8")).get("delivered"))
            except (OSError, ValueError):
                return False
        return (run_dir / "raw-result.txt").is_file()

    def trajectory(self, run_dir: Path, *, obs_trunc: int) -> str:
        events_file = run_dir / "events.json"
        rows: list[str] = []
        if events_file.is_file():
            try:
                events = json.loads(events_file.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                events = []
            for ev in events:
                if not isinstance(ev, dict):
                    continue
                tool = str(ev.get("tool", ""))
                args = ev.get("args") or {}
                result = ev.get("result") or {}
                target = ""
                if isinstance(args, dict):
                    target = str(args.get("path") or args.get("context_file") or "")
                status = ""
                if isinstance(result, dict):
                    status = str(result.get("status") or result.get("lookupStatus") or "")
                rows.append("[ACTION] " + tool + " " + target + "\n[OBSERVATION] " + status)
        trace = "\n".join(rows)
        if trace.strip():
            return trace[:obs_trunc]
        return (run_dir / "raw-result.txt").read_text(encoding="utf-8")[:obs_trunc]

    def deliverable_text(self, run_dir: Path) -> str:
        return (run_dir / "raw-result.txt").read_text(encoding="utf-8")

    def score(self, run_dir: Path, task_id: str) -> dict | None:
        return _bridge("score", run_dir, task_id)


class FsRsiProposer(Proposer):
    """Model proposer via the company Claude gateway (ai-gateway.infraway.co)."""

    def env(self) -> dict[str, str]:
        e = config.scrub_env()
        e.update(
            {
                "ANTHROPIC_BASE_URL": os.environ.get(
                    "ANTHROPIC_BASE_URL", "https://ai-gateway.infraway.co"
                ),
                "ANTHROPIC_AUTH_TOKEN": os.environ.get("ANTHROPIC_AUTH_TOKEN", ""),
                "ANTHROPIC_MODEL": "claude-opus-5-5",
                "CLAUDE_CODE_USE_VERTEX": "0",
            }
        )
        return e


def run(
    root: Path,
    task_ids: list[str] | None = None,
    k: int = 1,
    mode: str = "agg",
    domain: str | None = None,
) -> dict:
    from .core.schedule import run_domain

    adapter = FsRsiAdapter(root)
    available = adapter.tasks()
    if task_ids is None:
        task_ids = available
    unknown = [task_id for task_id in task_ids if task_id not in set(available)]
    if unknown:
        raise ValueError("Unknown FS task(s): " + ", ".join(unknown))
    groups: dict[str, list[str]] = {}
    for task_id in task_ids:
        task_domain = adapter.domain_of(task_id)
        if domain is not None and task_domain != domain:
            continue
        groups.setdefault(task_domain, []).append(task_id)
    if not groups:
        raise ValueError("No FS tasks for domain " + repr(domain))

    proposer = FsRsiProposer(adapter.spec.channels["proposer"])
    results: dict[str, dict] = {}
    for task_domain in sorted(groups):
        results[task_domain] = run_domain(
            task_domain,
            groups[task_domain],
            k,
            adapter=adapter,
            prop=proposer,
            runs_root=adapter.spec.runs_root,
            library_root=root / "library" / f"k{k}",
            modes=[mode],
        )
    if len(results) == 1:
        return next(iter(results.values()))
    return {
        "domain": "*",
        "domains": sorted(results),
        "n_tasks": sum(result.get("n_tasks", 0) for result in results.values()),
        "done": sum(result.get("done", 0) for result in results.values()),
        "failed": sum(result.get("failed", 0) for result in results.values()),
        "tasks": [task for result in results.values() for task in result.get("tasks", [])],
        "results": results,
    }


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path("runs/fsrsi"))
    parser.add_argument("--k", type=int, default=1)
    parser.add_argument("--mode", default="agg")
    parser.add_argument("--tasks", nargs="*", default=None)
    parser.add_argument("--domain", default=None)
    args = parser.parse_args()
    root = args.output.expanduser().resolve()
    adapter = FsRsiAdapter(root)
    task_ids = args.tasks or (adapter.tasks() if args.domain else adapter.tasks()[:1])
    result = run(root, task_ids, args.k, args.mode, domain=args.domain)
    out = root / "fsrsi.json"
    out.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(f"FS-RSI: {result.get('done', '?')} tasks; see {out}")
