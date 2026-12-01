"""Opaque cursors for keyset pagination of the raw event export.

The cursor holds the (ts, event_id) of the last event returned; the next page is "rows
after this key", which stays fast at any depth and never skips or repeats rows when new
events arrive (unlike OFFSET). It is base64url JSON: opaque to clients, but not secret,
because it can only point inside data the caller is already allowed to read.
"""

import base64
import json
import uuid
from datetime import datetime


def encode_cursor(ts: datetime, event_id: uuid.UUID) -> str:
    raw = json.dumps({"ts": ts.isoformat(), "id": str(event_id)}, separators=(",", ":"))
    return base64.urlsafe_b64encode(raw.encode()).decode().rstrip("=")


def decode_cursor(cursor: str) -> tuple[datetime, uuid.UUID]:
    """Raises ValueError for anything that is not a cursor this module produced."""
    try:
        padded = cursor + "=" * (-len(cursor) % 4)
        data = json.loads(base64.urlsafe_b64decode(padded.encode()))
        ts = datetime.fromisoformat(data["ts"])
        event_id = uuid.UUID(data["id"])
    except (ValueError, KeyError, TypeError) as exc:
        raise ValueError("invalid cursor") from exc
    if ts.tzinfo is None:
        raise ValueError("invalid cursor")
    return ts, event_id
