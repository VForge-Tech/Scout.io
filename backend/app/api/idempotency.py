"""``Idempotency-Key``: a repeated request gets the first answer instead of a second row.

The key is inserted in the transaction that makes the change and stored with it. A
copy that arrives meanwhile waits for that transaction in the database; if the first
request fails, nothing is kept and the copy runs. See docs/decisions/0006-idempotency.md.
"""

import hashlib
from datetime import datetime, timedelta, timezone

from fastapi import Depends, Header, HTTPException, Request, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sqlalchemy.dialects import postgresql, sqlite
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, get_db_with_org
from app.models import IdempotencyKey, User

KEEP = timedelta(hours=24)


class Replay(Exception):
    """Ends the request with the answer its first copy got."""

    def __init__(self, status_code: int, body: object):
        self.status_code, self.body = status_code, body


def replay_response(_request: Request, exc: Replay) -> JSONResponse:
    return JSONResponse(
        exc.body, status_code=exc.status_code, headers={"Idempotent-Replayed": "true"}
    )


async def _request_hash(request: Request) -> str:
    start = f"{request.method} {request.url.path}\n".encode()
    return hashlib.sha256(start + await request.body()).hexdigest()


class Once:
    """Call ``save`` with the answer before the first commit of the handler."""

    def __init__(
        self,
        request_hash: str = Depends(_request_hash),
        key: str | None = Header(None, alias="Idempotency-Key", min_length=1, max_length=255),
        db: Session = Depends(get_db_with_org),
        user: User = Depends(get_current_user),
    ):
        self._db, self._where = db, None
        if key is None:
            return
        mine = (
            IdempotencyKey.organization_id == user.organization_id,
            IdempotencyKey.key == key,
        )
        now = datetime.now(timezone.utc)
        db.query(IdempotencyKey).filter(*mine, IdempotencyKey.created_at < now - KEEP).delete(
            synchronize_session=False
        )
        insert = {"postgresql": postgresql.insert, "sqlite": sqlite.insert}[
            db.get_bind().dialect.name
        ]
        added = db.execute(
            insert(IdempotencyKey)
            .values(
                organization_id=user.organization_id,
                key=key,
                request_hash=request_hash,
                created_at=now,
            )
            .on_conflict_do_nothing()
        )
        if added.rowcount:
            self._where = mine
            return
        first = db.query(IdempotencyKey).filter(*mine).one()
        if first.request_hash != request_hash:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="This Idempotency-Key was used for a different request",
            )
        raise Replay(first.status_code, first.response)

    def save(self, answer: BaseModel | dict, status_code: int = 200) -> None:
        if self._where is None:
            return
        body = answer.model_dump(mode="json") if isinstance(answer, BaseModel) else answer
        self._db.query(IdempotencyKey).filter(*self._where).update(
            {"status_code": status_code, "response": body}, synchronize_session=False
        )
