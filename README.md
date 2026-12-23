# RescueDesk · Dellivery NDR Rescue

RescueDesk is a pilot for resolving failed deliveries. **Phase 1 covers contracts and reliability.** It has a FastAPI service, PostgreSQL migration, TMS client, durable write dispatcher and recovery worker. The conversation engine, website, operator console and deployment are future work.

## Run locally

Use Python 3.12, [uv](https://docs.astral.sh/uv/), and PostgreSQL 16 with server and client binaries on PATH. Run commands from the repository root as an ordinary user. These instructions create an isolated development cluster on a private Unix socket on Linux or macOS. Keep the checkout path short enough for a Unix socket. No TMS key or external account is needed for tests.

### First run

```bash
uv sync --locked
umask 077
mkdir -m 700 .local
export PGHOST="$PWD/.local"
initdb -D .local/db --auth-local=trust --auth-host=reject --encoding=UTF8 --locale=C
pg_ctl -D .local/db -l .local/postgres.log -o "-c listen_addresses='' -k '$PGHOST'" -w start
createuser --no-superuser --no-createdb --no-createrole rescuedesk
createdb --owner=rescuedesk rescuedesk
createdb --owner=rescuedesk rescuedesk_test
uv run python - <<'PY'
from pathlib import Path
from urllib.parse import quote
from cryptography.fernet import Fernet

socket = quote(str(Path(".local").resolve()), safe="")
with Path(".env").open("x") as out:
    for name, db in [("DATABASE_URL", "rescuedesk"), ("TEST_DATABASE_URL", "rescuedesk_test")]:
        print(f"{name}=postgresql+psycopg://rescuedesk@/{db}?host={socket}", file=out)
    for name in ("ENCRYPTION_KEY", "FINGERPRINT_KEY"):
        print(f"{name}={Fernet.generate_key().decode()}", file=out)
    print("ENABLE_EVAL_API=false", file=out)
PY
uv run alembic upgrade head
uv run alembic check
```

For an existing PostgreSQL installation, use [.env.example](.env.example) as the template instead. Supply two distinct database URLs and two independent URL-safe base64 keys of 32 decoded bytes. Use a role that owns its development databases without superuser or BYPASSRLS privileges. The test database name must end in `_test`. Each database test creates its own random schema, applies the real migration and removes just that schema. Never point tests at production.

Keep the keys stable and private. Losing the encryption key prevents recovery. Changing the fingerprint key changes tenant and record identities. Store both outside the database. There is no global TMS key. The optional `TMS_TIMEOUT_SECONDS` controls HTTPX read/write timeout, default 5 seconds, maximum 10.

### Upgrade an existing Phase 1 database

Pause the API and workers, back up the database, then run `uv run --locked alembic upgrade head` and `uv run --locked alembic check`. Restart with the updated code. Migration `0002` preserves existing actions as revision 1. Downgrade to `0001` is refused once multiple revisions exist for a tenant, NDR and action kind.

### API and worker

```bash
uv run uvicorn backend.main:create_app --factory --host 127.0.0.1 --port 9000 --no-access-log
```

In a second terminal, run the liveness check and one recovery pass.

```bash
curl -fsS http://127.0.0.1:9000/health
uv run python -m backend.worker --once
```

Expect `{"status":"ok"}` from the process liveness check. It does not query PostgreSQL or the TMS. Swagger is at [localhost:9000/docs](http://127.0.0.1:9000/docs). Run `uv run python -m backend.worker` to revisit due actions every two seconds. A recovery pass **can send real TMS writes** for previously reserved actions. The worker never creates bookings from raw feed rows.

For later sessions, stop or restart the private database with the appropriate command.

```bash
pg_ctl -D .local/db -w stop
pg_ctl -D .local/db -l .local/postgres.log -o "-c listen_addresses='' -k '$PWD/.local'" -w start
```

### Verify

```bash
uv run pytest -q
uv run ruff check backend migrations tests
uv run ruff format --check backend migrations tests
uv run alembic check
```

For the primary walkthrough, run `uv run pytest -v tests/test_actions.py -k 'restart or lost_response or parallel'`. Tests use HTTPX MockTransport and synthetic data. No external TMS writes or customer contact occur. Run `uv run --locked pytest -v tests/test_revisions.py` to trace corrections and recovery. Migration tests use disposable schemas with both empty and synthetic populated tables. A downgrade to base drops all seven application tables. Back up data and pause workers before any real rollback.

## Evaluation surface

Set `ENABLE_EVAL_API=true` in the API environment and restart to inspect the [exact schemas](backend/contracts.py). Both routes default to absent. When enabled, valid requests return HTTP 501 pending the conversation engine. Malformed requests receive a generic 422. No test answers or invented conversation results are returned. The successful envelopes below are contract targets.

| POST path | JSON input | Required success envelope |
|---|---|---|
| `/api/eval/conversations` | `{"awb":"…","tms_api_key":"…"}` | `{"conversation_id":"…","messages":[{"text":"…"}]}` |
| `/api/eval/conversations/{id}/messages` | `{"text":"…"}` | `{"messages":[{"text":"…"}]}` |

## Trace one action

1. [database.bind](backend/database.py) derives a tenant UUID from a keyed fingerprint of the supplied credential and stores its encrypted form. A worker can restore the same binding after a restart. Each transaction sets the tenant locally. The shared directory contains only opaque IDs.
2. [TmsClient](backend/tms/client.py) loads that credential, restricts calls to the verified sandbox, and accounts for every attempt with a shared PostgreSQL quota. [intake](backend/intake.py) imports a single lookup or scans open pages. Repeating a scan is safe. A scheduled poller is still pending.
3. [Ledger.prepare](backend/ledger.py) takes a validated, confirmed command. It locks the shipment, checks for conflicts and commits the immutable request and random idempotency key. A corrected address or slot needs fresh confirmation and [proof that the previous command had no effect](ARCHITECTURE.md#correcting-a-command-that-had-no-effect). The corrected command gets a new key. No public route accepts a confirmation flag.
4. [Dispatcher.run](backend/dispatch.py) claims a lease, checks the live shipment and NDR, validates serviceability when needed and records dispatch before sending. A validated response proves a successful mutation. A timeout requires a fresh shipment read and matching new timeline evidence.
5. [worker](backend/worker.py) recovers due actions, including expired leases. A retry can use only the saved request and key. A conflicting history, exhausted retries or an expired local replay window means human review. Only `verified` is success.

The [architecture](ARCHITECTURE.md) and [decision record](docs/DECISIONS.md) explain trade-offs and remaining risks. See [discovery](docs/discovery.md), [requirements](docs/REQUIREMENTS.md), [test evidence](docs/SCORING_CHECKLIST.md) and the [AI usage log](docs/AI_USAGE.md).
