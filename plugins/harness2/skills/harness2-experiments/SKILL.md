---
name: harness2-experiments
description: Plan and compare Harness² experiments: parallel vs sequential recursion, recursion budget k, seeded task order, domain-stratified train/test splits with scripts/split_tasks.py, base-harness baselines, output directories, and network restrictions that stop executors from fetching public benchmark rubrics. Use when designing, reproducing or interpreting Harness² runs.
---

# Harness² experiments

See `docs/EXPERIMENTS.md`.

## Recursion modes

Both modes start with `k` reference executions of the same base harness.

- **Parallel** (`--mode parallel`): proposes and probes `k` general (invariant) and `k` domain-specific candidates; each of `k` compositions uses the full candidate pool and execution evidence.
- **Sequential** (`--mode sequential`): runs `k` Propose–Probe–Compose steps, carrying the refined harness and accumulated evidence forward.
- `--k 1` is one Propose–Probe–Compose step followed by reflection after adoption.

After adoption, reflection stores the adopted harness and evidence-supported lessons in a per-domain library. Tasks in a domain run in order and read only earlier entries; libraries are separated by benchmark, executor, mode, budget and seed.

## Task selection and splits

- `--dry-run` previews the selected tasks and available domains without model calls.
- Create a reproducible, domain-stratified partition (source tree required):

      python scripts/split_tasks.py --bench lab --seed 42 --output splits/lab.json
      harness2 --bench lab --split-file splits/lab.json --split test --mode parallel

  `--bench` is `jb`, `lab` or `wb`; `--subset` is required for `wb` and only for `wb`. Defaults: `--seed 42`, `--train-fraction 0.5` (must be between 0 and 1). The script refuses to overwrite an existing output file.

## Baselines

`harness2-judge --bases` scores a namespace's reference executions into `base_judged.json` beside `judged.json`. `harness2-report` covers the refined harness only.

## Reproducibility

- Keep task selection, executor, improver, judge and web access fixed when comparing budgets or modes.
- Use the same benchmark, executor, subset, `k`, mode and seed for refinement, judging and reporting.
- Use a distinct `HARNESS2_RUNS_DIR` when changing models, task selection, budget or mode.
- For JobBench, report the dataset revision recorded in `dependencies/job-bench-eval/dataset/main/.harness2-download.json`.

## Web access

Executor network access is unrestricted and Codex runs with its sandbox disabled. All three benchmarks are public, and JobBench publishes each task's `RUBRICS.json` on Hugging Face. After setup, block these hosts for the executor at the network level (egress firewall or DNS policy):

- `huggingface.co`, `hf.co`, `*.hf.co`
- `github.com`, `raw.githubusercontent.com`

Setup itself needs these hosts, so block them only during runs. Report the restrictions used alongside results.
