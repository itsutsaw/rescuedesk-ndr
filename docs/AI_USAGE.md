# RescueDesk AI usage log

This file records assistance, verification and limits. It does not establish human review, contest approval, measured application accuracy or production readiness.

## 22 December 2026 UTC · Phase 0

**Assistant and direction.** OpenAI Codex assisted with requirements, analysis, contract checks and writing. The owner supplied the problem and archive, selected the stack and constraints, restricted this phase to planning, and explicitly authorized an isolated disposable sandbox tenant with synthetic probes. The owner has not yet reviewed or accepted these drafts.

| Activity | What AI did | Evidence and limits |
|---|---|---|
| Read supplied materials | Read the pasted brief, pack README, client brief and kickoff. Separated official requirements, business goals and proposed policies. | Disagreements around STOP and measurement are explicit in [requirements](REQUIREMENTS.md) and [decisions](DECISIONS.md). |
| Profile private inputs | Used temporary local analysis commands to parse every event and conversation, inspect field types, aggregate distributions, examine language patterns and compare corrections against labels. | 2,000 events and 300 labeled cases, 499 customer turns. Aggregate statistics and selected non-address language patterns informed the plan. No raw dataset or transcript is packaged. Gold was inspected for planning, so this is a known development set. |
| Inspect the sandbox | Retrieved the public documentation. Used transient Python HTTP probes with one authorized sandbox key held in process memory. Created six synthetic NDRs, exercised the listed reads and shipment mutations and verified timeline effects. | [Published contract and observations](REQUIREMENTS.md#3-tms-contract). Two bookings were replayed. One test discarded a successful result. A true network interruption, rate-limit exhaustion and concurrent replay were not tested. No webhook registered. No deletion route documented. Remote test state may persist. |
| Draft plans | Produced the seven requested Markdown files including the decision record, scorecard, suggested database design, incident response and testing plan. | All architecture, reminder timings, definitions and scope choices labeled as proposals require owner review. No application, migration, automated test suite, deployment or repository publication in this phase. |
| Check documents | Rendered discovery for an A4 page count and reviewed the section break. Checked document links, public TMS text and aggregate counts against the sources. | These are documentation checks. They do not constitute a run of the future 300-case evaluation harness. |

**Data handling.** The owner supplied the files in this AI-assisted workspace. Analysis used local archive reads. No separate inference provider was called with the pilot data. No sandbox credentials, raw phone numbers, street addresses, payment links or raw JSONL files belong in the deliverables. The sandbox received synthetic test inputs only for the probes. The production privacy controls described in the design remain to be built and tested.

**Human understanding still required.** Before implementing, the owner should be able to explain why the NDR can stay open, how one key survives a lost reply, why suppression is separate from workflow state and why a payment link cannot prove delivery. Record future reviews honestly.

## 22 December 2026 UTC · Documentation publication

The owner requested publication of the seven Phase 0 documents to [itsutsaw/rescuedesk-ndr](https://github.com/itsutsaw/rescuedesk-ndr). Codex checked the repository destination, visibility and initial empty state, compared the working files with the reviewed package, and updated the project instructions, repository decision and this log. GitHub reports creation at 10:25:29 UTC. The supplied brief does not give an official unlock timestamp. Only the seven Markdown files are in scope. Phase 1 remains pending.

## Future entries

Append an entry for each material use. Include date, phase, assistant or tool if known, purpose, affected files, what was accepted or changed, validation actually run, outstanding risks and who reviewed it. Omit credentials, private prompts, identifying examples and customer content. Record failed attempts and corrections where they affect confidence. Distinguish proposed checks from completed results.
