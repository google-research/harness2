# AGENTS.md — harness2

Keep project instructions in `AGENTS.md` only. Never create `CLAUDE.md`, `GEMINI.md`, or separate agent-specific rules.

Fork of upstream `google-research/harness2` adding `PiSubstrate` (`harness2/substrate/pi.py`, `PI_SUBSTRATE_MODEL` in `harness2/config.py`) on branch `pi-substrate-v2`. Python 3.12+ (`>=3.12,<3.14`), zero core third-party runtime dependencies (optional extras: `render`, `bridge`).

## Pinned Invariants
- **Verify:** `./scripts/agent-run.sh uv run ruff check .` (or `.venv` `ruff check .`) and `./scripts/agent-run.sh python tests/test_pi_substrate_unit.py` (deterministic, no model calls).
- **Explore in 1 turn:** `./scripts/agent-explore.sh [pattern] [harness2/]` or LSP (`pyright`).
- **Remotes & upstream sync:** `origin` (`google-research/harness2`) is fetch-only — NEVER push to `origin` or rewrite commits reachable from `origin/main`. Fork work targets `pi-substrate-v2` on `fork` (`ouryuk/harness2`) / `private` (`ouryuk/harness2-private`).
- **Vendored trees:** never hand-edit `dependencies/` or `third_party/` (leave `third_party/jb_runner/codex_base_harness/AGENTS.md` untouched).
- **Core package & CLI accuracy:** keep core package stdlib-only on Python 3.12+; `--substrate` CLI accepts `oc` or `cx` only (`PiSubstrate` is programmatic, default route `zai/glm-5.3`).
- **Verification policy:** no new example-based unit tests or e2e tests; verify invariants with strict types, `ruff`, and property-based tests. Live agent test (`tests/test_pi_substrate.py`) requires `pi` and model credentials.
- **Discipline:** minimal scoped diffs; terse factual replies.

## Compaction Guidance
Preserve across `/compact`:
1. Modified `harness2/substrate/pi.py`, `harness2/config.py`, CLI/schema interfaces, and fork base (`pi-substrate-v2` vs `origin/main`).
2. Exact failing `ruff` or `tests/test_pi_substrate_unit.py` file:line diagnostics and `.agent-logs/` path.
3. Active invariants (never push to `origin`, never edit `dependencies/` or `third_party/`, zero core runtime deps).
4. Modified files and remaining checks.

## Pointers (Read On Demand)
- **Docs:** `README.md`, `docs/{SETUP,BENCHMARKS,EXPERIMENTS}.md`
- **Code & tests:** `pyproject.toml`, `harness2/{substrate/pi.py,config.py,cli/}`, `tests/test_pi_substrate_unit.py`
