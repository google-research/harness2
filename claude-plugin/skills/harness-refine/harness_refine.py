#!/usr/bin/env python3
"""Propose-Probe-Compose for Claude Code harnesses (after google-research/harness2).

Runs a task with the current harness (CLAUDE.md + .claude/{skills,agents,commands,rules}),
proposes k candidate harness edits, probes each by re-running the same task, then composes
a refined harness from the contrasts between runs. No ground truth needed.
Edits are limited to harness files; settings.json and hooks are never touched.
"""
import argparse, json, os, re, shutil, subprocess, sys, tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

CLAUDE = os.environ.get("CLAUDE_BIN", "claude")
ALLOWED = re.compile(r"^(CLAUDE\.md|\.claude/(skills|agents|commands|rules)/[\w.-]+(/[\w.-]+)*\.(md|py|sh|json))$")
MAX_FILE = 20_000


def clip(s, n):
    s = str(s)
    return s if len(s) <= n else s[:n] + f"...(+{len(s) - n} chars)"


def load_harness(root):
    root = Path(root)
    files = {}
    for p in root.rglob("*"):
        rel = p.relative_to(root).as_posix()
        if p.is_file() and ALLOWED.match(rel):
            files[rel] = p.read_text(errors="replace")
    return files


def apply_edits(files, edits):
    """Return a new harness dict; reject any path outside the allowlist (no mutation of input)."""
    new = dict(files)
    for path, content in (edits or {}).items():
        if not ALLOWED.match(path) or ".." in path.split("/"):
            raise ValueError(f"edit path not allowed: {path}")
        if content is None:
            new.pop(path, None)
        elif isinstance(content, str) and len(content) <= MAX_FILE:
            new[path] = content
        else:
            raise ValueError(f"bad content for {path}")
    return new


def extract_json(text):
    i, j = text.find("{"), text.rfind("}")
    if i < 0 or j < i:
        raise ValueError("no JSON object in model reply")
    return json.loads(text[i : j + 1])


def render(stream):
    lines = []
    for ln in stream.splitlines():
        try:
            ev = json.loads(ln)
        except json.JSONDecodeError:
            continue
        t = ev.get("type")
        content = (ev.get("message") or {}).get("content")
        if t == "assistant" and isinstance(content, list):
            for b in content:
                if b.get("type") == "text":
                    lines.append(f"[ASSISTANT] {clip(b['text'], 1500)}")
                elif b.get("type") == "tool_use":
                    lines.append(f"[ACTION] {b['name']} {clip(json.dumps(b.get('input')), 600)}")
        elif t == "user" and isinstance(content, list):
            for b in content:
                if b.get("type") == "tool_result":
                    lines.append(f"[OBSERVATION] {clip(b.get('content'), 600)}")
        elif t == "result":
            lines.append(f"[FINAL] {clip(ev.get('result', ''), 2000)} (turns={ev.get('num_turns')})")
    return "\n".join(lines) or "(empty trajectory)"


def run(args, cwd, timeout):
    try:
        p = subprocess.run(args, cwd=cwd, capture_output=True, text=True, timeout=timeout, stdin=subprocess.DEVNULL)
        return p.stdout
    except subprocess.TimeoutExpired as e:
        return (e.stdout or b"").decode(errors="replace") if isinstance(e.stdout, bytes) else (e.stdout or "")


def execute(task, files, workspace, model, timeout):
    """Run the task in a throwaway copy of workspace with exactly this harness installed."""
    tmp = Path(tempfile.mkdtemp(prefix="h2c-"))
    try:
        if workspace:
            shutil.copytree(workspace, tmp, dirs_exist_ok=True, ignore=shutil.ignore_patterns(".git", "node_modules"))
        for rel, content in files.items():
            dest = tmp / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_text(content)
        out = run([CLAUDE, "-p", task, "--model", model, "--output-format", "stream-json", "--verbose",
                   "--setting-sources", "project", "--permission-mode", "acceptEdits",
                   "--allowedTools", "Bash,Edit,Write,Read,Glob,Grep"], tmp, timeout)
        return render(out)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def ask(prompt, model, timeout=600):
    out = run([CLAUDE, "-p", prompt, "--model", model, "--output-format", "json",
               "--setting-sources", "project", "--tools", ""], tempfile.gettempdir(), timeout)
    return extract_json(json.loads(out)["result"])


def fmt(files):
    return "\n".join(f"--- {p} ---\n{c}" for p, c in files.items()) or "(no harness files yet)"


SCHEMA = ('Reply with ONE JSON object only. Edits map harness-relative path -> full new file content '
          '(null deletes). Allowed paths: CLAUDE.md, .claude/skills/<n>/SKILL.md (needs YAML frontmatter '
          'with description), .claude/agents/*.md, .claude/commands/*.md, .claude/rules/*.md. Keep CLAUDE.md short.')


def refine(task, harness, workspace, k, model, timeout):
    files = load_harness(harness) if harness else {}
    base = execute(task, files, workspace, model, timeout)
    prop = ask(f"""You improve an agent harness for Claude Code.
TASK:\n{task}\n\nCURRENT HARNESS:\n{fmt(files)}\n\nBASELINE RUN:\n{base}\n
Propose {k} distinct candidate harness edits. Each tests one hypothesis about what made the run
slow, wrong or wasteful; mix general (invariant) and task-specific (domain) ideas.
{SCHEMA}
Format: {{"candidates":[{{"name":"..","rationale":"..","edits":{{..}}}}]}}""", model)
    cands = []
    for c in prop.get("candidates", [])[:k]:
        try:
            cands.append((c, apply_edits(files, c.get("edits"))))
        except ValueError as e:
            print(f"skip candidate {c.get('name')}: {e}", file=sys.stderr)
    with ThreadPoolExecutor(max_workers=max(1, len(cands))) as ex:
        runs = list(ex.map(lambda cf: execute(task, cf[1], workspace, model, timeout), cands))
    probes = "\n\n".join(f"### CANDIDATE {c['name']}: {c.get('rationale')}\nEDITS: {json.dumps(c.get('edits'))[:3000]}\nRUN:\n{r}"
                         for (c, _), r in zip(cands, runs))
    comp = ask(f"""Compose the best harness from contrasting executions (no ground truth: judge by
correctness evidence in the trajectories, fewer wasted steps, and fewer errors).
TASK:\n{task}\n\nORIGINAL HARNESS:\n{fmt(files)}\n\nBASELINE RUN:\n{base}\n\n{probes}\n
Adopt only edits whose effect is supported by the runs; drop the rest.
{SCHEMA}
Format: {{"rationale":"..","edits":{{..}}}} (edits relative to the ORIGINAL harness)""", model)
    return apply_edits(files, comp.get("edits")), comp.get("rationale", ""), base, probes


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--task", help="task prompt (or use --task-file)")
    ap.add_argument("--task-file")
    ap.add_argument("--harness", help="dir holding CLAUDE.md/.claude to start from (default: none)")
    ap.add_argument("--workspace", help="project dir copied per run (default: empty dir)")
    ap.add_argument("--k", type=int, default=2, help="candidate harnesses to probe")
    ap.add_argument("--model", default="sonnet")
    ap.add_argument("--timeout", type=int, default=900)
    ap.add_argument("--out", default="harness-refined")
    a = ap.parse_args()
    task = a.task or Path(a.task_file).read_text()
    final, why, base, probes = refine(task, a.harness, a.workspace, a.k, a.model, a.timeout)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    for rel, content in final.items():
        (out / rel).parent.mkdir(parents=True, exist_ok=True)
        (out / rel).write_text(content)
    (out / "REPORT.md").write_text(f"# Rationale\n{why}\n\n# Baseline run\n{base}\n\n# Probes\n{probes}\n")
    print(f"refined harness -> {out}/  ({len(final)} files)\n{why}")


if __name__ == "__main__":
    main()
