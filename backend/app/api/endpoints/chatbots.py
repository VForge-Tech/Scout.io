from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, get_db_with_org, user_answer_slot
from app.api.idempotency import Once
from app.api.pagination import Page
from app.core import trash
from app.core.billing.limits import assert_chatbot_limit, take_message
from app.core.rate_limit import client_address
from app.db.session import release_connection
from app.models import Chatbot, User
from app.schemas.chatbot import ChatMessageRequest, ChatbotCreate, ChatbotRead, ChatbotUpdate
from app.utils.audit import create_audit_log

router = APIRouter(prefix="/chatbots", tags=["chatbots"])


def _get_chatbot(db: Session, chatbot_id: UUID, user: User) -> Chatbot:
    chatbot = (
        db.query(Chatbot)
        .filter(
            Chatbot.id == chatbot_id,
            Chatbot.organization_id == user.organization_id,
        )
        .first()
    )
    if not chatbot:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Chatbot not found",
        )
    return chatbot


@router.get("", response_model=list[ChatbotRead])
def list_chatbots(
    page: Page = Depends(),
    db: Session = Depends(get_db_with_org),
    user: User = Depends(get_current_user),
):
    return page.of(
        db.query(Chatbot).filter(Chatbot.organization_id == user.organization_id),
        Chatbot.created_at,
        Chatbot.id,
    )


@router.post("", response_model=ChatbotRead, status_code=status.HTTP_201_CREATED)
def create_chatbot(
    payload: ChatbotCreate,
    request: Request,
    db: Session = Depends(get_db_with_org),
    user: User = Depends(get_current_user),
    once: Once = Depends(),
):
    from app.models import Organization

    org = db.query(Organization).filter(Organization.id == user.organization_id).first()
    assert_chatbot_limit(db, org)

    chatbot = Chatbot(
        organization_id=user.organization_id,
        name=payload.name,
        description=payload.description,
        behaviour=payload.behaviour,
        config=payload.config,
    )
    db.add(chatbot)
    db.flush()
    db.refresh(chatbot)
    created = ChatbotRead.model_validate(chatbot)
    once.save(created, status.HTTP_201_CREATED)
    db.commit()
    create_audit_log(
        db, action="chatbot.created", user_id=user.id,
        organization_id=user.organization_id,
        details={"chatbot_id": str(chatbot.id), "name": chatbot.name},
        ip_address=client_address(request),
    )
    return created


@router.get("/{chatbot_id}", response_model=ChatbotRead)
def get_chatbot(
    chatbot_id: UUID,
    db: Session = Depends(get_db_with_org),
    user: User = Depends(get_current_user),
):
    return _get_chatbot(db, chatbot_id, user)


@router.put("/{chatbot_id}", response_model=ChatbotRead)
def update_chatbot(
    chatbot_id: UUID,
    payload: ChatbotUpdate,
    db: Session = Depends(get_db_with_org),
    user: User = Depends(get_current_user),
):
    chatbot = _get_chatbot(db, chatbot_id, user)
    update_data = payload.model_dump(exclude_unset=True)
    for field, value in update_data.items():
        setattr(chatbot, field, value)
    db.commit()
    db.refresh(chatbot)
    return chatbot


@router.delete("/{chatbot_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_chatbot(
    chatbot_id: UUID,
    request: Request,
    db: Session = Depends(get_db_with_org),
    user: User = Depends(get_current_user),
):
    """Delete a chatbot with its sources and policies. ``restore`` works for ten minutes."""
    trash.delete(db, _get_chatbot(db, chatbot_id, user))
    db.commit()
    create_audit_log(
        db, action="chatbot.deleted", user_id=user.id,
        organization_id=user.organization_id,
        details={"chatbot_id": str(chatbot_id)},
        ip_address=client_address(request),
    )
    return None


@router.post("/{chatbot_id}/restore", response_model=ChatbotRead)
def restore_chatbot(
    chatbot_id: UUID,
    request: Request,
    db: Session = Depends(get_db_with_org),
    user: User = Depends(get_current_user),
):
    """Bring back a chatbot deleted in the last ten minutes, as it was."""
    chatbot = trash.find(db, "chatbot", chatbot_id, user.organization_id)
    assert_chatbot_limit(db, user.organization)
    trash.restore(db, chatbot)
    db.commit()
    create_audit_log(
        db, action="chatbot.restored", user_id=user.id,
        organization_id=user.organization_id,
        details={"chatbot_id": str(chatbot_id)},
        ip_address=client_address(request),
    )
    return chatbot


@router.post("/{chatbot_id}/messages/stream", dependencies=[Depends(user_answer_slot)])
def stream_chatbot_message(
    chatbot_id: UUID,
    payload: ChatMessageRequest,
    request: Request,
    db: Session = Depends(get_db_with_org),
    user: User = Depends(get_current_user),
):
    """Streaming playground endpoint for org users.

    Runs the same ResponsePipeline as the public widget (same token-by-token
    behavior end users see) under the caller's org RLS context, returning a
    Server-Sent-Events stream. Used by the dashboard Streaming Playground.
    """
    from fastapi.responses import StreamingResponse

    from app.core.pipeline.response_pipeline import ResponsePipeline, sse_wrap, store_reply
    from app.models import ChatSession, Message, Organization, Policy

    chatbot = _get_chatbot(db, chatbot_id, user)
    org = db.query(Organization).filter(Organization.id == user.organization_id).first()
    take_message(db, org)

    session = ChatSession(
        organization_id=chatbot.organization_id,
        chatbot_id=chatbot.id,
        customer_id=None,
        metadata_={"channel": "playground"},
    )
    db.add(session)
    db.flush()
    db.add(Message(session_id=session.id, role="user", content=payload.content))
    db.commit()

    policies = (
        db.query(Policy)
        .filter(
            Policy.organization_id == chatbot.organization_id,
            (Policy.chatbot_id == chatbot.id) | (Policy.chatbot_id.is_(None)),
        )
        .all()
    )
    policies += trash.deleted_sources(db, chatbot.organization_id)
    reranker_enabled = (
        chatbot.config.get("reranker_enabled") if chatbot and chatbot.config else None
    )
    org_id, session_id = chatbot.organization_id, session.id
    release_connection(db, chatbot, *policies)

    pipeline = ResponsePipeline()
    return StreamingResponse(
        sse_wrap(
            store_reply(
                pipeline.run_stream(
                    query=payload.content,
                    session_id=str(session_id),
                    organization_id=str(org_id),
                    chatbot_id=str(chatbot.id),
                    behaviour=chatbot.behaviour,
                    db=db,
                    policies=policies,
                    reranker_enabled=reranker_enabled,
                ),
                db,
                session_id,
                org_id,
            )
        ),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )
