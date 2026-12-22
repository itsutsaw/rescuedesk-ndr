"""Configuration and safe diagnostics shared by the API and recovery process."""

import logging
from typing import Annotated

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", hide_input_in_errors=True)
    database_url: SecretStr
    encryption_key: SecretStr
    fingerprint_key: SecretStr
    enable_eval_api: bool = False
    tms_timeout_seconds: Annotated[float, Field(gt=0, le=10)] = 5


def protect_logs() -> None:
    # Request paths contain AWBs and conversation tokens. Never emit transport traces.
    for name in ("uvicorn.access", "httpx", "httpcore", "sqlalchemy.engine", "sqlalchemy.pool"):
        logger = logging.getLogger(name)
        logger.handlers = [logging.NullHandler()]
        logger.propagate = False
