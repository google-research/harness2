# External validation for adopted lessons

Harness²'s harnessing-level recursion stores each adopted harness together with
evidence-supported lessons (`EXPERIENCE.md`, as cue/lesson/evidence triples)
in a per-domain library, and later tasks read those entries to guide further
refinement. This note describes a gap we ran into when using that loop
outside the bundled benchmarks, and an external validation pattern that
closed it for us. It is a practice report and a question, not a proposal to
change the library format.

## The gap: adoption is not evidence

Task-level recursion is explicitly designed to work without ground-truth
feedback: candidates are probed on the same task and composed from
behavioral contrasts between executions. That is a strength for generating
and ranking candidates. But it means the signal that gets a harness — and
its lessons — adopted is produced by the same side of the system that
generated the candidates. Once a lesson enters the library, later tasks
treat it as prior knowledge. Nothing in the loop records whether the
adopted harness actually helped or hurt on subsequent, independent tasks:
there is no per-lesson gain/regression record, and no mechanism that
demotes a lesson that keeps being applied and keeps failing.

In our own earlier controlled experiments with skill selection, this exact
shape produced measurable self-reinforcement: giving new skills a prior
credit boost made selection worse than having no ledger at all
(measured −0.125 on our task set), because the boost fed back into the
choices that generated the next round of evidence. Real outcome records
fixed it; priors did not. We expect the same risk wherever
"evidence-supported" is declared by the generating side rather than
adjudicated independently — which is the current state of the experience
library.

## A pattern that worked for us

We kept Harness² as the mutation generator and moved adjudication outside
it, in four steps:

1. **Generate with Propose–Probe–Compose.** Candidates are proposed,
   probed, and composed exactly as designed. Probe results rank
   candidates; they are not treated as evidence of improvement.
2. **Quarantine lane for self-generated candidates.** A composed candidate
   never replaces the incumbent directly. It is registered as
   self-generated and may only enter real tasks through a bounded
   exploration slot — never as the primary pick — until it graduates:
   at least 3 recorded real runs, success rate ≥ 0.8, zero regressions.
3. **Pre-registered adjudication on held-out tasks.** Before probing, we
   freeze the success criteria and a held-out task set (hash recorded).
   The composed candidate is judged against the incumbent on held-out
   tasks only, counting both target hits and false captures of neighboring
   tasks — a candidate that wins its own tasks by stealing adjacent ones
   is a regression, not an improvement.
4. **Outcome ledger.** Every real activation of an adopted candidate is
   recorded as gain, regression, or neutral, with task type. Credit is
   earned from these records and decays; graduation and retirement are
   decided from the ledger, not from probe scores or usage counts. (A
   frequently mis-selected bad candidate looks "active" in usage counts
   and would never retire on disuse alone.)

## One measured run (2026-12-20)

Object: the English trigger description of one of our skills (a known weak
spot; body unchanged, only selection coordinates adjudicated). Three
proposed variants were probed on a 10-task development set against a
90-skill population; the composition rule was pre-registered. On the
10-task held-out set, the composed variant scored net 4 vs the incumbent's
0, target hits 4/4 vs 0/4, false captures 0 vs 0. The probe stage also
earned its keep by elimination: one variant reached 4/4 target hits but
false-captured 2 neighboring tasks (a single broad word, "evidence", was
the culprit), and a boundary-negative variant polluted its own coordinates
— both failure modes were visible before adoption, not after.

Limitations, stated plainly: n=20 synthetic English tasks; the proposer,
task author, and composer were the same model, so under lexical (TF-IDF)
matching the effect size is very likely inflated by shared vocabulary — a
held-out set prevents composition overfitting, not same-source wording.
Semantic-embedding selection was not tested, and the incumbent was weak to
begin with (1/8 hits), so headroom was large. What we take from the run is
that the pipeline shape works — generate, quarantine, adjudicate, record —
not that the number generalizes. The composed variant is still in
quarantine; probe success did not graduate it.

## Questions for the maintainers

- Is independent adjudication of library lessons in scope for Harness², or
  deliberately left to the surrounding system? If the latter, documenting
  that boundary (as the README already does for benchmark answer leakage)
  would help adopters know they must bring their own validation layer.
- Would a per-entry outcome record (gain/regression counts alongside
  cue/lesson/evidence) fit the library design, or does the per-sweep,
  from-scratch library lifecycle make cross-run credit out of scope?
- In your benchmark runs, did you observe lesson-level self-reinforcement
  over long task streams, and if so, what counteracted it?

We are happy to adapt this note, move it, or drop it if it does not fit
the docs. The pattern itself is in daily use on our side regardless.
