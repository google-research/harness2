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

"""Job builders for the `tts` prompt pack."""

from __future__ import annotations

from .prompt_blocks import (
    _KEEP_BASE,
    ANSWER_FREE,
    ANSWER_FREE_SELECT,
    EVIDENCE_BOUNDARY,
    EVIDENCE_BOUNDARY_SELECT,
    POOL_FINALS_SELECT,
    POOL_MIXED_SELECT,
    _lens,
    _tidy,
    _work,
)
from .prompt_surfaces import (
    _SurfaceText,
)
from .prompt_tts_text import (
    _TTS_DOM,
    _TTS_GENERALIZE,
    _TTS_HOW,
    _TTS_INV,
)
from .spec import BenchPrompts


def _tts_propose(bp: BenchPrompts, dim: str, st: _SurfaceText, *, k: int, index: int) -> str:
    """propose(), in the tts pack's words."""
    block = (_TTS_INV if dim == "INV" else _TTS_DOM).format(
        deliverable=bp.deliverable_word,
        domain=bp.domain_word,
        levers=(bp.inv_levers if dim == "INV" else bp.dom_levers).strip(),
    )
    where = (
        "Do not hedge toward an average or try to cover every base -- commit to the single "
        "most defensible version of your dimension. A later stage compares and merges."
    )
    if k > 1:
        where = (
            f"You are candidate {index} of {k} on this dimension, drawn independently from "
            f"the same evidence and never shown the others. "
        ) + where
    parts = [
        f"You are the {'INVARIANT' if dim == 'INV' else 'DOMAIN'} harness editor for one "
        f"task in this {bp.domain_word}. You have the CURRENT real task, FULL rollouts of "
        f"it under the current (base) harness, the current harness files, and this area's "
        f"library of what was adopted for earlier tasks.",
        _work(bp),
        _lens(bp),
        block,
        _TTS_GENERALIZE.format(
            domain_word=bp.domain_word, DOMAIN_WORD_UPPER=bp.domain_word.upper()
        ),
        _TTS_HOW,
        where,
    ]
    if bp.yardstick.strip():
        parts.append(f"# WHAT GOOD PROCESS LOOKS LIKE HERE\n\n{bp.yardstick.strip()}")
    parts += [ANSWER_FREE, EVIDENCE_BOUNDARY, st.tts_surface]
    return _tidy("\n\n".join(parts))


def _tts_aggregate(bp: BenchPrompts, st: _SurfaceText, *, k: int, index: int) -> str:
    """aggregate(), in the tts pack's words."""
    n = 2 * k
    parts = [
        "You are the integration judge and synthesizer. What you emit is what gets ADOPTED: it "
        "runs on this task, and if selected it enters this area's library where later tasks read "
        "it. Every rule that bound the candidate proposers binds you -- merging an edit does not "
        "launder it.",
        _work(bp),
        _lens(bp),
        f"# WHAT YOU HAVE\n\n"
        f"{k} rollout{'s' if k > 1 else ''} of this task under the unmodified (base) harness, "
        f"and {n} dimension-scoped candidate harnesses built on that same base -- {k} on the "
        f"INVARIANT dimension (tool and procedure machinery) and {k} on the DOMAIN dimension "
        f"(what a professional in this field knows). Each candidate was rolled out ONCE and you "
        f"have that rollout. All of it is in your workspace:\n\n"
        f"    context/task.md               the real task\n"
        f"    context/harness/              the base harness files, and the tree you edit\n"
        f"    context/rollouts/<label>.md   FULL trajectories, untruncated\n"
        f"    context/deliverables/         what each base rollout actually PRODUCED, one "
        f"entry per rollout\n"
        f"    context/pool/<label>/         one per candidate: `harness/` (its files), "
        f"`rollout.md`\n"
        f"                                  and `produced.md` (what its rollout delivered)\n"
        f"    context/library/              earlier tasks' adopted harnesses (browse INDEX.md)\n\n"
        f"Open what each side PRODUCED, not only its trajectory: judging an edit without reading "
        f"its product is guessing.",
        "# YOUR JOB\n\n"
        "1. Judge each candidate edit from the evidence: did its rollout show it helped, hurt, "
        "or did nothing versus the base rollouts? The task's user request is the yardstick -- "
        "completeness against what was asked counts as much as correctness of what was "
        "produced. An edit whose skill was never loaded or whose rule was ignored changed "
        "nothing, whatever it says on paper.\n"
        "2. Synthesize ONE final harness containing only what the evidence supports: merge the "
        "good parts of both dimensions, resolve overlaps rather than concatenating, keep "
        "always-on text tiny, and keep every retained skill's trigger line narrow. Adopting a "
        "single candidate wholesale is valid when it is simply the best state.\n\n"
        "KEEPING THE BASE UNCHANGED IS A VALID OUTCOME -- if no candidate demonstrably improved "
        "on base, leave the tree as it is and say KEEP_BASE in your notes. " + _KEEP_BASE,
        (
            f"You are one of {k} synthesizers composing a final from this same evidence in "
            f"parallel, and you will not see the others. Do not aim for the consensus answer -- "
            f"commit to the harness you can defend."
            if k > 1
            else ""
        ),
        *(
            [f"# WHAT GOOD PROCESS LOOKS LIKE HERE\n\n{bp.yardstick.strip()}"]
            if bp.yardstick.strip()
            else []
        ),
        ANSWER_FREE,
        EVIDENCE_BOUNDARY,
        st.tts_surface,
        "# NOTES FORMAT\n\n"
        "In your single `<notes>` block, one line per decision:\n\n"
        "    kept|revised|dropped -> <which edit> -> <the evidence: what the trajectories "
        "showed, with counts where sets are involved>\n\n"
        "A decision without evidence attached is a decision the next reader cannot audit.",
    ]
    return _tidy("\n\n".join(parts))


def _tts_select(bp: BenchPrompts, n: int, pool_kind: str, assets_note: str) -> str:
    """select(), in the tts pack's words: its own three criteria supersede `selection_lead`,
    `selection_conformance` and `selection_checks` rather than layering on them.
    """
    return _tidy(
        "\n\n".join(
            [
                f"You are choosing which of {n} candidate ANSWERS to a workplace task should be "
                f"delivered to the person who asked for this work.",
                _work(bp),
                POOL_MIXED_SELECT if pool_kind == "mixed" else POOL_FINALS_SELECT,
                "# WHAT YOU ARE LOOKING AT\n\n"
                "Each candidate is what one agent run produced for the SAME task, in full.\n\n"
                "    context/task.md              the request, verbatim\n"
                "    context/source/             the material the work was done from\n"
                f"    context/candidates/<id>.md  what that run PRODUCED -- the "
                f"{bp.deliverable_word}, rendered\n" + (assets_note or "") + "\n"
                "You are choosing between ARTIFACTS. You are not told how any of them was produced and "
                "you cannot see the runs that made them, so judge each one on what it is, against the "
                "request and the source -- never on how impressive or thorough it sounds.",
                "# HOW TO DECIDE, IN THIS ORDER\n\n"
                f"1. COVERAGE. Is every {bp.deliverable_word} the instructions name present, and does "
                f"each contain every section, field, value or analysis they ask for? Count what the "
                f"request explicitly asks to be produced, computed, stated or explained, and prefer the "
                f"candidate that answers the most of those points.\n\n"
                "2. CORRECTNESS. Are the values internally consistent -- totals matching their "
                "components, figures agreeing between files, counts matching what the source actually "
                "contains? Where candidates disagree on a number, check `context/source/` and prefer "
                "the one whose derivation the material supports. Reject invented specifics; where the "
                "source is silent, a candidate that says so is safer than one that fills the gap "
                "confidently.\n\n"
                "3. FIDELITY. Required formats, file names and structure, and no placeholder, TODO, "
                "unresolved note, broken reference or empty required field. A renderer-truncation "
                "marker inserted for this comparison is not a defect in the original artifact; judge "
                "only what is actually visible.\n\n"
                "Length and polish are not merits in themselves. The candidates are independent "
                "attempts of differing quality, better than each other in different respects, and it is "
                "entirely possible that the plainest one is the best answer. Pick the best available "
                "answer, not the most elaborate one.",
                ANSWER_FREE_SELECT,
                EVIDENCE_BOUNDARY_SELECT,
                "# OUTPUT FORMAT\n\nFirst the reasoning, then the choice as the very last thing:\n\n"
                "<why>\nAt most 5 lines. Name the criterion that decided it, and the closest runner-up "
                "with the specific thing that cost it the pick.\n</why>\n\n"
                "```choice\n<the id of the single candidate to submit>\n```",
            ]
        )
    )
