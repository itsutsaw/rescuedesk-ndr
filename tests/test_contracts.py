import asyncio
import logging

import httpx
import pytest
from cryptography.fernet import Fernet
from pydantic import SecretStr, ValidationError

from backend.config import Settings
from backend.contracts import StartRequest, StartResponse, TurnRequest, TurnResponse
from backend.main import create_app

START = "/api/eval/conversations"
TURN = START + "/{id}/messages"


def api(enabled):
    app = create_app(
        Settings(
            database_url=SecretStr("unused"),
            encryption_key=SecretStr(Fernet.generate_key().decode()),
            fingerprint_key=SecretStr(Fernet.generate_key().decode()),
            enable_eval_api=enabled,
        )
    )

    async def request(method, path, **kwargs):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            return await client.request(method, path, **kwargs)

    return lambda method, path, **kwargs: asyncio.run(request(method, path, **kwargs))


def test_health_and_disabled_contracts():
    client = api(False)
    assert client("GET", "/health").json() == {"status": "ok"}
    assert client("POST", START).status_code == 404
    assert client("POST", TURN.format(id="demo")).status_code == 404


def test_openapi_routes_and_models():
    client = api(True)
    doc = client("GET", "/openapi.json").json()
    for path, request, response in [
        (START, "StartRequest", "StartResponse"),
        (TURN, "TurnRequest", "TurnResponse"),
    ]:
        op = doc["paths"][path]["post"]
        assert op["requestBody"]["content"]["application/json"]["schema"]["$ref"].endswith(
            "/" + request
        )
        assert op["responses"]["200"]["content"]["application/json"]["schema"]["$ref"].endswith(
            "/" + response
        )
        assert [p["name"] for p in op.get("parameters", [])] == ([] if path == START else ["id"])
    for model, fields in {
        "StartRequest": {"awb", "tms_api_key"},
        "TurnRequest": {"text"},
        "StartResponse": {"conversation_id", "messages"},
        "TurnResponse": {"messages"},
        "Message": {"text"},
    }.items():
        definition = doc["components"]["schemas"][model]
        assert set(definition["properties"]) == set(definition["required"]) == fields
    assert client("POST", START, json={"awb": "test", "tms_api_key": "demo"}).status_code == 501
    assert client("POST", TURN.format(id="demo"), json={"text": "hi"}).status_code == 501


def test_exact_success_envelopes():
    messages = [{"text": "வணக்கம்"}, {"text": "नमस्ते"}]
    assert StartResponse(conversation_id="demo", messages=messages).model_dump() == {
        "conversation_id": "demo",
        "messages": messages,
    }
    assert TurnResponse(messages=messages).model_dump() == {"messages": messages}
    assert TurnResponse(messages=[]).model_dump() == {"messages": []}
    with pytest.raises(ValidationError):
        TurnRequest.model_validate({"text": "yes", "awb": "extra"})


def test_secret_and_validation_errors_are_masked(caplog):
    caplog.set_level(logging.DEBUG)
    client = api(True)
    secret = "sensitive-test-value"
    assert secret not in repr(StartRequest(awb=secret, tms_api_key=secret))
    for path, body in [
        (START, {"tms_api_key": secret}),
        (TURN.format(id=secret), {"text": [secret]}),
    ]:
        result = client("POST", path, json=body)
        assert result.status_code == 422
        assert secret not in result.text + caplog.text
