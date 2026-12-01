# 7. Ingest protocol: text/plain bodies, partial acceptance, 200 OK

- Status: accepted
- Code: `src/beacon/api/ingest.py`, `src/beacon/ingest/`

## Decisions

### Accept `text/plain` (and `application/json`)

A cross-origin `fetch` with `Content-Type: application/json` triggers a CORS preflight
(`OPTIONS`) before every POST: one extra round trip per pageview. `text/plain` is a
CORS-safelisted content type, so the browser sends the POST directly. The body is still
JSON. `navigator.sendBeacon` with a string body also sends `text/plain`.

### Partial acceptance

A batch may contain up to 500 events and each is validated on its own. Valid events are
stored, and invalid ones are returned as `rejected: [{index, reason}]`. Rejecting the
whole batch because one event had a bad URL would make clients drop good data or retry a
batch that can never succeed.

### 200 OK, not 202 Accepted

202 means "accepted for processing, which may not have happened yet". Beacon commits the
events in the request's own transaction before responding, so the response reports what
*did* happen (`accepted`, `duplicates`, `rejected`). A queue in front of the database
would make 202 the honest code; we have no queue.

### Limits, enforced before work is done

* Body ≤ 256 KB, checked against Content-Length **and** while reading the stream
  (Content-Length can be absent with chunked encoding, or simply wrong). Tested both ways.
* 1–500 events, `name` matching `^[a-z0-9_.-]{1,64}$`, URLs ≤ 4096 characters, stored
  paths ≤ 2048, UTM values ≤ 256, user agents truncated to 512.
* `ts` within `[now − 72 h, now + 5 min]`: the past limit is the ingest window (see the
  invariants), and the future slack absorbs client clock skew.

### Origin check and CORS

The write key is public, so a browser request's `Origin` must be in the site's
`allowed_origins` (403 otherwise). Requests without `Origin` (servers, curl) are allowed:
the check is abuse mitigation against other websites, not authentication. CORS on
`/v1/events` is open (`*`) because the per-site rule can only be applied after the key is
known. The read API's CORS allows only configured origins.

### Bots

Requests whose User-Agent the parser identifies as a crawler (uap-core's "Spider"),
headless browsers and empty user agents are dropped before storage and counted in
`beacon_ingest_events_total{outcome="bot"}` and in the response's `dropped_bots`.

## Consequences

* Clients must read the response to learn about rejected events. The tracker does not
  (fire and forget). Server-side senders should.
* Rate limiting belongs at the edge proxy (per-IP limits need the real client IP and
  must run before TLS-terminated requests reach Python). Out of scope here.
