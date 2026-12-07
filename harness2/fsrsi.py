"""FS-RSI adapter: run the Harness² recursion against the sealed EFS lodging replay.

The adapter shells out to the Node bridge in the agent-console repo for the
executor (Claude + fs-replay MCP) and the business-outcome judge. The editable
surface is a single ``methods.md`` guidance file; the base harness is empty (v0).
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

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
        self.substrate = FsRsiSubstrate()
        channel = ChannelSpec("claude_cli", "claude-opus-5-5", effort="low", steps=120, timeout=3600)
        self.spec = BenchSpec(
            name="fs-rsi",
            runs_root=root / "runs",
            install_mode="workspace_config",
            prompts=BenchPrompts(
                work=(
                    "review a sealed travel-lodging reimbursement claim and issue a "
                    "verdict with the approved amount and any over-standard deduction"
                ),
                domain_word="claim",
            ),
            channels={"proposer": channel, "selector": channel},
        )
        base = {name: "" for name in self.substrate.surface().always_on}
        base["methods.md"] = BASE_GUIDANCE
        harness_tree.write_tree(self.substrate.surface(), base, self.base_harness(), stubs=False)

    def tasks(self, split: str = "all") -> list[str]:
        return _bridge("tasks")

    def domain_of(self, task_id: str) -> str:
        return "travel-lodging"

    def task_prompt(self, task_id: str) -> str:
        return f"Review the travel-lodging reimbursement claim {task_id}."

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
        return (run_dir / "raw-result.txt").is_file()

    def trajectory(self, run_dir: Path, *, obs_trunc: int) -> str:
        return (run_dir / "raw-result.txt").read_text(encoding="utf-8")[:obs_trunc]

    def deliverable_text(self, run_dir: Path) -> str:
        return (run_dir / "raw-result.txt").read_text(encoding="utf-8")

    def score(self, run_dir: Path, task_id: str) -> dict | None:
        return _bridge("score", run_dir, task_id)


class FsRsiProposer(Proposer):
    """Scripted proposer for a first flow test; a model proposer replaces this later."""

    guidance = (
        "当本次金额（核准额或扣减额）无法核定时，审核结论必须为「补充信息」，且建议核准、"
        "额外扣减写「待核对」，不得给出具体金额或 0。住宿明细缺失或读取失败时，逐项指出"
        "缺少的日期与申报项目，保留无法确定的金额。"
    )

    def call(self, mission, context_dir, label, **kwargs) -> Reply:
        context = Path(context_dir)
        workspace = context / "harness"
        if label.startswith("experience."):
            return Reply(label=label, text="NO_ENTRY", ok=True, attempts=1, workspace=None)
        (workspace / "methods.md").write_text(self.guidance, encoding="utf-8")
        return Reply(
            label=label,
            text="<notes>added need_info and missing-lines guidance</notes>",
            ok=True,
            attempts=1,
            workspace=workspace,
        )


def run(root: Path, task_ids: list[str], k: int = 1, mode: str = "agg") -> dict:
    from .core.schedule import run_domain

    adapter = FsRsiAdapter(root)
    proposer = FsRsiProposer(adapter.spec.channels["proposer"])
    return run_domain(
        "travel-lodging",
        task_ids,
        k,
        adapter=adapter,
        prop=proposer,
        runs_root=adapter.spec.runs_root,
        library_root=root / "library" / f"k{k}",
        modes=[mode],
    )


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path("runs/fsrsi"))
    parser.add_argument("--k", type=int, default=1)
    parser.add_argument("--mode", default="agg")
    parser.add_argument("--tasks", nargs="*", default=None)
    args = parser.parse_args()
    root = args.output.expanduser().resolve()
    task_ids = args.tasks or FsRsiAdapter(root).tasks()[:1]
    result = run(root, task_ids, args.k, args.mode)
    out = root / "fsrsi.json"
    out.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(f"FS-RSI: {result.get('done', '?')} tasks; see {out}")
