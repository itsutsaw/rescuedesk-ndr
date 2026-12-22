"""The two public grading contracts. No application behavior in Phase 1."""

from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, SecretStr

START = "/api/eval/conversations"
TURN = "/api/eval/conversations/{id}/messages"
Text = Annotated[str, Field(min_length=1, repr=False)]


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)


class StartRequest(Contract):
    awb: Text
    tms_api_key: SecretStr = Field(min_length=1)


class TurnRequest(Contract):
    text: Text


class Message(Contract):
    text: Text


class TurnResponse(Contract):
    messages: list[Message]


class StartResponse(TurnResponse):
    conversation_id: Text
