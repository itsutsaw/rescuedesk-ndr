# RescueDesk architecture

**Phase 1 implementation and approved design.** The sections below describe the full target system. The [README](README.md) documents the runnable backend and the [verified interfaces](docs/REQUIREMENTS.md#3-tms-contract) define the sandbox boundary.

## What exists in Phase 1

The FastAPI factory offers process liveness and optional contract stubs. No conversation, contact or UI is initiated. The Python intake service, dispatcher and worker are separate from the stubs. A caller binds a supplied credential with `bind` and uses the resulting scoped client for `lookup` or `scan`. The worker only recovers durable actions. It does not scan an evaluator tenant or initiate customer contact.

| PostgreSQL relation | Identity and role |
|---|---|
| `tenants` | One opaque UUID derived from an independent keyed fingerprint of the tenant key. The worker enumerates IDs only. |
| `credentials` | One per tenant with encrypted bearer key and shared pause deadline. No plaintext customer data. |
| `quota_reservations` | Rolling timestamps under a per-credential row lock. Each HTTP attempt consumes a reservation. |
| `shipments` | Unique tenant and AWB digest, encrypted AWB and most recently observed status, payment mode and shipment-level opt-out. |
| `ndr_events` | Multiple failures per shipment, deduplicated by tenant and external NDR digest. Minimal failure context, no source phone or address. |
| `actions` | One current revision per tenant, NDR and action kind. Each revision retains its immutable encrypted request, digest, unique key and revision number, plus its own state, evidence, due time, counters and lease. |
| `timeline_events` | Ordered by identity sequence, tied to one shipment and NDR, optionally one action. Append-only to the runtime through row policies. Carries safe event codes, attempt numbers and timestamps. |

All relations except the opaque tenant directory use forced PostgreSQL row-level security. Composite foreign keys tie records to their owning tenant and shipment. An unscoped transaction cannot read protected rows. A trusted process sets transaction-local context after credential binding. This does not defend against a compromised database owner. Use separate restricted runtime and migration roles in production.

### Write and recovery example

A trusted caller passes one confirmed afternoon booking to `Ledger.prepare`. The shipment lock serializes concurrent confirmations. An identical request returns the current action ID. A different request must pass the correction rules below. A second transaction observes the same encrypted request and idempotency key before HTTP dispatch. A database trigger prevents editing that intent.

`Dispatcher.run` claims a 90-second lease, rechecks the shipment, NDR and any required serviceability, then commits a dispatch marker and the protected digest and length of the prior timeline. A successful matching mutation response finalizes the ledger. After a lost reply, a shipment read showing the original prefix plus one matching booking and correct date and slot finalizes it without a second POST. The original key and bytes can be replayed only when evidence remains consistent and the retry budget permits. Conflicting history or exhausted retries go to review. A stale lease holder cannot overwrite a newer result.

### Correcting a command that had no effect

For example, the first POST for a morning slot returns a definitive HTTP 422. The customer confirms an evening slot. The trusted caller supplies `confirmed=True` for that exact change. Under the shipment lock, [the ledger](backend/ledger.py) locks the current action and checks its last append-only event. A correction requires an unleased, unverified action and one of these combinations.

| Prior outcome | Required evidence | Decision |
|---|---|---|
| Address failed serviceability validation | `review`, zero dispatches, `unserviceable` at attempt 0 | Allow a newly confirmed address. Check the pin again before sending. |
| TMS rejected an address or reattempt | `rejected`, one dispatch, `http_422` at attempt 1 | Allow a newly confirmed, different request of the same kind. |
| Anything else, including missing evidence | Pending, dispatching, uncertain, verified, generic review, or any failure after an ambiguous POST | Keep the existing reservation. A later rejection cannot disprove an earlier effect. |

The transaction marks the morning action `superseded`, appends that event and flushes the change to release its index entries. It then stores the evening action as revision 2 with a fresh key, recording `correction_confirmed` and `reserved`. A conflict or crash before commit rolls back both parts. The original state, key, request and timeline remain available. A crash after commit leaves only revision 2 eligible for recovery. Retries use its saved key and bytes.

[Migration 0002](migrations/versions/0002_action_revisions.py) makes existing actions current revision 1. PostgreSQL enforces unique revision numbers and request digests within each tenant, NDR and kind. A delayed copy of a superseded request cannot create a third revision. Partial unique indexes enforce one current revision per kind and one active non-opt-out change per shipment. A check constraint prevents superseding leased, pending, uncertain or verified work. The ledger also checks the event evidence.

Phase 1 trusts the internal caller to obtain fresh confirmation for each changed payload. The backend has no public confirmation flag. Capturing customer assent against a specific proposal remains future work.

A competing dispatcher reads the action’s current state. Phase 2 must wait for verified completion before returning a successful conversation turn. The current timeline captures ledger transitions and remote reconciliation outcomes. Full operator and message histories and mirrored remote timeline rows remain planned.

## 1. One workflow behind three entry points

```mermaid
flowchart LR
  T[Dellivery TMS] -->|NDR pages| P[Poller]
  P --> W[Application services]
  C[Customer web chat] <--> A[FastAPI]
  O[Ops console] <--> A
  E[Evaluation hooks] <--> A
  A <--> W
  W <--> S[Conversation state machine]
  S --> L[Local privacy filter]
  L -->|Allowed features only| I[Structured intent extraction]
  I -->|Validated suggestion| S
  W <--> D[(PostgreSQL)]
  B[Worker] <--> D
  B --> W
  W --> H[HTTPX TMS adapter]
  H -->|Per-key budget| T
```

Use a modular Python application in two processes, an API and a worker, backed by one PostgreSQL database. The worker owns scheduled polling, reminders, handoffs and recovery. FastAPI handles interactive requests and waits for required writes through the same dispatcher. PostgreSQL holds the durable work queue. No second broker or distributed orchestration service for this pilot.

| Boundary | Responsibility | Must stay outside |
|---|---|---|
| Next.js, TypeScript, Tailwind CSS, shadcn/ui | Mobile chat, keyboard-accessible desk, filters, timeline, masked details, claim and reply controls. Poll local views for updates. | TMS keys, direct sandbox requests and decisions about permission |
| FastAPI and Pydantic | Parse exact hooks, authorize channel and operator scopes, bind tenant, serve typed responses and safe errors. | Long-lived in-memory case state |
| Application services | Load current state, sequence turns, coordinate transactions, execute validated actions and update projections. | Direct construction of provider-specific requests |
| Domain | Consent, ownership, brand policy, language, relative dates, address handling, immutable proposals, state transitions and reviewed message templates. | Network calls and ORM sessions |
| Intent adapter | Optional model extraction with a strict schema and timeout behind a local privacy gate. | Raw messages, identifiers, tools, authority to mutate or compose outbound free text |
| TMS adapter | HTTPX client, typed observed models, explicit timeouts, paging, retry classification, rate gate and effect comparison. | Deciding what the customer consented to |
| Storage and worker | SQLAlchemy transactions, Alembic migrations, row locks, durable jobs, leases, attempt history and aggregate queries. | Independent implementations of conversational policy |

## 2. How a case moves

1. **Resolve tenant.** A configured pilot poller uses its own server-side credential. E1 uses exactly the supplied key, calculates a keyed fingerprint for lookup and binds the encrypted secret to a tenant. E2 supplies only the opaque conversation ID. Rehydrate its original tenant and credential. No global mutable authorization header. Never poll all 2,000 cases for an evaluator key.
2. **Discover work.** Poll open pages starting at 1 with 50 per page, following `next_page` until null. Save progress per tenant and scan, stop on repeated page pointers, and repeat scans to recover from changing membership. E1 uses the documented AWB lookup directly. Upsert by tenant and NDR ID. Ignore older snapshots for current shipment fields.
3. **Check eligibility.** Fetch live shipment state and consult local suppression and case history. An open NDR may already have an address change, payment link or opt-out. Correlate events with the specific failure and attempted time. Escalate ambiguous histories instead of contacting again. An explicitly closed NDR, opted-out customer or already completed case cannot start new outreach for the same failure.
4. **Open once.** Select the reason and language template. Commit one opening and a reminder job with unique logical identities alongside case state and timeline. The browser reads committed chat messages. E1 returns the same persisted opening for a safe repeated start.
5. **Process a turn.** Sequence inbound text, persist it encrypted and cancel any no-reply job. Check consent before automation, including in human-owned cases. Run the local parser and optional intent adapter outside locks. Recheck version, owner and consent before proposing or acting. Keep the recap in the active language and bind agreement to the exact proposal.
6. **Apply once.** Validate confirmation and eligibility, reserve the immutable write and execute the dispatch protocol below. Commit confirmed outcome, timeline and visible response together. Interactive calls wait for the required effect. E2 returns only ordered agent replies from the turn.
7. **Observe.** An authenticated operator can see actions in progress, claim a conversation atomically, handle it under identical policy and release it deliberately. Scheduled tasks use the same authority checks. Server-side queries aggregate verified outcomes using the [measurement definitions](docs/REQUIREMENTS.md#7-measurement-and-evaluation).

## 3. Conversation control

Keep three independent facts explicit. **Stage** describes conversational progress, **owner** determines who can reply and **suppression** can block every sender. A pending remote operation survives a handoff or a later STOP.

| Stage or interrupt | Transition and controlled effect |
|---|---|
| New → awaiting reply | Check eligibility and send the reason-specific opening once. |
| Awaiting reply → collecting | Choose intent from current turn and context. Preserve validated fields. Ask for missing details. |
| Collecting → awaiting confirmation | Validate date/slot or address/serviceability, or clarify prepaid or refusal. Recap exactly one proposal with its revision. |
| Awaiting confirmation → collecting | A correction or disagreement invalidates the old revision. Ambiguous input cannot authorize a write. |
| Awaiting confirmation → applying | Verify explicit assent to the current revision, recheck fields, consent, current shipment and ownership, and persist one action. |
| Applying → resolved, collecting or review | Verified action closes the local workflow. A proven no-effect rejection can return to collecting for fresh confirmation. Unknown effects remain protected during reconciliation and review. |
| Any stage with withdrawal | Suppress immediately, invalidate queued contact, record opt-out intent and synchronize. Do not send after withdrawal. Review any in-flight non-consent action separately. |
| No reply | After the configured delay send one reminder only if still silent and eligible. Another delay leads to a desk queue entry, never a second reminder. |
| Abuse, off-topic or bargaining | Close abuse politely without mutation. Redirect unrelated questions. Decline promises and return to permitted options. A withdrawal takes precedence. |
| Claim or release | Compare and increment the version under lock. Pause bot jobs on claim. Only the assigned authorized human may respond. Release after reviewing remote state and explicitly choosing the next stage. |

For language and intent, prefer deterministic detection of safety signals, script, dates, slots and address spans. Use an allowlist of locally recognized intent cues, coarse language, stage and missing-field flags to build model input from scratch. Never pass arbitrary unmatched text. Local address and phone handling stays outside the model path. A Pydantic response can suggest an intent, language and confidence. Reject unknown values, extra fields and impossible transitions. If the input cannot be represented safely, or model output conflicts with policy, use local clarification or escalate. Compose outbound replies from reviewed templates with local interpolation. Constrain operator sends with reviewed templates and validated fields too.

## 4. Proposed PostgreSQL model

These are logical relations, with scope to combine low-volume tables during review. Use UUID primary keys, UTC `timestamptz` values, IST business dates and explicit states. Every child includes `tenant_id`. All listed business uniqueness and foreign keys include the tenant, even when omitted below. Include a unique `(tenant_id, id)` target on referenced rows. Use composite foreign keys, tenant-bound repositories and PostgreSQL row-level policies with transaction-local tenant context. Deny access without a scope. Restrict the global capability lookup to resolving one hashed token to its internal scope. It grants no cross-tenant listing.

| Relation | Important fields | Constraints and use |
|---|---|---|
| tenants | id, unique key fingerprint, encrypted credential or secret reference, purpose, expiry, paused_until | One identity per sandbox key. Secret encryption and HMAC secrets live outside the database. Disable arbitrary tenant switching. |
| brand_policies | brand, version, allowed actions, languages, tone | Unique brand and version. Capture applied version. Safety overrides policy. |
| operators | authenticated subject, role, active | Unique membership per subject. Check tenant and role on every desk action. |
| shipments | encrypted AWB, AWB keyed digest, brand, contact digest, encrypted current details, status, payment mode, next attempt, remote opt-out, observed time | Unique AWB digest per tenant. Lock this row for conflicting operations even across NDRs. |
| ndr_events | shipment_id, external NDR ID, reason, attempt number, attempted_at, observed_at, language, encrypted minimal snapshot | Unique external NDR ID. Index intake age and reason. Preserve distinct failures for a shipment. |
| suppressions | tenant-bound digest of normalized contact, suppressed_at, source, sync state | Unique contact digest. Also retain a shipment block if contact cannot be resolved. Check before every outbound operation. |
| conversations | ndr_id, public token digest, channel, stage, owner, revision, language, first contact/reply, reminder and resolution times, disposition | Unique NDR. Globally unique random capability digest for E2 with a protected recoverable token for start replay. Index owner, state and age. |
| messages | conversation_id, sequence, direction, sender, encrypted text, logical send identity, timestamp | Unique conversation sequence. Unique outbound identity for opening, reminder and each reply. Preserve separate inbound turns. |
| proposals | conversation_id, revision, type, encrypted fields, digest, confirmed_by_turn, status | Unique conversation and revision. At most one live proposal per case. Persist an immutable confirmed revision. |
| actions | shipment_id, ndr_id, proposal_id if applicable, kind, revision, superseded, idempotency key, encrypted path/body, digest, status, attempts, lease, next retry time, verified_at | Unique key per tenant and one current revision per NDR and kind. Only one active conflicting delivery change per shipment. Allow a separate, high-priority opt-out. |
| timeline_events | shipment_id, sequence, ndr_id, related message/action, actor, type, source, occurred_at, recorded_at, safe evidence | Append-only. Unique shipment sequence and source identity. Record attempt numbers and outcomes. Protect remote detail behind restricted storage. |
| jobs | type, reference, due_at, lease owner/expiry, state, dedupe key, scan cursor | Unique dedupe key. Index runnable jobs. Recover expired leases under row locks. |
| quota_reservations | credential fingerprint reference, reserved_at, request class | Serialize admission via tenant row and indexed rolling window. Include failed calls and retries. |
| cost_entries | shipment_id when attributable, source, units, rate version, amount in INR, estimated flag | Use decimals. Deduplicate by metering event. Include unallocated costs in finance totals. |

**Storage rules.** Store the minimum required content. Encrypt private chat, corrected addresses and sensitive requests with authenticated encryption and managed keys. Separate fingerprinting keys from encryption keys. Avoid persisting payment URLs when the TMS delivers them. Define retention, deletion and audit access with legal. Apply the same protections to backups. Sanitize errors before they reach tracing, reverse proxies, analytics or test reports. Suppression and unresolved writes must survive routine cleanup.

**Boundary checks.** Disable access logging of raw URLs because AWBs appear in paths or queries and the conversation token grants access. Replace FastAPI validation errors that could echo a key or customer text with allowlisted error codes. Disable redirects on credentialed HTTPX requests. Encode each path segment and use query parameters for lookup. Test malformed inputs at the proxy, API and adapter boundaries.

## 5. Protocol for a single business effect

1. **Reserve before the network.** In one transaction, lock the shipment and conversation in a consistent order, verify the proposal revision, actor, consent and remote preconditions, and check for an existing action. Identify a booking by tenant, shipment, NDR and logical booking intent. A new inbound message, request retry or new proposal revision cannot bypass a pending or verified booking for that NDR. Explicit changes to existing bookings require human review as no cancellation contract is documented.
2. **Persist.** Create the action once with a random unique idempotency key, exact method, path, canonical body, digest and credential binding. Commit the action, timeline and pending state together. An opt-out derives its own action identity from the suppression and shipment. Never regenerate a body from later chat state.
3. **Dispatch.** Claim a short renewable lease, obtain quota, and recheck version, consent and ownership immediately before dispatch. Cancel unsent stale work. Commit a dispatch marker before HTTP. Do not hold database locks across the network. The API and recovery worker compete for the same action lease. A competing request reads or waits for the existing result.
4. **Verify.** Parse the expected shape and compare the AWB and requested fields. Persist the outcome and next local state atomically. Deduplicate the success reply by the action. If an operator has taken over or STOP arrived during the call, capture the effect without emitting a stale bot message.
5. **Recover.** Treat a lost response, transport timeout, malformed success, worker crash after dispatch or 5xx as potentially committed. Read the current shipment and compare to intent and prior timeline. If a matching new effect is clear, finalize once. If still safe and unconfirmed, replay **only** the original request with the saved key under bounded retries. When the admissible replay window is uncertain after a long outage, data conflicts, or evidence remains ambiguous, hold for ops. Never infer “no write” from an unchanged NDR. Never issue a fresh key for the same effect.

| Intent | Evidence for reconciliation on the current shipment |
|---|---|
| Booking | Matching date and slot with `REATTEMPT_SCHEDULED` status and a single relevant booking event |
| Address | Matching line, landmark, city and pin plus a relevant `ADDRESS_UPDATED` event |
| Online payment | `PREPAID_PENDING` with `PAYMENT_LINK_SENT` for this attempt. Never request a second link just because COD remains on the NDR. |
| Return | `RTO_CONFIRMED` status and corresponding event |
| Opt-out | `opted_out=true` and `CUSTOMER_OPTED_OUT` history. Any positive opt-out evidence blocks contact even if the rest is missing. |

The observed timeline has no stable event ID. Preserve ordered observations and reconcile the existing prefix, time, type and protected detail digest. Keep repeated events at different positions. If history is reordered or rewritten, show an anomaly for review. A matching historical action from an earlier attempt is insufficient proof. Store local and remote evidence separately. This is an idempotent-effect strategy, with no claim of distributed exactly-once delivery.

## 6. Capacity and failures

- **Quota.** Use the database clock, a per-key lock and timestamped dispatch reservations shared by all processes. Check the last rolling 60 seconds before every request, with a small safety margin. Consume reservations immediately, expire stale unsent grants safely and recheck before use. A 429 pauses that key through Retry-After. Reschedule on contention. Prioritize opt-outs, interactive work and ambiguous writes while reserving progress for polling. External users of the same key may still trigger 429.
- **Capacity.** A 2,000-row scan takes 40 pages at 50 per page. At 30 calls/minute it consumes 80 seconds of sustained capacity. A scan plus 2,000 individual state reads consumes 68 minutes of capacity before retries. Page scans must continue while checks run. Prioritize fresh eligible failures over backlog, use separate demo and evaluation tenants, measure missed deadlines and agree a backlog policy. Never sacrifice opt-out checks to meet the SLA.
- **Timeouts.** Set finite HTTPX connect, read, write and pool limits plus an overall request budget. Initial proposal is three total immediate attempts with exponential full jitter for transient faults, subject to quota and deadline. Respect a longer Retry-After or defer durable work. Tune against measured latency and the grader limit. Reject non-retryable validation errors, re-prompt for correctable inputs, quarantine authentication failures and stop on tenant mismatch.
- **Recovery.** Reclaim due jobs with row locks and skip already claimed rows. A process crash before intent commit causes no HTTP effect. A crash after dispatch resumes reconciliation. If PostgreSQL is unavailable, fail closed on sends and writes. On model failure use reviewed prompts or a desk handoff. The web channel uses committed message records, so a retry cannot duplicate a logical send.
- **Observability.** Monitor first-contact age, oldest queued job, throttle waits, retries, latency, action uncertainty, conflicts, opt-out lag and provisional recoveries. Use internal correlation tokens only in logs. No customer content or bearer values in diagnostics. Alert on duplicates, policy violations and ambiguous actions.

## 7. Deployment and verification plan

Serve web and API under a TLS origin with exact evaluation paths routed to FastAPI. Keep PostgreSQL private and run an independently restartable worker. Use managed secrets, restricted database roles and scoped session access. Protect desk mutations from cross-site requests. Provide readiness, liveness and migration checks without secret disclosure. Disable public debug pages. Roll out schema first, then API, worker and UI. Pause dispatch on rollback, preserve original action records and reconcile leases before resuming.

Use Pytest for state transitions, fake-clock scheduling, HTTPX fault sequences and real PostgreSQL race and restart tests. Use Playwright for customer and operator sessions, small screens, script rendering and simultaneous takeover. Smoke-test the deployed evaluator path using isolated synthetic shipments and verify TMS state independently. Detailed cases are in the [scorecard](docs/SCORING_CHECKLIST.md).
