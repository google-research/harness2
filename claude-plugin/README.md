# harness-refine: Claude Code plug-and-play

Install (no Python deps, needs only `python3` and the `claude` CLI):

```
/plugin marketplace add alexevan13/harness2
/plugin install harness-refine@harness-refine
```

Then ask Claude: "use harness-refine to improve my harness for <task>", or run
`python3 <plugin>/skills/harness-refine/harness_refine.py --task "..." --harness . --k 2`.

It runs the task, proposes k harness edits, probes each, and composes a refined harness into
`harness-refined/` with `REPORT.md`. Edits are limited to CLAUDE.md and `.claude/{skills,agents,commands,rules}`.
Each run costs Claude usage (about 2k+2 runs). Runs use `--setting-sources project`.
