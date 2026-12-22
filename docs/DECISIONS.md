# RescueDesk decision record

**Phase 0 · Proposed unless explicitly required.** The official problem statement sets the contest boundary. Pilot documents supply customer needs. The owner chooses the implementation phase. See [requirements](REQUIREMENTS.md) for contracts and evidence, [architecture](../ARCHITECTURE.md) for mechanisms, and [the checklist](SCORING_CHECKLIST.md) for verification.

## Decisions and trade-offs

| ID | Choice and evidence | Cost or revisit condition |
|---|---|---|
| A01 | Use the preferred Next.js, TypeScript, Tailwind CSS and shadcn/ui web interface. A WhatsApp-style chat is permitted. Use FastAPI with Pydantic for the exact evaluation hooks. | Two runtimes to deploy. Keep business logic in Python. A real WhatsApp integration would require delivery semantics and consent review. |
| A02 | Use a modular backend plus a worker, SQLAlchemy, Alembic and PostgreSQL. Database transactions can protect business state, job identity and audit records together. | Requires careful leasing and short transactions. Measure contention before introducing another queue or service. |
| A03 | Poll paginated open NDRs. Kickoff reports webhook drops. E1 uses direct AWB lookup. Read current shipment state before eligibility decisions. | Costs quota. Prioritize fresh work and isolate evaluator lookups. Add a webhook only after verifying authentication, delivery and deduplication semantics. Continue polling if added. |
| A04 | Use HTTPX with a shared per-key quota and a durable action ledger. The live replay returned one booking after two identical requests. | Extra database round trips. In ambiguous cases hold the shipment for review, even when that delays the response. Revisit replay horizons once key retention is known. |
| A05 | Bind one credential fingerprint to one tenant scope. Encrypt the supplied key for later turns and recovery. Use opaque conversation IDs since E2 has no key. | Secret storage and expiry require operational controls. Key rotation across an existing tenant needs an explicit mapping from the TMS team. |
| A06 | A deterministic state machine controls consent, confirmations, actions and output. Use structured LLM intent suggestions only on locally allowlisted features. | Less flexibility on unseen wording. Measure incremental benefit over local parsing on separate paraphrases. Privacy uncertainty always disables the model path. |
| A07 | Support four language modes, local date rules and explicit revision-bound confirmation. Use a language picker for missing preferences. | More templates and native-speaker review. A confirmation turn adds friction but prevents unintended courier instructions. |
| A08 | STOP persists before remote sync and suppresses future contact for the known customer within the tenant. Show a local chat status without an outbound message. | Conflicts with the sample request for a single acknowledgement. Confirm policy before changing this. No cross-tenant sharing of contact data. |
| A09 | Use one reminder after an initially silent chat and then hand off. Start with configurable +30 and +60 minutes relative to the preceding send. Human claim pauses automation. | Intervals are pilot hypotheses. Test desk capacity and quiet hours. Defer voice to avoid unsolicited calls and uncontrolled spend. |
| A10 | Keep local workflow completion separate from NDR closure and physical delivery. Payment requests and address updates stayed open in the sandbox. | Display provisional recoveries and their components. Finance still needs delivered and returned outcomes. Do not automatically schedule another attempt after an address or payment update. |
| A11 | Prefer one set of verified templates and constrained manual fields. Make brand tone, actions and languages configurable after core flows are stable. | Operators have less flexibility. Soliciting a supervisor review is safer than promising terms that the brand has not authorized. |
| A12 | Use Pytest with a controllable clock and HTTPX doubles, real PostgreSQL for races, Playwright for two-sided UI scenarios and a final isolated deployment smoke test. | Maintaining realistic doubles takes work. Compare them to the documented and observed TMS behavior before release. |

## Five-day implementation proposal

The following plan starts only after Phase 0 sign-off. Keep the milestones small enough for the owner to explain the critical transaction and its failure modes. Prove the highest-risk write early.

| Day / phase | Deliverable | Exit evidence |
|---|---|---|
| 1 · Contracts and reliability | After unlock, prepare a clean public-repo workflow with raw inputs excluded. Establish typed TMS models, tenant binding, migration, quota, pagination, retry policy and a single booking ledger. Define evaluator shape tests before exposing routes. | Owner can trace an AWB under two isolated fixture keys. A simulated commit followed by a lost response and restart produces one booking. No private values in captures. |
| 2 · First usable conversation | Implement both flag-gated hooks and web chat through the same path. Complete an unreachable customer's confirmed reattempt. Include STOP, language selection, validation, ownership checks, timeline and reminder cancellation from the start. | Synthetic end-to-end turn waits for verified TMS change. Repeat the confirmation, interrupt with STOP, and inspect history. |
| 3 · Remaining policy and languages | Complete address, pincode, prepaid, return, denial, abuse and off-topic flows. Add native templates, consent-safe model extraction, reminder and escalation jobs. Begin 300-case evaluation. | All mandatory paths exercised with four-language cases. Expose mismatches and policy deviations. No prohibited promises or privacy leaks. |
| 4 · Desk and measurement | Live list, filters, claim, reply, release, shipment timeline, metrics and costs. Add brand configuration if mandatory paths are stable. Stage HTTPS deployment and review operational alerts. | Two-browser takeover demonstration, hand-checked metrics, clean restart and staging hook smoke test. |
| 5 · Release and rehearsal | Rerun offline evaluation and resilience tests. Finish public documentation, privacy and history scan, production deployment, isolation smoke test, native-script and serviceability demos. | Confirm public repository creation timing, anonymous access, eval flag, working URL, independent TMS read-back, checklist evidence, rollback and 20-minute rehearsal. |

**Cut order under time pressure.** Leave out voice and webhook work first, then broad brand customization. Preserve evaluator compatibility, working chat, privacy, multilingual essentials, confirmation, serviceability, write safety, timeline, operational takeover, tests and deployment. Publish measured gaps. Do not claim accuracy or a rescue from planned functionality.

## Open questions and safe working assumptions

| Owner | Question | Until answered |
|---|---|---|
| Organiser and legal | Is one final STOP receipt required in E2 despite “never message again”? Is `messages: []` accepted? | Suppress immediately, show a local status and report action accuracy separately from acknowledgement behavior. |
| Organiser | What are evaluator timeouts, error expectations, inactive AWB behavior, and repeated start semantics? | Preserve exact success shapes. Bound waits, reuse eligible conversations and return no false success for unresolved writes. |
| Karan | How long are idempotency keys retained, at what scope, and what happens on concurrent or changed payloads? | Unique keys across operations. Freeze payload on dispatch. No late blind replay or replacement of an uncertain operation. |
| Karan and Fatima | Is an address change or prepaid request sufficient, or must the desk also arrange a reattempt? How is a wrong booking corrected? | Verify the requested mutation only. Flag follow-up needs for the desk. No automatic extra booking or undocumented cancellation. |
| Ritu | How should the initial backlog, customer quiet hours, reminder intervals and mid-flow inactivity be handled? What can the desk absorb? | Prioritize fresh failures, separate backlog and missed SLA reports, one reminder for no reply and desk review for stalls. |
| Ritu and finance | What denominator produced 31%, what maturity window applies, how are later attempts counted, and what is included in ₹10? | Report explicit provisional definitions. Obtain actual delivery and RTO outcomes, a matching control cohort and agreed operating costs before estimating savings. |
| Legal and IT | How far does consent withdrawal extend across brands, devices and tenants? Which data retention, human access, model provider and region are approved? | Suppress within tenant across known matching contacts, isolate tenants, minimize encrypted data, disable third-party calls where uncertain and use synthetic cases for demos. |
| Owner | Which deployment host, managed secrets and model budget are available? | The owner selected [itsutsaw/rescuedesk-ndr](https://github.com/itsutsaw/rescuedesk-ndr) for the planning documents. No live deployment, paid model or real customer traffic during planning. |

## Wrong-reschedule role-play

> Ritu, I would freeze further changes for this shipment and ask the desk to check the courier's current run before the next dispatch. I would compare the customer's confirmed date and slot with what we sent and what the TMS recorded. Until we know which step failed, I would avoid sending another booking. The assigned operator will coordinate the correction through the approved dispatch process and update the customer only if contact is permitted. I will report the scope, the verified correction and what we changed to prevent a repeat.

Then show the timeline. Distinguish a misunderstood date, a stale confirmation, a duplicate dispatch and a lost acknowledgement using the proposal revision, timestamps, attempt count and TMS events. Check for other shipments on the same software version. Pause affected automation if systemic. Add a reproducing regression test and monitor the affected cohort. Never claim a cancellation API or guarantee a corrected slot before verification.

## Week one and the technical walkthrough

Start with an agreed small set of brands and a comparable manual cohort. Check first contact within 30 minutes, response rate, backlog age, resolution time, handoff load, wrong bookings, duplicate events, opt-out violations, retries and spend daily. Segment by language, reason, brand and attempt number. At week end review misses with the desk. Follow both cohorts to maturity for the four-week RTO and re-attempt goals.

| Minutes | Show and explain |
|---|---|
| 0–3 | Manual desk bottleneck, users, workflow and goals. Distinguish 18% first-attempt failure from 31% RTO. |
| 3–7 | Trace the two evaluation calls, tenant binding and a multilingual confirmation through the same engine as chat. |
| 7–12 | Walk one transaction line by line. Demonstrate a dropped response, recovered key, one booking and timeline evidence. |
| 12–15 | Show a rejected pin, safe payment wording, STOP and takeover. Explain what the model can see. |
| 15–18 | Role-play the incident. Discuss visibility, rollback and cuts under the five-day constraint. |
| 18–20 | Show measured evaluation errors, cost assumptions, week-one indicators and remaining unknowns. |
