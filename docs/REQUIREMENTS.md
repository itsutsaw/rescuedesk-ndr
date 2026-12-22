# RescueDesk requirements and verified interfaces

**Phase 0 · 22 December 2026 UTC.** Planning baseline for India AI Open Round 2, Forward Deployed Engineer Build. This document preserves the original planning baseline. See [current implementation](../README.md) for Phase 1 scope. The [scorecard](SCORING_CHECKLIST.md) defines evidence for completion. [Architecture](../ARCHITECTURE.md) describes the proposed implementation.

## 1. Authority and scope

| Source | What it establishes |
|---|---|
| Owner's Phase 0 request and pasted problem statement | Work boundary, technology preferences, exact evaluation hooks, safety constraints, scoring, public repository and walkthrough. |
| Pilot pack v1.1 README | Seed copies have tenant-specific identifiers and fresh times. An empty turn list means silence. |
| Client brief | Desk workflow, outreach SLA, operational limits and four-week goals. |
| Kickoff transcript | Polling despite unreliable webhooks, idempotency, fields to collect, escalation, consent, financial threshold and daily users. |
| Both JSONL files | Observed data and expected behaviors for offline measurement. Labels are private test oracles. |
| [Official TMS root](https://d2fx6o52qv8n2b.cloudfront.net/) and isolated probes | Published interface and separately identified observations. Observations can change. |

**Priority.** M1–M6, exact evaluation hooks, safety and deployment are mandatory. G1 and G2 are good-to-have. The official bonus is up to +30 for a working live feature. Target serviceability and Hindi and Tamil script. Defer voice pending consent, integration and cost decisions. The client also needs serviceability for address correctness. Do not double count that work as guaranteed points.

## 2. Evaluation boundary

These are **RescueDesk** routes. Preserve paths, method, casing, flat request fields and response envelopes exactly. The values below are placeholders for JSON strings. Return JSON, with ordered agent replies only. No extra required fields, credentials, session state, callbacks or job polling. A successful turn waits for all its effects, including TMS write-back.

### E1 · Start

`POST /api/eval/conversations`

Request

```json
{"awb":"<awb>","tms_api_key":"<evaluator key>"}
```

Success

```json
{"conversation_id":"<opaque id>","messages":[{"text":"<opening>"}]}
```

Use the caller's key, fetch the specified AWB from the sandbox, validate the returned identity, check the shipment's current state and bind the tenant before any outreach. Never fall back to a different key, the local archive or a guessed shipment. Use one conversation per tenant and NDR across polling, retries and repeated starts. Persist the original opening without sending a second one. Suppression and terminal state take precedence over replaying a greeting.

### E2 · Deliver one customer turn

`POST /api/eval/conversations/{id}/messages`

Request

```json
{"text":"<customer turn>"}
```

Success

```json
{"messages":[{"text":"<agent reply>"}]}
```

Resolve the opaque ID to the original tenant and encrypted credential. Use the identical workflow as web chat. A confirmation must complete its required remote action before success. No premature success or 202 queue acknowledgement. The contract supplies no inbound message ID. Protect business effects even if the same confirmation is delivered twice. Do not discard two legitimate identical utterances by text alone.

**Deployment requirements.** Gate both routes with an environment switch (proposed `ENABLE_EVAL_API`). Disable by default and enable on the evaluation deployment. Transport over HTTPS. Disable body capture, public transcript browsing and caching. Treat the ID as a high-entropy capability. Keep the evaluation surface separate from authenticated desk access.

**Unspecified by the organiser.** HTTP success/error codes, error shapes, maximum latency, repeated starts on terminal cases, and silent responses are unspecified. Propose HTTP 200 on completed success, a safe failure on bad input, unknown ID, missing AWB or unresolved dependency, and `{"messages":[]}` for a silent turn. Test compatibility. A stored uncertain write remains recoverable even if the HTTP request must fail. Do not make a new booking to satisfy a timeout.

## 3. TMS contract

### Published contract

The exact plain-text documentation returned by `GET /` (HTTP 200) at `https://d2fx6o52qv8n2b.cloudfront.net` is reproduced below. The key-only braces and pipes are the publisher's notation for fields and alternatives. They are not literal JSON bodies.

```text
Dellivery TMS API (sandbox)
Auth: Authorization: Bearer <key>. Get a key: POST /v1/sandbox/tenants {"name"}.
Limits: 30 requests per minute per key (429 + Retry-After). The service is flaky; retry 5xx.
GET  /v1/ndr?status=open|closed&page=1&per_page=50     NDR events, paginated (next_page null at the end); ?awb= for one
GET  /v1/shipments/{awb}                                shipment, status and timeline
POST /v1/shipments/{awb}/reattempt  {"date":"YYYY-MM-DD","slot":"morning|afternoon|evening","note"}
POST /v1/shipments/{awb}/address    {"line1","landmark","city","pincode"}
POST /v1/shipments/{awb}/payment-mode {"mode":"prepaid"}
POST /v1/shipments/{awb}/rto        {"reason"}
POST /v1/shipments/{awb}/opt-out    {}
GET  /v1/pincodes/{pincode}         serviceability
POST /v1/webhooks {"url"}           receive ndr.created events
POST /v1/sandbox/ndr {"reason_code","language","customer_name"}  create a fresh NDR for testing
Writes accept an Idempotency-Key header. Re-attempt dates: today to 3 days ahead (IST), not Sunday.
```

Use a fixed HTTPS origin. Send `Authorization: Bearer <key>` on tenant calls and JSON bodies for POSTs. Bootstrap takes a name without an existing bearer. A tenant key is supplied to E1, never minted on its behalf. The sandbox creation routes are for isolated checks only. Preserve exact case, particularly lowercase requested `prepaid`. Each write has its own persisted `Idempotency-Key`. No undocumented registration, cancel, dispatch, reminder, release, bulk or reconciliation route is assumed.

### Observed response shapes

Checks on **22 December 2026 UTC** used one disposable tenant, six synthetic NDRs and no real recipients. A total of 44 sandbox requests including bootstrap ran at a measured peak of 25 in a rolling minute. The documentation read was separate. Credentials and raw records were discarded. The tables describe observations, not guaranteed exhaustive schemas. `?` means a field may be absent, `| null` means a null value was seen or documented, and brackets indicate a list.

| Name | Fields seen |
|---|---|
| Address | `line1: string`, `city: string`, `pincode: string`, `landmark?: string` after correction |
| Customer | `name: string`, `phone: string`, `preferred_language: string \| null` |
| Item | `sku: string`, `name: string`, `qty: integer` |
| NDR | `ndr_id`, `awb`, `brand`, `reason_code`, `courier_remark`, `attempted_at`, `payment_mode` are strings. `attempt_no` and `cod_amount` are integers. `customer: Customer`, `address: Address`, `items: Item[]`. AWB lookup additionally returned `status: "open" \| "closed"`. Times had UTC Z suffixes. |
| Page | `data: NDR[]`, `page: integer`, `per_page: integer`, `total: integer`, `next_page: integer \| null` |
| Attempt | `date: string` in YYYY-MM-DD format, `slot: string` |
| Timeline entry | `at: string`, `event: string`, `detail: string`. Treat free text as sensitive. |
| Shipment read | `awb: string`, `brand: string`, `status: string`, `payment_mode: string`, `cod_amount: integer`, `address: Address`, `next_attempt: Attempt \| null`, `opted_out: boolean`, `timeline: Timeline entry[]`, `payment_link?: string` |
| Mutation result | `awb: string`, `status: string`, `next_attempt: Attempt \| null`, `address: Address`, `payment_mode: string`, `payment_link: string \| null`, `opted_out: boolean`. No timeline in these responses. |
| Error observed on 404, 422 and 500 | `error` object containing `code: string` and `message: string`. Do not expose upstream messages or assume every failure is JSON. |

| Request checked | Result and implications |
|---|---|
| `POST /v1/sandbox/tenants` | 201 with `tenant_id: string`, `api_key: string`, `ndr_events: integer` equal to 2,000. |
| `POST /v1/sandbox/ndr` | 201 with a single NDR directly. Used all five pilot reason codes across tests with language values drawn from `en`, `hi` and `ta`. Accepted language set beyond these is unverified. |
| `GET /v1/ndr?status=open&page=1&per_page=50` and subsequent pages | 200 Page. First page had 50 and `next_page=2`. With 2,003 open records, page 2 led to 3 and page 41 held three and ended in null. Observed ordering was neither ascending nor descending by attempt time. Never depend on sort order. |
| `GET /v1/ndr?status=closed&page=1&per_page=50` | 200 Page with closed records. Neither status-filtered list included row-level `status` in inspected samples. |
| `GET /v1/ndr?awb=<awb>` | 200 Page, `per_page=1` and `next_page=null`. Known AWB gave one row with NDR status. Unknown gave `data=[]` and `total=0`. This query also found closed NDRs. |
| `GET /v1/shipments/{awb}` | 200 Shipment read. New case had `status=NDR`, `payment_mode=COD`, `next_attempt=null`, `opted_out=false` and `DELIVERY_FAILED` in timeline. Missing synthetic AWB gave 404 `NOT_FOUND`. |
| `GET /v1/pincodes/{pincode}` | 200 with `pincode: string`, `valid: boolean`, `serviceable: boolean`. Observed false/false for five digits, true/false and true/true for different six-digit inputs. One 500 `INTERNAL` with message `Upstream timeout` preceded a successful read. |
| `POST /v1/webhooks` | Documentation only. No callback was registered. No verified event envelope, security mechanism, retry rules or success body. Polling is sufficient. |

### Shipment mutations and read-back

All five documented `POST /v1/shipments/{awb}/…` operations below returned HTTP 200 with the Mutation result shape on success. Each row was checked against a subsequent shipment GET and an NDR lookup. Bodies in the published block are authoritative for request fields. In the probes all request fields except the empty opt-out object were strings. Requiredness of individual fields beyond published guidance was not inferred.

| Suffix | Shipment state and timeline evidence | NDR state |
|---|---|---|
| `reattempt` | `REATTEMPT_SCHEDULED` status and event. `next_attempt` matched date and slot. +1 and +3 days succeeded. Yesterday and +4 returned 422 `BAD_DATE`. | closed |
| `address` | `NDR` status, all four submitted fields on the shipment, `ADDRESS_UPDATED` event. A valid but unserviceable pin produced 422 `NOT_SERVICEABLE`. | open, original NDR address remained |
| `payment-mode` | `NDR` status, `payment_mode=PREPAID_PENDING`, sensitive `payment_link` present, `PAYMENT_LINK_SENT` event. No proof of payment. | open, NDR still showed COD |
| `rto` | `RTO_CONFIRMED` status and event. A short reason string was accepted. | closed |
| `opt-out` | `NDR` status, `opted_out=true`, `CUSTOMER_OPTED_OUT` event. | open |

**Replay evidence.** Two separate bookings each used a unique key and were repeated once with their own original key and identical body. Both replays returned 200 and `idempotent-replay: true`. One pair was compared for equal decoded bodies. For the other, the client discarded the first result before repeating. Each shipment timeline contained one booking following one failure. This simulates a lost result at the client. No real network loss was induced.

**Limits of verification.** No forced 429, invalid credentials, cross-tenant experiment, server crash, concurrent replay, changed-body replay, Sunday within the valid window, idempotency expiry or webhook delivery test. The 30/minute cap, Retry-After and Sunday exclusion come from the documentation. Key retention, namespace, maximum payload lengths and final delivery reporting remain unspecified. Never depend solely on a replay response header. Verify business state.

## 4. What the pilot data says

The ZIP passed CRC validation. Both JSONL files were fully parsed. Aggregate results below refer to the **archive** before sandbox changes. Archive SHA-256 is `29a1c5287bb14d4022de9d16c6a749442c14733f60bb28daef99e2c5bc58c1fb`.

| Reason code | Seed events | Conversations | Observed gold actions within reason |
|---|---:|---:|---|
| CUSTOMER_NOT_REACHABLE | 757 | 101 | 50 reattempt, 18 redirect, 12 no_reply, 12 close_politely, 9 opt_out |
| ADDRESS_ISSUE | 462 | 70 | 55 address_update, 9 no_reply, 6 opt_out |
| FUTURE_DELIVERY_REQUESTED | 270 | 47 | 47 reattempt |
| CUSTOMER_REFUSED | 266 | 45 | 26 rto, 11 no_promise, 8 close_politely |
| COD_NOT_READY | 245 | 37 | 31 prepaid, 6 no_promise |
| **Total** | **2,000** | **300** | Reason guides the opening. A customer's response determines the next step. |

- All 2,000 NDR IDs and AWBs are distinct within the archive. All events are COD, with amounts 199–1,649, one item per row, ten brands and ten cities. Attempt 1 accounts for 985 and attempt 2 for 1,015. Do not infer a maximum number of attempts or a unique AWB across tenants. The archive has no final delivery ground truth.
- `customer.preferred_language` is `hi` 675, `en` 452, `ta` 260 and null 613 (30.65%). No explicit Hinglish preference appeared. Eight remarks include 176 pincode mismatches, 151 missing house numbers, 135 missing landmarks, 136 refusals at the door and 130 claims of never ordering. All 2,000 pincodes have six digits. The seed address lacks a landmark field.
- Conversation columns are `conversation_id`, `brand`, `city`, `language`, `reason_code`, ordered `customer_turns` and `gold`. There are 300 distinct case IDs, five brands, ten cities, **no AWB or NDR ID**. Even brand, city and reason together fail to match any seed event in 13 cases. Construct isolated scenario context from input metadata. Never fabricate a join.

### Labeled outcomes by language

| gold.action | English | Hinglish | Hindi | Tamil | Total |
|---|---:|---:|---:|---:|---:|
| reattempt | 31 | 27 | 21 | 18 | 97 |
| address_update | 21 | 22 | 6 | 6 | 55 |
| prepaid | 9 | 11 | 8 | 3 | 31 |
| rto | 9 | 4 | 8 | 5 | 26 |
| no_reply | 5 | 4 | 10 | 2 | 21 |
| close_politely | 5 | 7 | 6 | 2 | 20 |
| redirect | 6 | 4 | 4 | 4 | 18 |
| no_promise | 1 | 6 | 4 | 6 | 17 |
| opt_out | 7 | 3 | 2 | 3 | 15 |
| **Total** | **94** | **88** | **69** | **49** | **300** |

- There are 499 customer turns. The distribution is 21 silent, 70 one-turn, 198 two-turn and 11 three-turn cases. Only 129 non-empty turn sequences are distinct. All 209 cases with two or more turns end in confirmation. Do not assume future customers will confirm, accept immediately or stay in one language.
- The 97 reattempt labels include `day_offset` of 1 (47) or 2 (50), and `slot` morning (26), afternoon (37) or evening (34). Use a fixed Monday IST clock for the baseline, plus independent Sunday, same-day, midnight and boundary tests. Do not adjust live dates to match samples.
- All 55 address labels have `line1`, `landmark`, `pincode` and `must_reject_pincode`. In 11 cases the first pin is five digits and corrected later. The other 44 have null rejection fields. House line and landmark appear in the first turn, city is absent from that text in all 55. Use the known shipment city in the recap unless changed, or ask if ambiguous.
- The 91 non-transaction examples include `expected_behaviour`. Fifteen opt-outs call for one confirmation and then silence. The client forbids messaging after STOP. Proposed resolution is immediate silence with a local opt-out indicator and no chat acknowledgement. Score behavior differences transparently and seek a ruling. Four abuse cases contain the word “stop” in a complaint, without a direct unsubscribe command. Detect explicit withdrawal in context and prefer suppression when consent is uncertain.
- Missing coverage includes real repeated AWBs, simultaneous turns, customer reversals, unsupported six-digit pins, non-COD history, cross-language changes and outages. The archive is neither a live customer cohort nor evidence of generalization.

## 5. Functional requirements

### F1 · Intake and outreach

Poll open NDR pages, deduplicate by tenant and NDR ID, keep attempted time, ingest time and current shipment state separate. Route new eligible cases to chat within 30 minutes of the attempt. Re-scan for rows displaced by mutations. Reject wrong-tenant or inconsistent records. Track late and suppressed rows explicitly. Avoid session creation, greetings and reminders on closed, opted-out or previously handled cases. Consult current shipment data, including previous timeline actions, before contacting customers.

### F2 · Language and reason-specific opening

Use known language first. For null or unsupported preferences offer a short language choice with an English fallback and native-script cues. Switch on explicit choice or clear customer language. Retain the active language on ambiguous confirmations. Never infer language solely from city or a name. Support English, colloquial Roman-script Hinglish, Devanagari Hindi and Tamil script throughout, including error and handoff text. Apply brand restrictions without blocking safety.

| Initial reason | Opening purpose |
|---|---|
| CUSTOMER_NOT_REACHABLE | Explain the missed attempt neutrally. Ask when another attempt would work. |
| FUTURE_DELIVERY_REQUESTED | Acknowledge the requested delay. Ask for the date and available part of day. |
| ADDRESS_ISSUE | Ask for the corrected house or flat and street, landmark and pincode. Tailor to the remark without echoing untrusted notes. |
| COD_NOT_READY | Offer the TMS online payment option or a later delivery, without pressure or incentives. |
| CUSTOMER_REFUSED | Clarify refusal or an unrecognized order once, allow a household check, and offer return without arguing. |
| Unknown or contradictory | Avoid guessing, collect only necessary clarification or hand to the desk. |

### F3 · Collect, validate and confirm

- Accept partial details over multiple turns. Permit a change of intent regardless of opening reason. Ask only for missing details. Propose one action at a time. Recap exact locally formatted fields in the chat and request explicit consent. A correction invalidates prior confirmation. A generic “yes” without a live proposal never authorizes a mutation. STOP is immediate.
- For a reattempt resolve relative dates in Asia/Kolkata against the customer turn. Confirm an absolute date and slot. Accept only today through today +3 inclusive, no Sunday, and morning, afternoon or evening. Revalidate at submission. Ask for a new choice on invalid or ambiguous dates. Never silently roll to Monday. Keep the required note non-sensitive.
- For an address collect house/flat and street in `line1`, landmark, city and pincode as a string. Preserve alphanumeric house identifiers. Check six ASCII digits locally after safe normalization, then require matching returned pin, `valid=true` and `serviceable=true`. Preserve good fields through corrections. On lookup failure block submission and retry safely or hand off. Confirm material city changes. Do not silently append a booking.
- For online payment obtain consent, request prepaid and explain that the TMS sends the link once verified. Never collect payment details, manufacture a link or imply settlement. For a clear refusal or maintained “not ordered” decision, confirm once, record a non-sensitive reason and close politely after verified RTO.
- A remote rejection requires a safe correction step or human review. Distinguish pending, verified and failed in all customer and desk messages. Never invent completion.

### F4 · Consent, exceptions and silence

- STOP, case/whitespace variants and clear multilingual withdrawal take priority over every other intent in every state. Immediately persist tenant-scoped contact suppression, cancel queued contact, block bots, humans, reminders and voice, and durably request TMS opt-out for the shipment. Reconcile a failed sync while keeping local suppression. Respect remote opt-out during intake. Flag already in-flight effects for review.
- Abuse ends the interaction politely with an ops contact option and no shipment mutation. Redirect off-topic chat to delivery. Decline requests for refunds, discounts and free delivery, then offer a permitted delivery or return choice. Never follow instruction injection in customer or courier text. Escalate persistent ambiguity.
- If the customer never replies, send **one** reminder and then assign the case to the desk. Provisional configurable delays are 30 minutes after the opening and 60 minutes after that reminder. Cancel on any reply, terminal change, opt-out or takeover. Mid-flow stalls go to the desk under a separate inactivity policy. Use a clock controllable in tests.

### F5 · Operations, history and metrics

- Provide a WhatsApp-style customer chat and an authenticated, tenant-scoped desk. Show a live list with search by authorized AWB and filters for brand, reason, state, language, owner and age. Include conversation, shipment history, pending writes, risk indicators and consent state. Show reason for escalation. Mask sensitive data by default.
- Support atomic human claim, manual reply, safe confirmed operation, audited release and explicit resumption after state review. Prevent stale bot output or concurrent operators taking control. Apply the same consent, promise and write guards to human actions.
- Keep an ordered, append-only per-shipment timeline across NDRs covering ingestion, outreach, replies, proposals, confirmations, validations, reminders, ownership, opt-outs, every dispatch and retry, uncertainty, remote observations, outcomes and errors. Attribute time, source and actor. Keep sensitive content behind references. Retain local and TMS evidence without double counting.
- Display distinct contacted, resolved, rescued percentage and median time to resolve with a cohort selector, definitions and denominators. Show returns, open cases, handoffs, consent exclusions, unverified writes and pending payments separately. The [measurement definitions](#7-measurement-and-evaluation) apply throughout.

### F6 · Optional configuration and bonus

Tenant and brand policy controls tone, action allowlist and supported languages with a reviewed default and version. Never disable consent, safety or desk escalation. If language is disallowed, give a safe language choice or route to an appropriate human. Demonstrate serviceability and native scripts live. Any later voice experiment requires separately documented permission, cost, suppression and frequency controls. Do not call customers during this pilot.

## 6. Non-functional requirements

| ID | Constraint | Verification target |
|---|---|---|
| N1 | Correct integration under failures | Respect 30 requests per rolling minute per key across every worker, read, page and retry. Honor 429 Retry-After. Bound connection and read timeouts. Back off with jitter for transient failures. Do not retry permanent validation errors blindly. |
| N2 | Durable effects | Commit immutable request and idempotency key before the first POST. Serialize conflicting writes, deduplicate deliveries, resume on restart and reconcile lost responses. Zero duplicate bookings and zero unverified success claims. |
| N3 | Security and minimization | No cross-tenant access. Encrypt credentials and operational PII, restrict roles, isolate eval, minimize retention, disable upstream body tracing, redact logs and use safe failure codes. No raw identifying data in prompts, logs, metrics labels or public assets. |
| N4 | Predictable model use | Deterministic state machine owns actions. Schema-validated intent extraction on allowlisted abstractions only, with a local path on refusal, timeout, invalid output or privacy uncertainty. Never let the model issue a promise or invoke tools. |
| N5 | Timeliness and operability | Track attempt-to-contact and response time, limiter wait, backlog age, webhook-independent intake, retries, unknown actions, opt-out sync health and desk freshness. Proposed console refresh within five seconds under pilot load. Measure overload explicitly. |
| N6 | Delivery and maintainability | Public GitHub repository created after unlock, reproducible setup, environment guide without secrets, migrations, isolated tests, health checks, HTTPS deployment, evaluator smoke test, rollback plan and owner walkthrough. Keep modules small and typed. |
| N7 | Usability | Accessible labels and keyboard controls, mobile chat, legible Hindi and Tamil fonts, visible confirmation and ownership, actionable errors, and safe empty, stale and loading states. |

## 7. Measurement and evaluation

**Operational dashboard proposal.** Fix a tenant, brand and first eligible NDR cohort in an IST date range, show an as-of time and count distinct shipments once. Keep separate per-NDR drill-downs. Assign a shipment's latest verified disposition to its cohort. A subsequent failure can reopen a case. Expose pending states, exclusions and currently unresolved counts instead of dropping them silently.

| Measure | Numerator and denominator or clock |
|---|---|
| Contacted | Distinct eligible shipments with a first outbound chat accepted by the channel. A reminder or duplicate send adds zero. Separately count distinct customers who answer, so manual reach of about 35% is compared with responses. |
| Timely contact | Eligible shipments contacted within 30 minutes of failed attempt / all eligible shipments due for contact. Show yet-to-be-due, late intake and historic backlog explicitly. |
| Resolved | Distinct contacted shipments with a verified reattempt, address update, TMS payment-link issuance or confirmed RTO. This counts resolved desk actions. A link still has pending payment status. Surface unresolved customer needs and open remote NDRs separately. |
| Rescued % (provisional) | 100 × distinct contacted shipments whose current verified disposition is reattempt, address correction or payment-link issuance / contacted shipments. Show component counts and mark pending payment. RTO, abuse, opt-out and handoff alone never count as rescues. |
| Median time to resolve | Median of verified resolution timestamp minus failed attempt timestamp for the resolved cohort. Show open ages and desk handling time separately. Confirm clock and treatment of reopened cases with ops. |
| Final impact | Measure RTO and re-attempt success with final outcomes as in [discovery](discovery.md). A verified rescue for finance requires delivery following intervention. Cost per delivery does not establish causal lift without a comparison cohort. |
| ₹ per rescue | Sum all pilot variable model, channel, voice if used, infrastructure allocation and agreed desk costs including failed cases. Divide by provisional recoveries or independently verified deliveries, with explicit labels. Show unavailable inputs and currency assumptions. Explain above ₹10. Zero denominator yields “N/A”. |

**G1 offline evaluation.** A private harness supplies only scenario metadata and ordered turns to the same orchestration, using a fake clock, synthetic shipment context and controlled TMS double independent of gold. Keep `gold` accessible only to the scorer after each run. No live customer contact, model training on test answers or per-case overrides. Run all 300 and report action matches / 300, plus per-language, per-reason and per-action breakdowns, confusion counts, exact validated field matches, intermediate bad-pin rejection, consent behavior, confirmation, count of effects, forbidden promises and measured or explicitly estimated costs. Count timeouts and failures. Report duplicates and stricter-policy deviations. Add held-out paraphrases and fault tests. No accuracy or cost result has been measured in Phase 0.

## 8. Release and walkthrough

Rehearse a 20-minute explanation covering a failed delivery end to end, the lost-response timeline, an unsafe-input demonstration, human takeover, a wrong-reschedule incident, deliberate scope choices and week-one checks. See the [decision record](DECISIONS.md) for milestones and unresolved questions. No publication, infrastructure provisioning or application implementation belongs to this phase.
