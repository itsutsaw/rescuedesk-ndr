import base64
import hashlib
import hmac
from uuid import UUID

from cryptography.fernet import Fernet
from pydantic import SecretStr

from backend.config import Settings


class Vault:
    """Separate reversible storage from opaque equality indexes."""

    def __init__(self, config: Settings):
        key = config.encryption_key.get_secret_value()
        index = config.fingerprint_key.get_secret_value()
        if key == index:
            raise ValueError("Use independent keys for encryption and indexes")
        self.cipher = Fernet(key)
        self._index = base64.urlsafe_b64decode(index)
        if len(self._index) != 32:
            raise ValueError("Expected a 32-byte fingerprint key")

    def digest(self, context: str, value: str) -> str:
        data = (context + "\0" + value).encode()
        return hmac.new(self._index, data, hashlib.sha256).hexdigest()

    def tenant_id(self, key: SecretStr) -> UUID:
        value = key.get_secret_value()
        if not value or not value.isascii() or not all(33 <= ord(c) <= 126 for c in value):
            raise ValueError("Invalid TMS credential")
        return UUID(hex=self.digest("tenant", value)[:32])

    def seal(self, text: str) -> bytes:
        return self.cipher.encrypt(text.encode())

    def open(self, ciphertext: bytes) -> str:
        return self.cipher.decrypt(ciphertext).decode()
