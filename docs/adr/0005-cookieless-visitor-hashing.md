# 5. Count visitors with a daily-salted HMAC, never storing IP addresses

- Status: accepted
- Code: `src/beacon/privacy.py`, `src/beacon/ingest/http.py` (`client_ip`)

## Context

Unique visitors are the most asked-for metric, and the usual way to count them is a
cookie or a stored IP address. Both identify people across time and need consent banners
in many jurisdictions. Beacon should count daily unique visitors without being able to
recognise anyone tomorrow.

## Decision

```
visitor_id = first 8 bytes of HMAC-SHA256(
    key     = salt for the event's UTC day (32 random bytes),
    message = site_id (16 B) | IP as IPv6 (16 B) | user agent
)  -> stored as a signed bigint
```

* The IP is read from the socket, and from `X-Forwarded-For` **only** when the direct
  peer is a configured trusted proxy (walking the header right to left). Otherwise any
  client could claim any IP and inflate visitor counts.
* The user agent comes from the request header, never from the body.
* Salts are random per UTC day, created race-safely
  (`INSERT … ON CONFLICT DO NOTHING` then `SELECT`, so every replica uses the one salt
  that won) and cached in-process.
* A salt is deleted as soon as no event for its day can still be accepted: when
  `day < (now - ingest_window).date()`. After that, no one, including the operator with
  full database access, can recompute or link those ids.
* The IP is never stored, never logged (uvicorn's access log is disabled for this reason)
  and is only an input to the HMAC in memory.

## Alternatives

* **Plain SHA-256 of IP + UA:** IPv4 space is small enough to brute-force; a secret,
  rotating key (HMAC) is what makes the hash irreversible.
* **One long-lived salt:** would allow linking visits across days, which is exactly the
  tracking we are avoiding.
* **Cookies / localStorage IDs:** accurate multi-day uniques, but they are tracking and
  require consent.

## Consequences

* **Visitors over a multi-day range are the sum of daily unique visitors.** The same
  person on Monday and Tuesday counts twice. This is documented in the API and the README.
* People behind the same NAT with the same browser build count as one visitor;
  one person switching networks counts twice. Daily uniques are an estimate.
* `site_id` is in the message, so one person has unrelated ids on different sites.
* A 64-bit id makes collisions negligible at daily-per-site cardinalities (birthday bound
  of about 4 billion visitors per site per day).
