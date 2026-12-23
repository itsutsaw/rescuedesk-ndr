# RescueDesk AI usage log

This file records assistance, verification and limits. It does not establish human review, contest approval, measured application accuracy or production readiness.

## 22 December 2026 UTC · Phase 0

**Assistant and direction.** OpenAI Codex assisted with requirements, analysis, contract checks and writing. The owner supplied the problem and archive, selected the stack and constraints, restricted this phase to planning, and explicitly authorized an isolated disposable sandbox tenant with synthetic probes. The owner subsequently reviewed and approved the Phase 0 documents before authorizing Phase 1.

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

## 22 December 2026 UTC · Phase 1 contracts and reliability

The owner authorized local implementation and requested review before moving further. Codex read the seven planning files, checked the public TMS documentation against the saved version, built the Python backend, migration, test doubles and test suite, and updated the development and architecture notes. No agent, frontend, live write, deployment, commit or push was part of this step.

- Used uv for the dependency lock, SQLAlchemy with Psycopg, Alembic for schema generation and migration, and the cryptography library for protected storage. The migration was reviewed and extended with forced row policies and a trigger that protects action identity.
- Used a temporary local PostgreSQL 16.2 installation outside the source tree and a non-superuser database owner. The tests use HTTPX MockTransport and synthetic values. No original conversations or shipment records were used as fixtures.
- The first action run exposed ambiguous decoding of an empty opt-out object as a defaulted prepaid command. The saved action kind now selects the model explicitly. A later regression test exposed an opt-out observation rolled back with a rejected booking. Observations now commit separately. Extended the background read budget after identifying a quota problem on page 31 and tested all 40 pages with a controlled clock.
- The final suite reported **53 passed, 0 failed, 0 skipped**. Ruff checks passed. Tested a migration round trip, a clean installation using the README, Alembic schema comparison, an empty recovery pass, a real Uvicorn health response and private database stop/restart. Tests simulate a crash by abandoning a durable lease and recreating the service and database connections. They do not prove behavior during an actual server power loss.
- The evaluator handlers are contract stubs. The official 300-case harness, contact-wide consent enforcement, live deployment and operator workflow remain future work. The owner has not reviewed Phase 1 yet.

## 22 December 2026 UTC · Independent review preparation

The owner authorized a Phase 1 commit on `phase-1-review` and requested that `main` remain unchanged. Codex compared the checkout with the Phase 1 handoff, reran the complete test suite and reviewed the staged files and Git diff for accidental disclosure. The review preparation changes only documentation and branch metadata relative to the local handoff. The independent reviewer has yet to assess the implementation.

## 23 December 2026 UTC · Phase 1 corrections after independent review

The owner reported that an independent reviewer passed the original 53 tests and found two failures. Codex reproduced both `intent_already_reserved` conflicts on the original branch using synthetic data. The ledger treated a failed pincode check and a definitive first-POST 422 as permanent reservations.

- Codex updated the ledger, dispatcher, action model and Alembic migration. A newly confirmed change can supersede an action only with matching evidence of no effect. The original request, key, outcome and event history survive. The README, architecture, decision record and scorecard describe the change.
- Codex added 17 cases in `tests/test_revisions.py`. They include concurrent requests, duplicate and stale commands, recovery after a simulated crash, blocked corrections after uncertain outcomes and a populated migration round trip with a refused lossy downgrade.
- After the Cloud workspace became unavailable, Codex used the GitHub connection to finish the patch and added a [workflow](../.github/workflows/phase-1-review.yml) for pushes to the review branch. It requests read-only repository access and uses a private PostgreSQL socket, temporary keys and HTTPX test doubles. [Run 51301573433](https://github.com/itsutsaw/rescuedesk-ndr/actions/runs/51301573433) on `a7431de` reported **70 passed, 0 failed, 0 skipped**. Alembic upgrade and schema comparison, Ruff lint and formatting all passed.
- The internal caller must attest to fresh confirmation for the changed request. Customer-facing confirmation capture, live TMS testing of these changes and independent re-review remain outstanding. No Phase 2 work or merge to main was performed.

## Future entries

Append an entry for each material use. Include date, phase, assistant or tool if known, purpose, affected files, what was accepted or changed, validation actually run, outstanding risks and who reviewed it. Omit credentials, private prompts, identifying examples and customer content. Record failed attempts and corrections where they affect confidence. Distinguish proposed checks from completed results.
