# Security

## Reporting

Please report vulnerabilities privately through GitHub's "Report a vulnerability" (security
advisories) on this repository rather than in a public issue.

## Design notes for operators

* **Write keys are public.** They are embedded in every tracked page. The Origin allowlist
  stops other websites from casually reusing one from a browser, but anyone can send events
  with curl. Treat write keys as identifiers, and use rate limiting at your edge proxy.
* **Read keys are secrets.** They unlock a site's stats and raw event export. Only a
  SHA-256 hash is stored; a lost key cannot be recovered, only revoked
  (`beacon key revoke <prefix>`). Revocation takes effect within the key cache TTL
  (`BEACON_API_KEY_CACHE_TTL`, 60 s by default).
* **No IP addresses are stored or logged.** The IP is only an input to a daily-salted
  HMAC, and salts are deleted after their day leaves the ingest window. Uvicorn's access
  log is disabled because it contains client IPs; Beacon's own access log omits the IP and
  the query string (which may hold `?key=`).
* **`X-Forwarded-For` is ignored** unless the direct peer is in `BEACON_TRUSTED_PROXIES`.
  Only list your own reverse proxies.
* **`/metrics` is unauthenticated.** It exposes request counts and latencies by route.
  Restrict it at the proxy if that matters to you.
* **There is no admin HTTP API.** Sites and keys are managed with the CLI, which needs
  database credentials anyway.
* **Compose defaults are for local use** (`beacon`/`beacon` database credentials, ports
  bound to localhost for the database). Override `POSTGRES_PASSWORD` and put TLS in front
  of the API before exposing it.
* Dependencies are pinned in `uv.lock`, audited with pip-audit in CI, and updated through
  Dependabot.
