#!/usr/bin/env bash
# Single-turn batched repo explorer (code-mode helper).
# Collapses sequential list -> grep -> read discovery into one compact call.
# Usage:
#   scripts/agent-explore.sh                   # repo summary, tree (d<=2), manifests
#   scripts/agent-explore.sh <regex> [path]    # batched file counts + top matches + defs
set -euo pipefail

EXCLUDE_DIRS=(.git node_modules yams dist build target .venv vendor .next .gradle .zig-cache zig-out .agent-logs)

if [ "$#" -eq 0 ]; then
  BRANCH=$(git branch --show-current 2>/dev/null || echo "detached")
  HEAD_SHA=$(git rev-parse --short HEAD 2>/dev/null || echo "none")
  DIRTY=$(git status --porcelain 2>/dev/null | wc -l | tr -d ' ')
  echo "=== REPO $(basename "$PWD") | branch=$BRANCH head=$HEAD_SHA dirty=$DIRTY ==="

  echo "--- TREE (depth<=2) ---"
  if command -v fd >/dev/null 2>&1; then
    FD_EXCL=()
    for d in "${EXCLUDE_DIRS[@]}"; do FD_EXCL+=(-E "$d"); done
    fd -d 2 "${FD_EXCL[@]}" . | sort | head -60
  else
    find . -maxdepth 2 \( -name .git -o -name node_modules -o -name yams -o -name dist -o -name build -o -name target -o -name .venv -o -name .agent-logs \) -prune -o -print | sed 's|^\./||' | sort | head -60
  fi

  if [ -f package.json ] && command -v jq >/dev/null 2>&1; then
    echo "--- package.json scripts ---"
    jq -r '.scripts // {} | to_entries[] | "  \(.key): \(.value)"' package.json | head -25
  fi
  if [ -f go.mod ]; then
    echo "--- go.mod ---"
    head -10 go.mod
  fi
  if [ -f pyproject.toml ]; then
    echo "--- pyproject.toml ---"
    grep -E '^(name|requires-python|\[tool\.|\[project\.scripts)' pyproject.toml | head -15 || true
  fi
  if [ -f AGENTS.md ]; then
    echo "--- AGENTS.md headings ---"
    grep -nE '^#{1,3} ' AGENTS.md | head -20 || true
  fi
  exit 0
fi

PATTERN="$1"
TARGET="${2:-.}"
if [ "$TARGET" = "yams" ] || [[ "$TARGET" == *yams/* ]]; then
  echo "refusing to scan yams/ FUSE mount" >&2
  exit 2
fi

if command -v rg >/dev/null 2>&1; then
  RG_GLOBS=()
  for d in "${EXCLUDE_DIRS[@]}"; do RG_GLOBS+=(--glob "!${d}/**"); done
  echo "=== MATCH COUNTS ($PATTERN) ==="
  rg -c "${RG_GLOBS[@]}" -- "$PATTERN" "$TARGET" 2>/dev/null | sort -t: -k2 -nr | head -25 || true
  echo "=== MATCHES (max 5/file, cap 80 lines) ==="
  rg -n --no-heading --max-count 5 "${RG_GLOBS[@]}" -- "$PATTERN" "$TARGET" 2>/dev/null | head -80 || true
else
  echo "=== MATCHES ($PATTERN) ==="
  grep -rnE --exclude-dir=.git --exclude-dir=node_modules --exclude-dir=yams --exclude-dir=.agent-logs -- "$PATTERN" "$TARGET" 2>/dev/null | head -80 || true
fi
