# skills-intel — SPEC
*Created 2026-07-11. Phase 0 takes ten honest minutes; Phase 2 finishes the rest.
If a section is hard to write, that's information — the idea isn't ready.*

## Intake (Phase 0)

- **Who is it for (name a person/business type):** TODO
- **The pain, in THEIR words:** TODO
- **Who pays, how much, when:** TODO
  *(no credible payer + not deliberate marketing/practice ⇒ STOP — that's a win)*
- **What already exists (5 min of search):** TODO — and our named edge: TODO
- **Smallest version that relieves the pain (one sentence):** TODO

## Users & jobs (Phase 2)

1. TODO (the job the user hires this for)
2. TODO
3. TODO

## NON-GOALS (what this will NOT do — guard the schedule)

- TODO
- TODO

## Definition of DONE (verbatim from the playbook — do not soften)

Deployed on a real URL/device · monitored (probe registered) · documented
(RUNBOOK.md) · a real person other than the builder used it · the path to the
first dollar is live (payment link, invoice sent, or the client demo booked).

## Golden cases (5–15; these BECOME the acceptance tests)

| # | Input / situation | Expected outcome |
|---|---|---|
| 1 | TODO | TODO |
| 2 | TODO | TODO |
| 3 | TODO | TODO |
---
## Retro-gate record (2026-07-11, shipyard O2)
§Intake (retro): WHO: Ali's SMB-automation practice (and open-source users). PAIN: which tasks/skills are automatable per occupation — no queryable ground truth. PAYER: none direct — open-source lib feeding discovery/audits (deliberate free, marketing + substrate). EXISTING: raw O*NET dumps. SMALLEST: queryable O*NET 1,016-occupation lib + Hermes YAML export.

Definition of DONE (playbook, verbatim): deployed · monitored · documented · used-by-a-stranger · dollar-path-live

Golden cases: tests/ (4 files) are the cases — suite needs the [dev] env (`pip install "skills-intel[dev]"`); NOT green as-found on this machine 2026-07-11 (no pytest / src not on path) — §4 stays open.
