#!/usr/bin/env bash
# Deterministic command output wrapper for agentic coding.
# Strips ANSI codes, progress bars, and passing-test chatter; logs raw output
# to .agent-logs/ (gitignored); prints <=20 lines on pass and preserves exact
# error/file:line diagnostics and non-zero exit codes on failure.
set -uo pipefail

if [ "$#" -lt 1 ]; then
  echo "usage: scripts/agent-run.sh <command> [args...]" >&2
  exit 2
fi

LOG_DIR="${AGENT_RUN_LOG_DIR:-.agent-logs}"
MAX_LINES="${AGENT_RUN_MAX_LINES:-150}"
PASS_LINES="${AGENT_RUN_PASS_LINES:-16}"
mkdir -p "$LOG_DIR"

TS=$(date +%Y%m%d-%H%M%S)
SLUG=$(printf '%s' "$1" | tr -cs 'A-Za-z0-9._-' '-' | sed 's/^-//;s/-$//' | cut -c1-32)
[ -n "$SLUG" ] || SLUG="cmd"
LOG_FILE="$LOG_DIR/${TS}-${SLUG}-$$.log"

"$@" >"$LOG_FILE" 2>&1
RC=$?

ln -sfn "$(basename "$LOG_FILE")" "$LOG_DIR/latest.log" 2>/dev/null || true

# Prune older logs beyond newest 50 files
find "$LOG_DIR" -maxdepth 1 -type f -name '*.log' ! -name 'latest.log' -printf '%T@ %p\n' 2>/dev/null \
  | sort -rn | tail -n +51 | cut -d' ' -f2- | xargs -r rm -f 2>/dev/null || true

if command -v python3 >/dev/null 2>&1; then
  python3 - "$LOG_FILE" "$RC" "$MAX_LINES" "$PASS_LINES" <<'PY'
import re, sys

log_path, rc, max_lines, pass_lines = sys.argv[1], int(sys.argv[2]), int(sys.argv[3]), int(sys.argv[4])
raw_text = open(log_path, "r", encoding="utf-8", errors="replace").read()
raw_lines = raw_text.splitlines()

ansi_re = re.compile(r"\x1b(?:\[[0-9;?]*[ -/]*[@-~]|\][^\x07\x1b]*(?:\x07|\x1b\\)|[@-Z\\-_])")
noise_re = re.compile(
    r"^(?:"
    r"\s*(?:✓|✔|PASS|\(pass\))\s+"
    r"|=== RUN\s+"
    r"|=== PAUSE\s+"
    r"|=== CONT\s+"
    r"|--- PASS:"
    r"|ok\s+\S+\s+[0-9.]+s(?:\s+\(cached\))?$"
    r"|\?\s+\S+\s+\[no test files\]$"
    r"|.*::.*PASSED\s+\[\s*\d+%\]$"
    r"|\s*(?:Compiling|Downloading|Downloaded|Fresh|Locking|Updating|Fetching)\s+"
    r"|> Task :\S+\s+(?:UP-TO-DATE|NO-SOURCE|FROM-CACHE)$"
    r"|\s*[\[\]█▓▒░=#>-]{8,}\s*\d*%?$"
    r")"
)
err_re = re.compile(
    r"(?:FAIL|ERROR|Error:|error\[|error TS\d+|panic:|AssertionError|Assertion failed|"
    r"Traceback|SyntaxError|TypeError|ReferenceError|Expected:|Received:|--- FAIL|"
    r"FAILED|fatal:|cannot find|undefined:|no such file|\S+\.[a-zA-Z0-9]+:\d+(?::\d+)?|"
    r"\S+\(\d+,\d+\))"
)

cleaned = []
prev_blank = False
for line in raw_lines:
    if "\r" in line:
        line = line.split("\r")[-1]
    line = ansi_re.sub("", line).rstrip()
    if not line:
        if not prev_blank and cleaned:
            cleaned.append("")
            prev_blank = True
        continue
    if rc == 0 and noise_re.match(line):
        continue
    if rc != 0 and noise_re.match(line) and not err_re.search(line):
        continue
    cleaned.append(line)
    prev_blank = False

while cleaned and cleaned[-1] == "":
    cleaned.pop()

if rc == 0:
    print(f"PASS (exit 0) | {len(raw_lines)} raw -> {len(cleaned)} filtered lines | log: {log_path}")
    tail = [l for l in cleaned if l][-pass_lines:]
    for l in tail:
        print(l)
    sys.exit(0)

print(f"FAIL (exit {rc}) | {len(raw_lines)} raw -> {len(cleaned)} filtered lines | log: {log_path}")
if len(cleaned) <= max_lines:
    for l in cleaned:
        print(l)
    sys.exit(rc)

# Prioritize error lines (+/-2 context) + tail so exact file:line & summary survive
keep_idx = set()
budget = max(20, max_lines - 40)
for idx, l in enumerate(cleaned):
    if err_re.search(l):
        for j in range(max(0, idx - 1), min(len(cleaned), idx + 3)):
            if len(keep_idx) < budget:
                keep_idx.add(j)

tail_start = max(0, len(cleaned) - 35)
for idx in range(tail_start, len(cleaned)):
    keep_idx.add(idx)

sorted_idx = sorted(keep_idx)[:max_lines]
prev = -1
for idx in sorted_idx:
    if prev != -1 and idx > prev + 1:
        print(f"... ({idx - prev - 1} lines omitted) ...")
    print(cleaned[idx])
    prev = idx
print(f"[truncated to {len(sorted_idx)}/{len(cleaned)} filtered lines — full log: {log_path}]")
sys.exit(rc)
PY
  exit "$RC"
fi

# Fallback when python3 is unavailable
RAW_COUNT=$(wc -l < "$LOG_FILE" 2>/dev/null || echo 0)
if [ "$RC" -eq 0 ]; then
  echo "PASS (exit 0) | ${RAW_COUNT} raw lines | log: ${LOG_FILE}"
  sed -E 's/\x1b\[[0-9;?]*[ -/]*[@-~]//g' "$LOG_FILE" | tail -n "$PASS_LINES"
else
  echo "FAIL (exit ${RC}) | ${RAW_COUNT} raw lines | log: ${LOG_FILE}"
  sed -E 's/\x1b\[[0-9;?]*[ -/]*[@-~]//g' "$LOG_FILE" | tail -n "$MAX_LINES"
fi
exit "$RC"
