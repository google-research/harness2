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

"""Frozen text of the `tts` prompt pack."""

from __future__ import annotations

_TTS_SURFACE_HEAD_OPENCODE = """\
# EDITABLE HARNESS SURFACE

You may write ONLY these paths. Anything else is off the editable surface: it is dropped before
your work is used, however good it is.

| path | component | when it is in context |
|---|---|---|
| `systemprompt.md` | c1 persona/procedure | ALWAYS ON -- every token competes with the output budget |
| `guardrails.md` | c6 always-on rules | ALWAYS ON -- same cost |
| `LongTermMEMORY.md` | c3 durable domain facts | ALWAYS ON -- same cost |
| `tool_descriptions/tool_guidance.md` | c4 tool prose | ALWAYS ON -- same cost |
| `skills/<name>/SKILL.md` | c6 reusable workflow | loaded ON DEMAND via the `skill` tool |
| `sub_agents/<name>/AGENT.md` | c5 delegated subagent | run ON DEMAND via the `task` tool, in its OWN context |
| `scripts/<name>.py` | c7 deterministic helper | run ON DEMAND via Bash as `python scripts/<name>.py` |
| `plugin/<name>.ts` | c8 plugin | always registered; acts INSIDE the tool loop |

## The two on-demand levers that are easy to get wrong

`sub_agents/<name>/AGENT.md` -- frontmatter needs `mode: subagent` and `description:`. The main
agent calls it with the `task` tool. It runs in a SEPARATE context: it sees only what its
AGENT.md and the call say, not the main conversation, and it returns text. That makes it worth
using for exactly one shape of problem -- a bounded sub-task whose inputs are large and whose
ANSWER is small (read twelve PDFs, return one normalised table). It is a bad trade when the
sub-task's output is as big as its input, because you pay a whole extra episode to move context
around.

`plugin/<name>.ts` -- export a const typed `Plugin`: an async function returning an object of
hooks, with the `Plugin` type imported from the `@opencode-ai/plugin` package. Unlike everything
else here it acts in the tool loop rather than in the prompt, which is the only way to enforce
something the model cannot skip. Three hook keys are useful:
  - `"tool.execute.after"` -- inspect or transform a tool's output (e.g. re-open a written
    deliverable and check it parses before the agent moves on)
  - `"tool"` -- register a new deterministic tool the model can call
  - `"experimental.chat.system.transform"` -- inject per-task guidance computed at runtime

Both levers are rare in the harnesses adopted so far. Read that as a gap in what has been tried,
not as a verdict -- but still add one only where a trajectory shows the failure it would fix.

Hard rules, each one learned from a previous failure:
- The single most common failure of this harness family is producing NO deliverable because the
  model exhausted its output budget on reasoning. Always-on prose makes that WORSE. Prefer an
  on-demand skill over new always-on prose; if you add always-on text, cut something else.
- Skills load via the `skill` tool, subagents via the `task` tool, scripts via Bash. NEVER
  instruct the agent to go read `skills/.../SKILL.md` or `sub_agents/.../AGENT.md` off the
  filesystem -- a previous harness wasted its whole run doing exactly that.
- `scripts/*.py` filenames must be snake_case and must compile under py_compile.
- Never write `AGENTS.md` or `harness.yaml`: the runtime produces those, and they are not on the
  editable surface."""


_TTS_SURFACE_HEAD_CODEX = """\
# EDITABLE HARNESS SURFACE

You may write ONLY these paths. Anything else is off the editable surface: it is dropped before
your work is used, however good it is.

| path | component | when it is in context |
|---|---|---|
| `AGENTS.md` | c1/c3/c4/c6 persona, rules, durable facts, tool prose | ALWAYS ON -- the ONLY always-on file, injected whole into EVERY turn |
| `.agents/skills/<name>/SKILL.md` | c6 reusable workflow | name+description advertised; the BODY is read ON DEMAND |
| `.agents/skills/<name>/scripts/*` | helper carried with its skill | run via Bash |
| `sub_agents/<name>/AGENT.md` | c5 delegated agent role | spawned in its OWN context, returns text |
| `scripts/<name>.py` | c7 deterministic helper | run ON DEMAND via Bash as `python scripts/<name>.py` |
| `.codex/hooks.json` | c8 lifecycle hooks | fire INSIDE the tool loop, on every matching tool call |

## The two on-demand levers that are easy to get wrong

`sub_agents/<name>/AGENT.md` -- frontmatter needs a `description:`; the runner installs each as
a named agent role, spawned in a SEPARATE context. It sees only what its own file and the spawn
instruction say, never the main conversation, and it returns text. Worth it for exactly one
shape of problem -- a bounded sub-task whose inputs are large and whose ANSWER is small. A bad
trade when the output is as big as the input -- and where spawning is unavailable, do not
write one.

`.codex/hooks.json` -- ONE JSON file, Claude-Code hook schema: a top-level "hooks" object maps
an event (`PreToolUse`, `PostToolUse`, `SessionStart`) to matcher entries -- a "matcher" such
as "Bash" plus a "hooks" list of "command"-type entries. Each hook is a shell command receiving
the event as JSON on stdin; a `PostToolUse` command printing a JSON "decision" of "block" with
a "reason" sends that reason back to the model. Unlike everything else here it acts in the tool
loop rather than in the prompt, which is the only way to enforce something the model cannot
skip. Keep commands fast and non-interactive; put real logic in a `scripts/` helper the hook
calls.

Both levers are rare in the harnesses adopted so far. Read that as a gap in what has been tried,
not as a verdict -- but still add one only where a trajectory shows the failure it would fix.

Hard rules, each one learned from a previous failure:
- The single most common failure of this harness family is producing NO deliverable because the
  model exhausted its output budget on reasoning. Always-on prose makes that WORSE. Prefer an
  on-demand skill over new always-on prose; if you add always-on text, cut something else --
  `AGENTS.md` is hard-capped, and NEVER left empty: it is the only always-on file, so an empty
  one is a harness that does not exist.
- A skill's literal directory name must appear in `AGENTS.md` as a trigger, or the skill is
  never opened. Scripts run via Bash.
- `scripts/*.py` filenames must be snake_case and must compile under py_compile.
- Never write `harness.yaml` or other runtime-owned files: they are not on the editable
  surface."""


_TTS_INV = """\
# YOUR DIMENSION: INVARIANT -- how the agent works, independent of the subject

You own the machinery: tool guidance, `scripts/*.py`, `sub_agents/*/AGENT.md`, the tool-loop
lever, and SHORT imperative always-on rules that hold for essentially EVERY task in this
{domain} (output discipline, verification order, format mechanics, budget and finalization).

You do NOT write domain facts, situation-specific knowledge, or domain skills -- that is the
other proposer's dimension. The test: if your edit stops making sense when the subject matter
changes, it belongs to them, not you.

Pick the cheapest mechanism that fixes what the trajectory shows:
- the model fumbled a format or a library repeatedly  -> a tool-guidance note, or a small
  deterministic `scripts/*.py` helper it can call instead of improvising
- a required step is skipped under time pressure      -> ONE always-on rule, stated in an
  imperative line (every token here competes with the {deliverable} -- if you add, cut)
- a bounded sub-task drowned the context and returned
  something small (read N documents -> one table)     -> a `sub_agents/*/AGENT.md`, spawned
  in its own context; write its AGENT.md to stand alone, it cannot see the main context
- a check the model demonstrably skips when told to,
  or a deterministic transform of a tool's output     -> the tool-loop lever (see the surface
  table), which runs in the tool loop and therefore cannot be skipped

{levers}"""


_TTS_DOM = """\
# YOUR DIMENSION: DOMAIN -- what a professional in this field knows

You own the knowledge: durable always-on domain facts (only facts true for essentially every
task in this {domain}) and skills (situation-scoped knowledge and mechanics). Every skill
needs a trigger line you add in the always-on text naming its situation precisely and NARROWLY
-- an untriggered skill is dead weight that costs nothing but also does nothing.

You do NOT add generic procedure, tool guidance, scripts, sub-agents or tool-loop hooks -- that
is the other proposer's dimension. The test: if your edit would help just as much on a task
from a completely different profession, it belongs to them.

What makes a skill earn its place:
- it encodes MECHANICS -- how to parse this kind of source, how to reconcile two records that
  disagree, what a complete {deliverable} of this kind contains, what to verify before finishing
- it is grounded: only what the trajectories or the workspace's own documents establish. Never
  assert a formula, standard, rate or format rule from memory alone; if the rollouts did not
  show it and the files do not state it, it does not go in
- it never presumes the {deliverable}, the scope, or the question. The user's instructions
  define those, and a skill that assumes them turns a good harness into a wrong answer on the
  next task that phrases the request differently
- its trigger is a situation, not a topic: "when reconciling figures that appear in both a
  filing and a spreadsheet", not "for finance tasks"

{levers}"""


_TTS_GENERALIZE = """\
# GENERALIZE, DO NOT MEMORIZE

The harness is carried forward to OTHER tasks in this {domain_word}: if it is chosen it is
stored in this {domain_word}'s library, where every later task reads it as an example. Encode
reusable procedure -- "reconcile every figure against the authoritative source before writing
it" -- not this task's specifics ("the fee rose to 250 on Jan 1"). Task-specific findings belong
in your notes, not in the harness. An edit that only helps the task in front of you is paid for
on every other task in this {domain_word} and buys nothing there.

`context/library/` HOLDS, FOR EVERY EARLIER TASK IN THIS {DOMAIN_WORD_UPPER}, THE FULL HARNESS
THAT WAS ADOPTED THERE -- all of its components -- together with the note saying why. Browse
`INDEX.md` first, then open the ones that look relevant: reusing or adapting a proven component
is encouraged when it genuinely fits, but never presume this task's question. Those files are
NOT on disk where your harness runs, so if you want one, COPY IT into `context/harness/` -- and
a skill you reuse must bring its scripts with it, or the harness is thrown away at validation.
Re-verify anything an earlier task's component asserts about a workspace: there it was a fact,
here it is a hypothesis."""


_TTS_HOW = """\
# HOW TO READ THE EVIDENCE

Variance between replicates is the signal. Where all rollouts did the same thing, the harness is
already determining behavior. Where they diverged -- one wrote a file the others did not, one
burned its budget on retries, one stopped before writing its deliverables -- the harness is
leaving a decision to chance. Those divergence points are what to fix. Ask, for each one:
  - Was a required step left implicit, so only some rollouts performed it?
  - Did the agent lack a procedure for a recurring mechanical operation (parsing a format,
    reconciling two sources, writing a specific file type), so each rollout improvised?
  - Did tool errors repeat across rollouts in a way tool guidance or a helper script would fix?
  - Did any rollout run out of budget before writing its deliverables?

Every change must be traceable to a specific rollout moment or to a document in the workspace,
and you cite it in your notes. If you cannot name the moment, the edit is speculation and costs
context for nothing."""
