"""What is stored about one customer of an organization: hand it over, or delete it.

The customer is the ``customer_id`` the widget was started with. It is sent in the
body, because it may be an email address and addresses of requests are logged.
"""

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.api.deps import get_db_with_org, require_sign_in
from app.core.memory.optimization_memory import OptimizationMemory
from app.core.memory.session_memory import SessionMemory
from app.db.session import allow_slow_statements
from app.models import AnalyticsEvent, AuditLog, ChatSession, Message, User
from app.schemas.customer import (
    CustomerDeleted,
    CustomerExport,
    CustomerRequest,
    ExportedConversation,
    ExportedMessage,
)

router = APIRouter(prefix="/organizations/me/customers", tags=["customers"])


def _conversations(db: Session, user: User, customer_id: str):
    return db.query(ChatSession).filter(
        ChatSession.organization_id == user.organization_id,
        ChatSession.customer_id == customer_id,
    )


def _log(db: Session, user: User, action: str, conversations: int) -> None:
    # Not whose: the entry outlives what was deleted.
    db.add(
        AuditLog(
            user_id=user.id,
            organization_id=user.organization_id,
            action=action,
            details={"conversations": conversations},
        )
    )


@router.post("/export", response_model=CustomerExport)
def export_customer(
    payload: CustomerRequest,
    db: Session = Depends(get_db_with_org),
    user: User = Depends(require_sign_in),
):
    """Every conversation of the customer, oldest first. An unknown id gives none."""
    allow_slow_statements(db)
    sessions = (
        _conversations(db, user, payload.customer_id).order_by(ChatSession.started_at).all()
    )
    written: dict = {s.id: [] for s in sessions}
    for message in (
        db.query(Message)
        .filter(Message.session_id.in_(_conversations(db, user, payload.customer_id)
                                       .with_entities(ChatSession.id)))
        .order_by(Message.created_at, Message.id)
    ):
        if message.session_id in written:  # not one that started in between
            written[message.session_id].append(
                ExportedMessage(
                    role=message.role,
                    content=message.content,
                    created_at=message.created_at,
                    attachments=message.attachments or [],
                    metadata=message.metadata_ or {},
                )
            )
    export = CustomerExport(
        customer_id=payload.customer_id,
        conversations=[
            ExportedConversation(
                id=s.id,
                chatbot_id=s.chatbot_id,
                started_at=s.started_at,
                ended_at=s.ended_at,
                metadata=s.metadata_ or {},
                messages=written[s.id],
            )
            for s in sessions
        ],
    )
    _log(db, user, "customer_exported", len(sessions))
    db.commit()
    return export


@router.post("/delete", response_model=CustomerDeleted)
def delete_customer(
    payload: CustomerRequest,
    db: Session = Depends(get_db_with_org),
    user: User = Depends(require_sign_in),
):
    """Delete the customer's conversations for good. There is no undo."""
    allow_slow_statements(db)
    # The lock keeps a message from being added to a conversation that goes away.
    ids = [
        row.id
        for row in _conversations(db, user, payload.customer_id)
        .with_entities(ChatSession.id)
        .with_for_update()
    ]
    messages = 0
    for start in range(0, len(ids), 500):
        some = ids[start : start + 500]
        messages += (
            db.query(Message)
            .filter(Message.session_id.in_(some))
            .delete(synchronize_session=False)
        )
        db.query(AnalyticsEvent).filter(
            AnalyticsEvent.organization_id == user.organization_id,
            AnalyticsEvent.entity_id.in_(some),
        ).delete(synchronize_session=False)
        db.query(ChatSession).filter(ChatSession.id.in_(some)).delete(synchronize_session=False)
    _log(db, user, "customer_deleted", len(ids))
    organization_id = str(user.organization_id)
    db.commit()
    SessionMemory().purge_org([str(i) for i in ids])
    # Cached answers may repeat what the customer wrote.
    OptimizationMemory().invalidate_org_cache(organization_id)
    return CustomerDeleted(conversations=len(ids), messages=messages)
