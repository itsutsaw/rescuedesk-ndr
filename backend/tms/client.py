"""HTTPX boundary. Reads can retry here. Only the ledger may replay a write."""

import random
import time
from collections.abc import Callable, Iterator
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from urllib.parse import quote
from uuid import UUID

import httpx
from pydantic import SecretStr, ValidationError
from sqlalchemy import Engine

from backend.config import Settings, protect_logs
from backend.database import credential
from backend.privacy import Vault
from backend.tms.quota import Quota
from backend.tms.schemas import Event, MutationResult, Page, Pincode, Remote, ShipmentView

ORIGIN = "https://d2fx6o52qv8n2b.cloudfront.net"
MAX_ATTEMPTS = 3


class TmsError(Exception):
    """Only internal error categories may cross the HTTP boundary."""

    def __init__(self, code: str, transient: bool = False):
        super().__init__(code)
        self.code = code
        self.transient = transient


def jitter(attempt: int) -> float:
    return random.uniform(0, 0.25 * 2 ** (attempt - 1))


def retry_after(value: str | None) -> float:
    if value and value.isascii() and value.isdigit() and len(value) <= 9:
        return float(value)
    if value:
        try:
            return max(0, (parsedate_to_datetime(value) - datetime.now(UTC)).total_seconds())
        except (ValueError, TypeError, OverflowError):
            pass
    return 60.0


def shipment_path(awb: str) -> str:
    if not awb or awb in {".", ".."}:
        raise TmsError("invalid_awb")
    return "/v1/shipments/" + quote(awb, safe="")


class TmsClient:
    def __init__(
        self,
        engine: Engine,
        tenant: UUID,
        settings: Settings,
        transport: httpx.BaseTransport | None = None,
    ):
        protect_logs()
        self.tenant = tenant
        self.key: SecretStr = credential(engine, Vault(settings), tenant)
        self.quota = Quota(engine, tenant)
        self.http = httpx.Client(
            base_url=ORIGIN,
            transport=transport,
            follow_redirects=False,
            timeout=httpx.Timeout(settings.tms_timeout_seconds, connect=3, pool=3),
        )

    def close(self) -> None:
        self.http.close()

    def _send[T: Remote](
        self,
        method: str,
        path: str,
        schema: type[T],
        *,
        params=None,
        body: bytes | None = None,
        key: UUID | None = None,
    ) -> T:
        if not path.startswith("/v1/"):
            raise TmsError("invalid_target")
        headers = {"Authorization": "Bearer " + self.key.get_secret_value()}
        if key:
            headers.update({"Idempotency-Key": str(key), "Content-Type": "application/json"})
        try:
            response = self.http.request(method, path, headers=headers, params=params, content=body)
        except httpx.RequestError:
            raise TmsError("network", transient=True) from None
        status = response.status_code
        if status == 429:
            self.quota.pause(retry_after(response.headers.get("Retry-After")))
        if status != 200:
            raise TmsError(f"http_{status}", transient=status in {408, 429} or status >= 500)
        try:
            return schema.model_validate_json(response.content)
        except ValidationError:
            raise TmsError("invalid_response") from None

    def _read[T: Remote](self, path: str, schema: type[T], params=None, *, budget: float = 20) -> T:
        deadline = time.monotonic() + budget
        for attempt in range(1, MAX_ATTEMPTS + 1):
            if not self.quota.acquire(deadline):
                raise TmsError("quota_deferred", transient=True)
            try:
                return self._send("GET", path, schema, params=params)
            except TmsError as error:
                if not error.transient or attempt == MAX_ATTEMPTS:
                    raise
                time.sleep(jitter(attempt))
        raise AssertionError("unreachable")

    def pages(self, status: str = "open") -> Iterator[Page]:
        if status not in {"open", "closed"}:
            raise ValueError("Unknown feed status")
        page = 1
        while True:
            # A 2,000-row feed crosses the first 30-call window even on an idle key.
            result = self._read(
                "/v1/ndr", Page, {"status": status, "page": page, "per_page": 50}, budget=75
            )
            if result.page != page or (result.next_page is not None and result.next_page <= page):
                raise TmsError("invalid_pagination")
            yield result
            if result.next_page is None:
                break
            page = result.next_page

    def lookup(self, awb: str) -> Event:
        page = self._read("/v1/ndr", Page, {"awb": awb})
        if not page.data:
            raise TmsError("missing_ndr")
        if page.total != 1 or len(page.data) != 1 or page.data[0].awb != awb:
            raise TmsError("ambiguous_ndr")
        return page.data[0]

    def shipment(self, awb: str) -> ShipmentView:
        result = self._read(shipment_path(awb), ShipmentView)
        if result.awb != awb:
            raise TmsError("wrong_shipment")
        return result

    def pincode(self, pin: str) -> Pincode:
        if len(pin) != 6 or not pin.isascii() or not pin.isdigit():
            raise TmsError("invalid_pin")
        result = self._read("/v1/pincodes/" + pin, Pincode)
        if result.pincode != pin:
            raise TmsError("wrong_pin")
        return result

    def write_once(
        self, path: str, body: bytes, key: UUID, mark_dispatched: Callable[[], None]
    ) -> MutationResult:
        """Acquire quota first, then durably fence the lease immediately before I/O."""
        if not self.quota.acquire(time.monotonic() + 10):
            raise TmsError("quota_deferred", transient=True)
        mark_dispatched()
        return self._send("POST", path, MutationResult, body=body, key=key)
