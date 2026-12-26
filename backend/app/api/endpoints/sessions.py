from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, get_db_with_org
from app.api.pagination import Page
from app.models import ChatSession, Message, User
from app.schemas.session import MessageRead

router = APIRouter(prefix="/organizations/me/sessions", tags=["sessions"])


@router.get("")
def list_sessions(
    page: Page = Depends(),
    db: Session = Depends(get_db_with_org),
    user: User = Depends(get_current_user),
):
    """Conversations, newest first."""
    sessions = page.of(
        db.query(ChatSession).filter(ChatSession.organization_id == user.organization_id),
        ChatSession.started_at,
        ChatSession.id,
        newest_first=True,
    )
    counts = dict(
        db.query(Message.session_id, func.count(Message.id))
        .filter(Message.session_id.in_([s.id for s in sessions]))
        .group_by(Message.session_id)
        .all()
    )
    return [
        {
            "id": str(s.id),
            "chatbot_id": str(s.chatbot_id),
            "customer_id": s.customer_id,
            "message_count": counts.get(s.id, 0),
            "started_at": s.started_at.isoformat() if s.started_at else None,
            "ended_at": s.ended_at.isoformat() if s.ended_at else None,
        }
        for s in sessions
    ]


@router.get("/{session_id}/messages", response_model=list[MessageRead])
def list_session_messages(
    session_id: UUID,
    page: Page = Depends(),
    db: Session = Depends(get_db_with_org),
    user: User = Depends(get_current_user),
):
    """The messages of one conversation, oldest first."""
    known = (
        db.query(ChatSession.id)
        .filter(ChatSession.id == session_id, ChatSession.organization_id == user.organization_id)
        .first()
    )
    if known is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Session not found")
    return page.of(
        db.query(Message).filter(Message.session_id == session_id), Message.created_at, Message.id
    )
