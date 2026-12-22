"""Each run creates and removes only its own random schema in a dedicated test DB."""

from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from cryptography.fernet import Fernet
from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy import make_url, text

from backend.config import Settings
from backend.database import database


class TestDatabase(BaseSettings):
    __test__ = False
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", hide_input_in_errors=True)
    test_database_url: SecretStr


@pytest.fixture
def settings():
    url = TestDatabase().test_database_url
    parsed = make_url(url.get_secret_value())
    if not parsed.database or not parsed.database.endswith("_test"):
        pytest.fail("Use a separate PostgreSQL database ending in _test")
    admin = database(url)
    schema = "test_" + uuid4().hex
    scoped = parsed.update_query_dict({"options": f"-csearch_path={schema}"})
    config = Settings(
        database_url=SecretStr(scoped.render_as_string(hide_password=False)),
        encryption_key=SecretStr(Fernet.generate_key().decode()),
        fingerprint_key=SecretStr(Fernet.generate_key().decode()),
    )
    with admin.begin() as conn:
        conn.execute(text(f"CREATE SCHEMA {schema}"))
    try:
        migrated = database(config.database_url)
        with migrated.begin() as conn:
            cfg = Config("alembic.ini")
            cfg.attributes["connection"] = conn
            command.upgrade(cfg, "head")
        migrated.dispose()
        yield config
    finally:
        with admin.begin() as conn:
            conn.execute(text(f"DROP SCHEMA {schema} CASCADE"))
        admin.dispose()


@pytest.fixture
def engine(settings):
    db = database(settings.database_url)
    yield db
    db.dispose()
