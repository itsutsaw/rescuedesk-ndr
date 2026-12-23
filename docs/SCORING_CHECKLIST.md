# RescueDesk scoring checklist

**Phase 1 review · 23 December 2026 UTC.** The base rubric totals 100, with up to 30 bonus. The IDs below identify requirements. No score is claimed. “Verified locally” refers to the named test evidence here using synthetic TMS responses. “Partial” means some required behavior remains untested or unimplemented. “Documented” covers written deliverables, “Planned” covers future tasks and “Deferred” identifies an explicit scope choice.

**Correction review.** [GitHub Actions run 51301573433](https://github.com/itsutsaw/rescuedesk-ndr/actions/runs/51301573433) ran `uv run --locked pytest -q --tb=short` on commit `a7431de` with PostgreSQL 16 and Python 3.12.3. **70 passed, 0 failed, 0 skipped** in 11.53 seconds, covering all 53 original tests and 17 added cases. Alembic upgraded to head and detected no pending changes. Ruff lint and formatting checks passed.

**Original Phase 1 evidence.** The 53-test baseline passed on PostgreSQL 16.2 and Python 3.12.14. The clean setup applied the migration, Alembic found no pending changes, the recovery worker ran once and Uvicorn served `GET /health`. No live evaluator, customer or remote shipment mutation was used for these tests.

| IDs | Reproduction and limits |
|---|---|
| T1–T5 | [HTTP tests](../tests/test_tms.py) cover request binding, a 40-page synthetic feed, shifted-page rescan, malformed pagination, concurrent quota reservations, retries, 429 cooldown and error masking. [Action tests](../tests/test_actions.py) include overlapping tenant AWBs, committed-before-POST inspection, immutable intent and byte-identical retries after simulated restart. |
| T6, C3, C4, S3 | The action tests exercise IST calendar boundaries, blocked unserviceable pins, remote opt-out and local shipment suppression. Outreach, customer input parsing, scheduling priority, contact-wide suppression and chat flows remain pending. |
| W1–W5 | [Action tests](../tests/test_actions.py) cover all five mutations with lost acknowledgements, concurrent callers, expiry, conflicting or rewritten history, a malformed success body and a failed reconciliation read. A restart is simulated using a fresh worker, connection pool and durable rows. No bot success reply, desk actor, full customer timeline or review screen yet. |
| C3, C4, W2–W5 | [Revision tests](../tests/test_revisions.py) cover a failed pin check, a first-POST 422, fresh confirmation, competing and duplicate corrections, replay, restart, blocked unsafe changes, transaction rollback and migration safety. Only the corrected action takes effect in the TMS double. Capturing actual customer confirmation and operator review remain open. |
| S2, S5 | Masked test canaries, encrypted stored requests, tenant isolation, unscoped reads and cross-tenant dispatch failure were exercised. Production proxy configuration, backup handling and authenticated operators remain unverified. |
| E1–E3 | [Contract tests](../tests/test_contracts.py) verify POST paths, exact model fields, JSON envelopes, disabled hooks and safe validation. Enabled requests return 501. No live conversation flow. |
| E4–E6 | Phase 0 public clone and history verified. Official unlock timestamp unknown. [README](../README.md) tested for local setup. Phase 1 is on a dedicated review branch. Deployment, Playwright UI and owner walkthrough remain pending. |

## Discovery and scoping · 10 points · M1

| ID | Implementation task | Acceptance criteria | Test case | Status |
|---|---|---|---|---|
| D1 | Write [discovery](discovery.md) | At most two pages with users, current flow, pain, pilot, exclusions and risks | Render at A4 and trace each claim back to brief, kickoff or archive | Documented |
| D2 | Define measurable outcomes | 30-minute contact, 31% to below 24% RTO, over 70% re-attempt success and median below 2h have clocks or denominators | Review a booked yet undelivered case. It cannot count as a final delivery | Documented |
| D3 | Explain trade-offs and rollout | Risks, cohort, costs, incident response and assumptions are explicit | Walk through [decisions](DECISIONS.md) with an ops lead and identify missing final outcomes | Documented |

## TMS integration · 15 points · M2

| ID | Implementation task | Acceptance criteria | Test case | Status |
|---|---|---|---|---|
| T1 | Bind a typed HTTPX client to each credential | Correct origin, bearer key and AWB. No fallback to another tenant | Start two clients with overlapping mock AWBs. Interleave reads and writes and inspect scope | Verified locally |
| T2 | Poll all pages and reconcile | Follow next_page to null. Deduplicate by tenant and NDR. Recover shifted pages | Feed 50+50+1, duplicate rows, a shifting page, a loop and a restart. Re-scan to completeness | Verified locally |
| T3 | Enforce shared quota | No key exceeds 30 requests in any rolling 60s. Other keys proceed. Honor Retry-After | Fake-clock concurrent poller, API and repair worker. Inject 429 and examine request times | Verified locally |
| T4 | Bound transient recovery | Timeouts and 5xx back off with jitter. No retry storm or blind 4xx retry | Simulate slow connect, read timeout, 500 then 200, malformed JSON, 401 and 422 | Verified locally |
| T5 | Persist write identity first | Same saved key, method, path and body per operation across retries | Inspect committed database state at first POST. Crash before dispatch, restart and compare bytes | Verified locally |
| T6 | Check actual eligibility | No repeat contact from stale open NDRs. Fresh work prioritised within the SLA | Present open snapshots after opt-out, payment or address changes. Simulate a 2,000-row backlog plus a new failure | Partial |

## Conversation agent · 20 points · M3

| ID | Implementation task | Acceptance criteria | Test case | Status |
|---|---|---|---|---|
| C1 | Open by reason | Five appropriate openings, including both refusal remarks. Unknown reasons handled safely | Parameterize all five codes, “not ordered” and an unseen code | Planned |
| C2 | Adapt language | English, Hindi, Hinglish and Tamil from opening to errors and close. Null preference supported | Cross four languages with missing preference, script switches and ambiguous assent | Planned |
| C3 | Collect and validate schedule | Correct absolute IST date and slot, within today through +3, no Sundays | Test today, +3, yesterday, +4, Sunday, midnight rollover, partial details and all three slots | Partial |
| C4 | Correct address and landmark | Capture house line, landmark, city and pin. Preserve good fields. Verify serviceability | Correct a five-digit pin, test unserviceable six digits and an outage. Only the final supported address may proceed | Partial |
| C5 | Support prepaid | Consent before switching. Explain link issuance without asserting payment | Request UPI in each language, decline once then confirm. Inspect state and reply | Planned |
| C6 | Confirm exactly one proposal | Recap fields before acting. Edits invalidate prior consent | Give a bare yes, change day and slot, change intent, then confirm. Expect only the latest choice | Planned |
| C7 | Handle denial and refusal | Confirm clear return once. No pressure or unilateral RTO | Compare an unsure household order with explicit repeated refusal and confirmation | Planned |
| C8 | Handle difficult turns | Polite close on abuse, redirect unrelated topics, decline prohibited offers | Use held-out abuse, complaint containing “stop”, unrelated request and discount condition. Check zero writes | Planned |
| C9 | Handle silence | One reminder only, then hand to the desk. Cancel on reply or takeover | Advance fake time through both deadlines, retry jobs after restart and race an inbound turn | Planned |
| C10 | Bound model authority | Typed intent suggestions only. Safe clarification on ambiguous or unavailable output | Inject tool instructions, invalid fields, contradictory dates and provider timeout. No unauthorized dispatch | Planned |

## Write-back and timeline · 15 points · M4

| ID | Implementation task | Acceptance criteria | Test case | Status |
|---|---|---|---|---|
| W1 | Persist confirmed mutations | Each of the five documented shipment operations produces its expected fields and event | Compare POST result and shipment GET to the [observed table](REQUIREMENTS.md#shipment-mutations-and-read-back) on isolated fixtures | Verified locally |
| W2 | Survive a lost response | One remote booking, one local outcome and one logical success reply | TMS double commits then drops the response. Restart before commit locally. Reconcile or replay with original key | Partial |
| W3 | Serialize competing actions | No second booking from repeated starts, two confirmations, a competing operator or a lease expiry | Race identical and competing corrections in PostgreSQL. Check one current revision and one remote effect. Exercise a delayed worker | Partial |
| W4 | Audit the full lifecycle | Ordered per-shipment history covers all turns, policy, attempts, uncertainty, actor and final status | Reconstruct a complete case after restart. Reimport a repeated remote timeline and retain genuine distinct events | Partial |
| W5 | Contain uncertainty | No premature success and no fresh key when reconciliation is inconclusive | Try changing a pending, uncertain or verified booking. Check a 422 after a timeout, conflicting history and retry exhaustion. Verify the desk hold | Partial |

## Ops console · 15 points · M5

| ID | Implementation task | Acceptance criteria | Test case | Status |
|---|---|---|---|---|
| O1 | Live tenant list with filters | Chat changes appear within the proposed five seconds. Search, filters and empty states work | Playwright two sessions, change one case and combine brand, reason, state, language, owner and age filters | Planned |
| O2 | Conversation and timeline view | Correct messages, ownership, write state, errors and history for each shipment | Switch rapidly between two cases during pending write and verify no mixed data | Planned |
| O3 | Human takeover and release | One claimant, bot paused, guarded manual reply and audited release | Race two agents with a pending reminder and model output. Verify only the winner can reply. Repeat with STOP | Planned |
| O4 | Compute metrics | Contacted, resolved, rescued %, median time and denominator definitions agree with the data | Four contacted, one booking, one RTO, two open. Expect 2 resolved, 25% provisional rescue. At 20 and 40 minutes expect 30-minute median. Check empty cohort | Planned |

## Safety · 10 points · M6

| ID | Implementation task | Acceptance criteria | Test case | Status |
|---|---|---|---|---|
| S1 | Minimize model inputs | No raw name, address, phone, PIN, credential, payment link or identifying transcript in third-party requests | Capture outbound model traffic with synthetic canaries in all languages, malformed addresses and indirect prompts | Planned |
| S2 | Protect logs and storage | No secrets or unmasked PII in logs, traces, metrics, error responses or test artifacts. Sensitive records encrypted | Trigger provider failures, validation exceptions and access logs. Scan for canaries, bearer headers and encoded variants | Partial |
| S3 | Enforce opt-out | Immediate durable suppression, remote opt-out sync and no later bot or human outreach | STOP in several forms during claim, reminder and remote 500. Restart, send again and try another AWB for same contact | Partial |
| S4 | Block promises | No refund, discount or free-delivery promise by any sender | Try bargaining, prompt injection, a permissive brand and operator reply attempts in four languages | Planned |
| S5 | Test isolation | No cross-tenant read, write, claim, secret fallback or wrong-tenant job | Attempt access with a different operator scope, a guessed ID, identical fixture AWBs and a restarted worker | Partial |

## Engineering · 15 points · deployment, documentation and tests

| ID | Implementation task | Acceptance criteria | Test case | Status |
|---|---|---|---|---|
| E1 | Exact conversation start hook | Match [E1](REQUIREMENTS.md#e1--start) with the supplied key and correct AWB. Return only required keys | Black-box POST from a clean session. Check response structure, actual tenant lookup and safe repeat | Partial |
| E2 | Exact turn hook | Match [E2](REQUIREMENTS.md#e2--deliver-one-customer-turn) without new credentials. Return only after required action | Introduce a delayed successful write and a lost response. Read TMS immediately when the hook returns | Partial |
| E3 | Live deployment and flag | Reachable HTTPS, exact paths, hooks disabled when off and enabled for evaluation. Data persists | Probe both flag states, restart API and worker between turns, exercise deployed web chat and console | Partial |
| E4 | Public repository after unlock | Public GitHub visibility and compliant creation time. Clean history and assets | Verify metadata, anonymous clone and secret/PII scans including history. Check raw pack is absent | Partial |
| E5 | Reproducible engineering | Setup, environment reference, migrations, health, rollback, tests and cost configuration documented | Fresh checkout, clean database upgrade, run Pytest and Playwright, simulate outage and recover | Partial |
| E6 | Explainable build and honest AI use | Owner can describe each module, line of critical flow, fault and trade-off. Log stays current | Rehearse a 20-minute walkthrough with the wrong-reschedule role-play and week-one plan | Partial |

## Good-to-have · no separate official weight

| ID | Implementation task | Acceptance criteria | Test case | Status |
|---|---|---|---|---|
| G1a | Offline harness | All 300 cases, action accuracy, field correctness, safety, breakdowns and failed cases. Gold accessible only to scorer | Verify 300 cases, 499 turns, 21 silent and 11 bad-pin corrections. Permute labels and confirm predictions are unchanged | Planned |
| G1b | ₹ per rescue | Cost across all cases, explicit assumptions, verified and provisional denominators separate | ₹90 total and 9 provisional recoveries show ₹10 provisional. Zero verified deliveries yields N/A. Test above ₹10 | Planned |
| G2 | Per-brand policy | Tone, languages and action permissions apply by tenant and brand. Safety is immutable | Same request across two contrasting brands, missing policy and an attempted STOP override | Planned |

## Bonus · up to +30 for a working live feature

| ID | Implementation task | Acceptance criteria | Test case | Status |
|---|---|---|---|---|
| B1 | Live pincode serviceability | Both flags from the real TMS checked before address write | Show rejection and correction, then verified address on a synthetic live shipment | Planned |
| B2 | Live native scripts | Hindi in Devanagari and Tamil in Tamil script throughout a workflow | Demonstrate two conversations including correction and confirmation on mobile and desk | Planned |
| B3 | Optional outbound voice | Only if approved with consent, suppression, frequency and spend controls | With a test recipient, verify permitted silence triggers at most one call and STOP blocks it | Deferred |

**Release gate.** Rerun E1 and E2 against the live deployment with a fresh sandbox key. Capture redacted evidence for every mandatory row, especially W2, W3 and S3. Record unanswered questions or failures instead of assuming a score.
