# SHIP — skills-intel
*The master gate checklist. `shipyard gate` reads the boxes under the current
phase; tick a box only when it's TRUE. ⛔ = Ali-only step (models prepare,
never perform). Playbook: `~/shipyard/PLAYBOOK.md`.*

## 0 · Intake
- [x] SPEC.md §Intake answered in plain words (who / pain / payer / existing / smallest)  ✧ retro §Intake 2026-07-11
- [x] The payer is credible (or "deliberate free/marketing" is written with what it markets)  ✧ deliberate free/open-source substrate — written in SPEC.md

## 1 · Kill-test
- [x] KILL-TEST.md defines the cheapest experiment that could kill this  ✧ skip-by-decision: downstream use = the test
- [x] ⛔ The test actually ran against reality (real prospects / real signup / real usage)  ✧ skipped by decision — research lib (KILL-TEST.md)
- [x] VERDICT recorded: build | pivot | kill (kill = archive with pride)  ✧ build, retro-recorded

## 2 · Spec
- [x] User + top-3 jobs written; everything else in NON-GOALS  ✧ README (lib purpose, query + export jobs)
- [x] Definition of DONE copied verbatim from the playbook (deployed·monitored·documented·used-by-a-stranger·dollar-path-live)  ✧ written verbatim in SPEC.md 2026-07-11
- [x] 5–15 golden cases written (input → expected output)  ✧ tests/ = the cases (4 files); env caveat in SPEC.md

## 3 · Decide
- [x] DECISIONS.md: stack row chosen from the table (or deviation reason written)  ✧ src-layout pkg + vendored O*NET — DECISIONS.md
- [x] Data + payments + auth rows decided  ✧ vendored data / N-A / N-A
- [x] Every external dependency has a fallback or a loud skip, named  ✧ [dev] env named as the real dependency — DECISIONS.md
- [x] Secrets plan written (where each key lives, how it rotates) BEFORE the first key exists  ✧ none — DECISIONS.md

## 4 · Build
- [ ] Tests exist and pass; golden cases are the acceptance suite
- [ ] Every delegate (cdx/gem) diff was reviewed before accepting
- [ ] Security pass done: inputs validated · rate-limits on public endpoints · CORS locked · no secrets client-side · errors don't leak · user/document content treated as DATA never instructions
- [x] README lets a stranger run it cold  ✧ README covers install + usage + test instructions

## 5 · Verify
- [ ] Full suite green on a fresh run
- [ ] Real-device pass done (the actual user's kind of device)
- [ ] Golden-case eval green; client-facing UI got the 10-min accessibility pass
- [ ] ⛔ Ali used it cold, no coaching; stumbles became work items and were fixed

## 6 · Launch
- [ ] RUNBOOK.md complete: keys+rotation · deploy · monitoring · ROLLBACK command
- [ ] Real URL live; favicon/OG set; repo pushed to remote
- [ ] Registry updated: `shipyard set skills-intel status=live url=… expect_status=…`
- [ ] `shipyard probe skills-intel` returns OK against the live URL
- [ ] ⛔ Deploy/DNS/keys on any client-owned property done by Ali

## 7 · Operate
- [ ] Product shows in the weekly `shipyard probe --all` sweep
- [ ] First week of real usage reviewed; breakage → POSTMORTEM.md → playbook updated
- [ ] Zombie rule acknowledged: 2 weeks failing probe ⇒ fix, pause, or kill (in registry)

## 8 · Sell & collect
- [ ] ⛔ Client gate honored BEFORE work: estimate + signed contract (vault SOP)
- [ ] Price is value-anchored and written in plain words (no AI-fluff copy)
- [ ] Handoff package delivered (access, RUNBOOK, walkthrough, support terms)
- [ ] ⛔ Invoice sent the day of delivery; referral/testimonial asked
- [ ] Reusable residue captured (playbook/template fed to workflow-compiler)
