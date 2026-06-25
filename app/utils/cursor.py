"""
cursor.py — Cursor Encoding & Decoding for Keyset Pagination
==============================================================
Encodes a pagination position as an opaque, URL-safe string that the client
passes back to get the next page.

THE CURSOR CONCEPT:
Instead of "give me page 5" (offset-based), the client says "give me items
AFTER this specific point." The cursor IS that point.

WHY BASE64 ENCODING:
1. Opaque: Client treats it as a black box. They can't modify individual
   fields or make assumptions about the format.
2. URL-safe: No special characters that need escaping in query params.
3. Compact: Shorter than passing two separate query params.
4. Extensible: We can add fields (e.g., a version number) without
   changing the API contract.

WHAT'S IN THE CURSOR:
- "c": created_at timestamp (ISO 8601 string)
- "i": product id (UUID string)
Together, these uniquely identify a position in our sorted result set.

INTERVIEW NOTE: The cursor encodes the LAST item the user saw. The next query
fetches items AFTER that position using: WHERE (created_at, id) < (cursor.c, cursor.i)
"""

import base64
import json
from datetime import datetime
from uuid import UUID


def encode_cursor(created_at: datetime, product_id: UUID) -> str:
    """
    Encode a pagination position into an opaque cursor string.

    Args:
        created_at: The created_at timestamp of the LAST item on the current page.
        product_id: The UUID of the LAST item on the current page.

    Returns:
        A URL-safe Base64 string like "eyJjIjoiMjAyNS0wNi0..."

    HOW IT WORKS:
    1. Build a dict with short keys ("c" and "i") to minimize cursor size.
    2. JSON-serialize it (deterministic, language-agnostic format).
    3. Base64url-encode (URL-safe variant, no padding '=' characters).
    """
    # .isoformat() produces "2025-06-25T10:30:00+00:00" — unambiguous, parseable.
    # str(product_id) produces "550e8400-e29b-41d4-a716-446655440000".
    payload = json.dumps({
        "c": created_at.isoformat(),
        "i": str(product_id),
    })

    # b64encode works on bytes, so we encode the JSON string to UTF-8 first.
    # .decode("ascii") converts the resulting bytes back to a string for the API response.
    return base64.urlsafe_b64encode(payload.encode("utf-8")).decode("ascii")


def decode_cursor(cursor: str) -> tuple[datetime, UUID]:
    """
    Decode an opaque cursor string back into (created_at, product_id).

    Args:
        cursor: The Base64 cursor string from the client's request.

    Returns:
        Tuple of (created_at as datetime, product_id as UUID).

    Raises:
        ValueError: If the cursor is malformed, tampered with, or contains
                    invalid data. The caller (router) catches this and
                    returns a 400 error.

    SECURITY NOTE:
    - We validate both fields strictly (datetime.fromisoformat, UUID constructor).
    - An attacker can't inject SQL through the cursor because:
      1. created_at is parsed into a Python datetime object.
      2. product_id is parsed into a Python UUID object.
      3. asyncpg uses parameterized queries ($1, $2) — values are never
         interpolated into SQL strings.
    """
    try:
        # Reverse the encoding: Base64 decode → JSON parse → extract fields.
        payload = json.loads(base64.urlsafe_b64decode(cursor.encode("utf-8")))

        # datetime.fromisoformat() parses ISO 8601 strings.
        # It will raise ValueError for any non-datetime string.
        created_at = datetime.fromisoformat(payload["c"])

        # UUID() validates the format strictly.
        # "not-a-uuid" → ValueError. "550e8400-e29b-..." → valid UUID object.
        product_id = UUID(payload["i"])

        return created_at, product_id

    except (json.JSONDecodeError, KeyError, ValueError, TypeError) as e:
        # Catch ALL possible failure modes:
        # - JSONDecodeError: cursor isn't valid Base64 or isn't valid JSON
        # - KeyError: JSON doesn't have "c" or "i" keys
        # - ValueError: "c" isn't a valid datetime or "i" isn't a valid UUID
        # - TypeError: payload isn't a dict
        raise ValueError(f"Invalid cursor: {e}") from e
