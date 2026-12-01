# 6. API keys: random tokens with a lookup prefix, stored as SHA-256

- Status: accepted
- Code: `src/beacon/keys.py`, `src/beacon/auth.py`, `src/beacon/api/deps.py`

## Context

Two kinds of credentials: a **write** key that is public by design (it sits in every
page's HTML next to the tracker), and a **read** key that must stay secret because it
unlocks a site's stats and raw export.

## Decision

* A key is `bcn_w_` or `bcn_r_` plus `secrets.token_urlsafe(32)` (256 random bits). The
  kind prefix makes keys recognisable to secret scanners and stops a read key from working
  as a write key, or the other way round.
* The first 12 characters of the secret form a **lookup prefix**, stored in plaintext with
  a unique index. Verification is one indexed lookup plus one hash comparison.
* Only **SHA-256** of the key is stored, compared with `hmac.compare_digest`.
* Keys are shown once, by the CLI, at creation.
* Read keys use `Authorization: Bearer`. Write keys go in the body or `?key=`, because
  `navigator.sendBeacon` cannot set headers.
* A valid read key for a *different* site gets **404, not 403**, the same response as a
  site that does not exist, so keys cannot be used to discover site ids.
* Lookups are cached in-process (TTL 60 s, LRU-bounded). The secret is still verified on
  every request; only the database round trip is skipped.

## Why a fast hash is right here

bcrypt, scrypt and argon2 are deliberately slow so that guessing a *low-entropy password*
from a leaked hash is expensive. A 256-bit random key cannot be guessed whatever the hash
speed, so a slow hash would add tens of milliseconds to every request (and a cheap way to
burn our CPU) without making anything safer. SHA-256 is the right tool when the secret
itself has enough entropy.

## Alternatives

* **JWTs:** stateless, but cannot be revoked before expiry without a deny list, which
  brings back the lookup we avoided.
* **Hash-only lookup (no prefix):** hashing the presented key and looking up the hash
  also works; the prefix additionally lets an operator recognise and revoke a key from
  logs or a leak report without having the full secret.

## Consequences

* **Revocation takes effect within one cache TTL** (60 s by default, configurable down to
  0). This is tested and documented (`test_revocation_takes_up_to_one_cache_ttl_to_apply`).
* The write key's Origin check (ADR 7) is abuse mitigation, not authentication: anyone can
  copy a public write key into curl.
