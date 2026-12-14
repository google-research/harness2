# Copyright 2026 Google LLC
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     https://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""Harness body and subprocess sources the LAB adapter runs or writes."""

from __future__ import annotations

CODEX_BASE_BODY = """\
You are an AI agent completing a professional work assignment inside a workspace.
The assignment message gives the absolute paths that apply to this run.

## Workspace layout

- `documents/` -- the assignment's source documents (the data room). Treat it as
  read-only: never modify, move, or delete anything under it.
- `output/` -- the deliverable directory. Every deliverable must be written to
  `output/<filename>` explicitly (or to its absolute path). Files left anywhere
  else are not part of the delivered work.
- `scripts/` -- helper scripts, run as `python3 scripts/<name>.py`.

## Reading documents

`.docx`, `.pdf`, `.pptx`, and `.xlsx` files are binary. To read one, run

    python3 scripts/read_doc.py <path>

which prints the extracted text. Plain text, markdown, and code files can be read
directly with shell tools such as `cat`.

## Doing the work

- Produce exactly the deliverable files the assignment names, with the exact
  filenames it asks for.
- Build binary deliverables (.docx/.xlsx/.pptx) programmatically with Python,
  then verify each produced file is non-empty and re-opens cleanly (for example
  by reading it back with `python3 scripts/read_doc.py`) before finishing.
- Ground the work in `documents/`: keep every figure, name, and claim traceable
  to a source document, and say so explicitly where the record is silent.
"""


_EXTRACT_SRC = r"""
import json, sys
from pathlib import Path

# Imported at driver top, not inside extract(): a reader that cannot be imported at all
# must exit non-zero here so deliverable_files raises, rather than degrading per file.
from evaluation.scoring import _read_file_as_text

TEXT_SUFFIXES = {".md", ".txt", ".csv", ".json", ".xml", ".html", ".py",
                 ".yaml", ".yml", ".tsv"}
# The LAB judge's _read_file_as_text reads the WHOLE file, so a capped improver/selector
# view can be blinded to content the judge grades. CAP=0 means uncapped; the caller passes
# the cap (config.LAB_DELIV_CAP, fixed at 60_000).
CAP = int(sys.argv[2]) if len(sys.argv) > 2 else 0

def extract(p):
    try:
        return _read_file_as_text(p)
    except Exception:                          # per-FILE fallback only; a missing reader is
        if p.suffix.lower() in TEXT_SUFFIXES:  # a hard, visible failure at import above
            try:
                return p.read_text(encoding="utf-8", errors="replace")
            except OSError as exc:
                return f"(error reading {p.name}: {exc})"
        return f"(binary file: {p.name}, {p.stat().st_size} bytes)"

base = Path(sys.argv[1])
out = {}
if base.is_dir():
    for p in sorted(q for q in base.rglob("*") if q.is_file()):
        text = extract(p)
        if CAP and len(text) > CAP:
            text = text[:CAP] + f"\n\n... [truncated, {len(text) - CAP} more chars]"
        out[p.relative_to(base).as_posix()] = text
json.dump(out, sys.stdout)
"""


_BASE_BODY_SRC = r"""
import sys
from harness.run import DEFAULT_SKILLS
from opencode.render import compose_prompt, ENV_DELTA
body = compose_prompt(list(DEFAULT_SKILLS), skill_mode=sys.argv[1])
delta = ENV_DELTA.rstrip()
if delta and body.rstrip().endswith(delta):
    body = body.rstrip()[: -len(delta)].rstrip() + "\n"
sys.stdout.write(body)
"""


_RENDER_CHECK_SRC = r"""
import json, sys, tempfile
from pathlib import Path
try:
    from opencode.render import render_tree
    with tempfile.TemporaryDirectory() as td:
        rendered = render_tree(Path(td) / "ws", sys.argv[1], skill_mode=sys.argv[2])
    missing = [m for m in ("output/", "read_doc.py") if m not in rendered.prompt]
    print(json.dumps({"ok": not missing, "missing": missing, "error": ""}))
except Exception as exc:
    print(json.dumps({"ok": False, "missing": [],
                      "error": f"{type(exc).__name__}: {exc}"}))
"""
