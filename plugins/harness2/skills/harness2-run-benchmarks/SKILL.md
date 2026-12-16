---
name: harness2-run-benchmarks
description: Run Harness² refinement sweeps on JobBench (jb), LAB (lab) or WorkBuddy-Bench (wb) with the harness2 CLI, then score them with harness2-judge and summarise with harness2-report. Use when choosing benchmark, subset, executor, recursion mode or budget flags, doing a dry run, resuming a run, or reading results.
---

# Running Harness² benchmarks

Complete setup first (`harness2-setup <bench>` and `harness2-check --bench <bench>`). Model-backed runs cost API money, so start small.

## Pipeline

    harness2 --bench lab --k 1 --mode parallel --only-domains antitrust-competition --max-tasks 1
    harness2-judge --bench lab --k 1 --mode parallel
    harness2-report --bench lab --k 1 --mode parallel

Judging and reporting must use the same benchmark, executor (`--substrate`), subset, `--k`, `--mode` and `--seed` as the refinement run.

End-to-end scripts run check, refine, judge and report in sequence: `bash scripts/run_lab.sh`, `scripts/run_jobbench.sh`, `scripts/run_workbuddy.sh`. Settings: `SUBSTRATE`, `K`, `MODE`, and `SUBSET` for WorkBuddy; extra arguments go to the refinement command.

## Flags (`harness2`)

| Flag | Meaning |
|---|---|
| `--bench {jb,wb,lab}` | Required benchmark |
| `--subset {office,web,code}` | Required for `wb`, invalid for others |
| `--substrate {oc,cx}` | Executor: `oc` OpenCode (default), `cx` Codex |
| `--k K` | Task-level recursion budget, default 1 |
| `--mode`, `--modes` | `parallel` (default) or `sequential`; comma list allowed, `agg`/`seq` accepted |
| `--seed N` | Reproducibly shuffle task order; does not control model sampling |
| `--workers N` | Domains run concurrently (default 1); tasks within a domain stay ordered |
| `--only-domains a,b` | Restrict to named domains |
| `--max-tasks N` | Cap tasks **per domain** |
| `--split {all,train,test}` with `--split-file` | Use a partition from `scripts/split_tasks.py` |
| `--dry-run` | Print the task stream, namespaces and domains; no model calls, nothing written |

`harness2-judge` takes the same identity flags plus `--bases`, which scores the reference (base-harness) executions into `base_judged.json` instead of `judged.json`. `harness2-report` takes them too, and its `--k` accepts a comma list such as `1,2,3`.

## Benchmarks

| Benchmark | Tasks | Notes |
|---|---|---|
| LAB | Legal work | Domains are practice areas. Reports Partial (fraction of criteria passed) and All-pass. A failed judge stays unscored and writes `judge.log`; a Vertex `429 RESOURCE_EXHAUSTED` there means quota, so rerun `harness2-judge` later. |
| JobBench | Professional work | Grouped by occupation. Report the downloaded dataset revision in `dependencies/job-bench-eval/dataset/main/.harness2-download.json`. |
| WorkBuddy-Bench | Office, web, code | Needs Docker; pass one `--subset` to every command after setup. |

## Results and resume

- Default outputs: `runs/lab/`, `runs/jb/`, `runs/wb/<subset>/`, containing task summaries, execution artifacts, adopted harnesses, reflection notes and graded results.
- Repeat the same command to resume. Use a new `HARNESS2_RUNS_DIR` when changing models or task selection; the saved configuration prevents incompatible resumes.
- Failed evaluations stay unscored rather than counting as zero. Refinement and judging exit nonzero when incomplete.
- A real run checks the judge before the first rollout, because the namespace records the judge model and `harness2-judge` refuses a different one.
