from collections.abc import Iterator
from contextlib import contextmanager
from uuid import UUID

from pydantic import SecretStr
from sqlalchemy import Engine, create_engine, event, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from backend.config import protect_logs
from backend.models import Credential, Tenant
from backend.privacy import Vault


def database(url: SecretStr) -> Engine:
    protect_logs()
    engine = create_engine(url.get_secret_value(), hide_parameters=True, pool_pre_ping=True)
    if engine.dialect.name != "postgresql":
        raise ValueError("PostgreSQL required")

    @event.listens_for(engine, "connect")
    def enforce_rls(connection, _record):
        # FORCE ROW LEVEL SECURITY still has no effect on privileged roles.
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT rolsuper OR rolbypassrls FROM pg_roles WHERE rolname=current_user"
            )
            privileged = cursor.fetchone()[0]
        connection.rollback()
        if privileged:
            raise RuntimeError("Use a non-superuser role without BYPASSRLS")

    return engine


@contextmanager
def transaction(engine: Engine, tenant: UUID) -> Iterator[Session]:
    with Session(engine, expire_on_commit=False) as session, session.begin():
        # true makes this setting transaction-local, including for pooled connections.
        session.execute(select(func.set_config("rescuedesk.tenant", str(tenant), True)))
        yield session


def bind(engine: Engine, vault: Vault, key: SecretStr) -> UUID:
    tenant = vault.tenant_id(key)
    with transaction(engine, tenant) as db:
        db.execute(insert(Tenant).values(id=tenant).on_conflict_do_nothing())
        db.execute(
            insert(Credential)
            .values(tenant_id=tenant, encrypted_key=vault.seal(key.get_secret_value()))
            .on_conflict_do_nothing()
        )
    return tenant


def credential(engine: Engine, vault: Vault, tenant: UUID) -> SecretStr:
    with transaction(engine, tenant) as db:
        row = db.get_one(Credential, tenant)
        key = SecretStr(vault.open(row.encrypted_key))
        if vault.tenant_id(key) != tenant:
            raise ValueError("Credential binding mismatch")
        return key
