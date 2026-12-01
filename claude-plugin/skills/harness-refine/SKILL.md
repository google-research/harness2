---
name: harness-refine
description: Refine a Claude Code harness (CLAUDE.md, skills, subagents, commands, rules) for a specific task by Propose-Probe-Compose, as in google-research/harness2. Use when asked to improve/optimize/tune the harness or CLAUDE.md for a task, or to "harness2" something.
---

Run (no ground truth needed; each run uses a throwaway copy of the workspace):

```bash
python3 "${CLAUDE_PLUGIN_ROOT}/skills/harness-refine/harness_refine.py" --task "<task>" [--harness DIR] [--workspace DIR] [--k 2] [--model sonnet] [--out harness-refined]
```

It runs a baseline, proposes k candidate harness edits, re-runs the task with each, and composes
a final harness into `--out` plus `REPORT.md`. Review the output, then copy files you accept into
the real CLAUDE.md/.claude. Edits are restricted to CLAUDE.md and .claude/{skills,agents,commands,rules}.
Cost: about 2k+2 Claude runs. Runs use `--setting-sources project`, so user-level config is not applied.
