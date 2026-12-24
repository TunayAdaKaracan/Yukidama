"""Secrets that have to be kept in the database (ntfy topics, browsers' push addresses, the server's push key), encrypted with a key made from SECRET_KEY. A copy of the
database alone, like a backup, doesn't give them away. With a different SECRET_KEY they can't be read any more."""
import base64
import hashlib
import hmac
import json

from cryptography.fernet import Fernet, InvalidToken

from .config import KNOWN_SECRET_KEYS, get_settings


class CantOpen(Exception):
    """Sealed with another SECRET_KEY, or damaged."""


def ready() -> bool:
    """Not with a SECRET_KEY everybody knows."""
    return get_settings().secret_key not in KNOWN_SECRET_KEYS


def _box() -> Fernet:
    return Fernet(base64.urlsafe_b64encode(hmac.new(get_settings().secret_key.encode(), b"yukidama: secrets in the database", hashlib.sha256).digest()))


def seal(secrets: dict) -> str:
    return _box().encrypt(json.dumps(secrets).encode()).decode()


def unseal(sealed: str) -> dict:
    try:
        return json.loads(_box().decrypt(sealed.encode()))
    except (InvalidToken, ValueError):
        raise CantOpen
