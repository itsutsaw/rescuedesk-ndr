"""Recover pending effects across tenants. Never initiate an unconfirmed shipment change."""

import argparse
import logging
import time

import httpx
from sqlalchemy import Engine, select

from backend.config import Settings
from backend.database import database
from backend.dispatch import Dispatcher
from backend.ledger import Ledger
from backend.models import Tenant
from backend.privacy import Vault
from backend.tms.client import TmsClient

log = logging.getLogger(__name__)


def recover_once(
    engine: Engine, settings: Settings, transport: httpx.BaseTransport | None = None
) -> int:
    with engine.connect() as connection:
        tenants = connection.scalars(select(Tenant.id)).all()
    vault = Vault(settings)
    failures = 0
    for tenant in tenants:
        try:
            ledger = Ledger(engine, tenant, vault)
            if not ledger.due(limit=1):
                continue
            client = TmsClient(engine, tenant, settings, transport)
            try:
                Dispatcher(ledger, client).recover()
            finally:
                client.close()
        except Exception:
            # One broken binding must not stop recovery for other tenants.
            log.error("tenant_recovery_failed")
            failures += 1
    return failures


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--once", action="store_true")
    args = parser.parse_args()
    settings = Settings()
    engine = database(settings.database_url)
    try:
        while True:
            try:
                failed = recover_once(engine, settings)
            except Exception:
                log.error("recovery_pass_failed")
                failed = 1
            if args.once:
                raise SystemExit(1 if failed else 0)
            time.sleep(2)
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
