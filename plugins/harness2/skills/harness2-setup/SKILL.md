---
name: harness2-setup
description: Install Harness² (recursive agent harnessing), run its credential-free local demo, configure Vertex AI models in .env, install the JobBench, LAB or WorkBuddy-Bench benchmarks with harness2-setup, verify with harness2-check, and set up the optional Codex executor with harness2-bridge. Use when getting Harness² running or diagnosing setup and credential problems.
---

# Harness² setup

Harness² refines an agent's **harness** (system prompt, guardrails, memory, tool guidance, subagents, skills, scripts and plugins) without changing model weights. Docs: `README.md`, `docs/SETUP.md`, `docs/BENCHMARKS.md`, `docs/EXPERIMENTS.md`.

## Requirements

- Linux and Python 3.12 for benchmark runs (the package also supports 3.13), plus [uv](https://docs.astral.sh/uv/getting-started/installation/).
- Model-backed benchmarks also need Node.js 20+, the Google Cloud CLI (`gcloud`), and per benchmark: Pandoc and Poppler for LAB, Docker for WorkBuddy-Bench.

On Debian/Ubuntu: `sudo apt-get install -y git curl unzip ca-certificates pandoc poppler-utils`

## Install and local demo

From the repository root:

    uv venv --python 3.12 .venv
    source .venv/bin/activate
    uv pip install -e '.[render]'
    harness2-demo --output runs/demo --k 2

`harness2-demo` runs both recursion modes with deterministic editors and real Python executions on two small ledger tasks. It needs no model credentials. Options: `--output`, `--k`, `--mode {parallel,sequential,both}`. It writes `demo.json` (task statuses, execution and editor call counts) plus `runs/`, `executions/`, `library/` and `sources/` under the output directory.

## Models and credentials

    cp .env.example .env
    # edit .env: GOOGLE_CLOUD_PROJECT, HARNESS2_SOLVER_MODEL, HARNESS2_JUDGE_MODEL
    gcloud auth application-default login

| Variable | Meaning |
|---|---|
| `GOOGLE_CLOUD_PROJECT` | Vertex AI project |
| `GOOGLE_CLOUD_LOCATION` | Vertex region, defaults to `global` |
| `HARNESS2_SOLVER_MODEL` | Executor model in OpenCode `provider/model` form |
| `HARNESS2_IMPROVER_MODEL` | Improver model, same form; empty uses the executor |
| `HARNESS2_JUDGE_MODEL` | Bare judge model ID (the adapter adds the Vertex prefix) |
| `HARNESS2_RUNS_DIR` | Output root; empty keeps `runs/` |
| `HARNESS2_CODEX_*` | Codex executor endpoint settings (see below) |
| `HARNESS2_JUDGE_BASE_URL`, `HARNESS2_JUDGE_API_KEY` | Optional separate JobBench judge endpoint |

Shell variables take precedence over `.env`. Authentication alternatives: `gcloud auth application-default login --no-browser`, `GOOGLE_APPLICATION_CREDENTIALS` with a service-account key, or `--impersonate-service-account=<account>`. Keep `gcloud` on `PATH`: the check runs `gcloud auth application-default print-access-token`.

Agents and judges started by Harness² do not inherit the tokens listed in `SCRUB_ENV` (`harness2/config.py`), such as `GITHUB_TOKEN`.

## Install a benchmark

    harness2-setup lab            # or: jb, or: wb [--subset office|web|code]
    harness2-check --bench lab

- `harness2-setup <bench> --dry-run` previews setup without changing anything.
- `harness2-setup wb` without `--subset` installs office, web and code.
- Setup clones pinned upstream revisions under `dependencies/`, applies the patches in `third_party/`, creates each benchmark's own `.venv` inside its checkout (do not activate those), and downloads task data.
- WorkBuddy setup requires `HARNESS2_SOLVER_MODEL` to be a `google-vertex/gemini...` ID, `HARNESS2_JUDGE_MODEL` a bare `gemini...` ID, and `GOOGLE_CLOUD_PROJECT` set. Rerun setup after changing the WorkBuddy solver or judge model. Read the upstream Tencent license before using WorkBuddy-Bench.
- `harness2-check` verifies dependencies, credentials and configuration without calling a model. It does not test whether the account can serve a model.

## Codex executor

    uv pip install -e '.[render,bridge]'
    harness2-bridge                 # WorkBuddy: harness2-bridge --host 0.0.0.0

Run the bridge in a separate session. It serves a local Responses API endpoint for Gemini on Vertex and prints the `HARNESS2_CODEX_*` values to add to `.env`. Then pass `--substrate cx` to setup, check, refinement, judging and reporting. Rerun setup after changing the Codex endpoint or model; `harness2-check` reports stale configuration until then. Codex runs with its sandbox disabled.

## Wheel installations

A wheel ships only the `harness2` package; `scripts/split_tasks.py` needs the source tree. Work from a dedicated directory, since `.env`, `dependencies/` and `runs/` resolve there.
