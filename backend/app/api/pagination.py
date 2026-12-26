"""Keyset pagination for lists.

The body stays a plain array. When more rows follow, the ``X-Next-Cursor`` header
holds the value to pass as ``cursor`` for the next page.
"""

import base64
import binascii
from datetime import datetime
from uuid import UUID

from fastapi import HTTPException, Query, Response, status
from sqlalchemy import tuple_

NEXT_CURSOR = "X-Next-Cursor"
MAX_PAGE = 200


def _encode(when: datetime, row_id: UUID) -> str:
    return base64.urlsafe_b64encode(f"{when.isoformat()}|{row_id}".encode()).decode()


def _decode(cursor: str) -> tuple[datetime, UUID]:
    try:
        when, _, row_id = base64.urlsafe_b64decode(cursor.encode()).decode().partition("|")
        return datetime.fromisoformat(when), UUID(row_id)
    except (ValueError, binascii.Error) as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail="Invalid cursor"
        ) from exc


class Page:
    """Dependency: reads ``limit`` and ``cursor``, and sets the header for the next page."""

    def __init__(
        self,
        response: Response,
        limit: int = Query(100, ge=1, le=MAX_PAGE),
        cursor: str | None = Query(None, max_length=200),
    ):
        self.response = response
        self.limit = limit
        self.after = _decode(cursor) if cursor else None

    def of(self, query, when, row_id, newest_first: bool = False) -> list:
        """One page of ``query``, ordered by the ``when`` column and then the id."""
        if self.after:
            position, after = tuple_(when, row_id), tuple_(*self.after)
            query = query.filter(position < after if newest_first else position > after)
        order = (when.desc(), row_id.desc()) if newest_first else (when, row_id)
        rows = query.order_by(*order).limit(self.limit + 1).all()
        if len(rows) > self.limit:
            rows = rows[: self.limit]
            last = rows[-1]
            self.response.headers[NEXT_CURSOR] = _encode(
                getattr(last, when.key), getattr(last, row_id.key)
            )
        return rows
