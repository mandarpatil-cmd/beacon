"""API key format, generation and verification (pure functions, no I/O).

A key looks like `bcn_w_<43 url-safe chars>` (write) or `bcn_r_…` (read):

* The secret is `secrets.token_urlsafe(32)`: 256 random bits.
* The first 12 secret characters (72 bits) form the lookup **prefix**, stored in plaintext
  with a unique index, so verifying a key is one indexed lookup and not a scan.
* Only the SHA-256 of the full key is stored, and comparison uses `hmac.compare_digest`.

Why SHA-256 and not bcrypt/argon2: slow hashes exist to make *guessing* low-entropy
passwords expensive. A 256-bit random key cannot be guessed, so a slow hash would only
add milliseconds to every request (and be a DoS lever) without adding security.
"""

import hashlib
import hmac
import re
import secrets
from dataclasses import dataclass
from enum import StrEnum


class KeyKind(StrEnum):
    WRITE = "write"
    READ = "read"


_KIND_CODES = {KeyKind.WRITE: "w", KeyKind.READ: "r"}
_KEY_RE = re.compile(r"^bcn_(?P<code>[wr])_(?P<secret>[A-Za-z0-9_-]{43})$")
LOOKUP_CHARS = 12


@dataclass(frozen=True, slots=True)
class GeneratedKey:
    plaintext: str
    """Shown to the user exactly once and never stored."""
    prefix: str
    key_hash: bytes


@dataclass(frozen=True, slots=True)
class ParsedKey:
    kind: KeyKind
    prefix: str


def hash_key(plaintext: str) -> bytes:
    return hashlib.sha256(plaintext.encode()).digest()


def generate_key(kind: KeyKind) -> GeneratedKey:
    plaintext = f"bcn_{_KIND_CODES[kind]}_{secrets.token_urlsafe(32)}"
    parsed = parse_key(plaintext)
    assert parsed is not None  # noqa: S101 - token_urlsafe(32) always yields 43 chars
    return GeneratedKey(plaintext=plaintext, prefix=parsed.prefix, key_hash=hash_key(plaintext))


def parse_key(candidate: str) -> ParsedKey | None:
    """Return the kind and lookup prefix, or None if this cannot be a Beacon key."""
    match = _KEY_RE.match(candidate)
    if match is None:
        return None
    kind = KeyKind.WRITE if match["code"] == "w" else KeyKind.READ
    return ParsedKey(kind=kind, prefix=candidate[: len("bcn_w_") + LOOKUP_CHARS])


def verify_key(plaintext: str, stored_hash: bytes) -> bool:
    return hmac.compare_digest(hash_key(plaintext), stored_hash)
