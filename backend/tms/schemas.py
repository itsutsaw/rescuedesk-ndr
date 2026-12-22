"""Observed response fields used by RescueDesk. Unused customer data is discarded."""

from datetime import date as CalendarDate
from typing import Annotated, ClassVar, Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

Slot = Literal["morning", "afternoon", "evening"]
Nonempty = Annotated[str, Field(min_length=1)]
Pin = Annotated[str, Field(pattern=r"^[0-9]{6}$")]


class Remote(BaseModel):
    model_config = ConfigDict(strict=True, hide_input_in_errors=True)

    def __repr_args__(self):
        return []  # no upstream content in debug representations


class Customer(Remote):
    preferred_language: str | None


class Event(Remote):
    ndr_id: Nonempty
    awb: Nonempty
    brand: str
    reason_code: str
    attempt_no: int
    attempted_at: AwareDatetime
    customer: Customer
    status: Literal["open", "closed"] | None = None


class Page(Remote):
    data: list[Event]
    page: int = Field(ge=1)
    per_page: int = Field(ge=1)
    total: int = Field(ge=0)
    next_page: int | None = Field(ge=1)


class Pincode(Remote):
    pincode: str
    valid: bool
    serviceable: bool


class Entry(Remote):
    at: str
    event: str
    detail: str


class Address(Remote):
    line1: str
    landmark: str | None = None
    city: str
    pincode: str


class Attempt(Remote):
    date: CalendarDate
    slot: Slot


class State(Remote):
    awb: str
    status: str
    next_attempt: Attempt | None
    address: Address
    payment_mode: str
    opted_out: bool


class ShipmentView(State):
    timeline: list[Entry]


class MutationResult(State):
    payment_link: str | None


class Change(Remote):
    model_config = ConfigDict(extra="forbid", frozen=True)
    kind: ClassVar[str]
    event: ClassVar[str]


class Reattempt(Change):
    kind = "reattempt"
    event = "REATTEMPT_SCHEDULED"
    date: CalendarDate
    slot: Slot
    note: Literal["Customer confirmed"] = "Customer confirmed"


class CorrectAddress(Change):
    kind = "address"
    event = "ADDRESS_UPDATED"
    line1: Nonempty
    landmark: Nonempty
    city: Nonempty
    pincode: Pin


class Prepaid(Change):
    kind = "payment-mode"
    event = "PAYMENT_LINK_SENT"
    mode: Literal["prepaid"] = "prepaid"


class Return(Change):
    kind = "rto"
    event = "RTO_CONFIRMED"
    reason: Literal["Customer declined delivery", "Customer did not order"]


class OptOut(Change):
    kind = "opt-out"
    event = "CUSTOMER_OPTED_OUT"


Operation = Reattempt | CorrectAddress | Prepaid | Return | OptOut


def parse_operation(kind: str, body: str) -> Operation:
    # The opt-out body is empty. Never infer the operation from defaults on another model.
    models = {cls.kind: cls for cls in (Reattempt, CorrectAddress, Prepaid, Return, OptOut)}
    return models[kind].model_validate_json(body)
