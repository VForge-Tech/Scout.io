from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy.orm import Session

from app.api.deps import get_db
from app.core import trash
from app.core.ai.slots import answer_slot
from app.core.billing.limits import count_message, take_message
from app.core.config import get_settings
from app.core.demo import limit_messages
from app.core.pipeline.response_pipeline import ResponsePipeline, sse_wrap, store_reply
from app.core.rate_limit import hit, limit_address
from app.core.security import create_access_token, decode_token
from app.db.session import bind_organization, bind_platform, release_connection
from app.models import ChatSession as SessionModel
from app.models import Chatbot, Message, Organization, Policy
from app.schemas.widget import (
    WidgetMessageRequest,
    WidgetMessageResponse,
    WidgetSessionCreate,
    WidgetSessionResponse,
)

router = APIRouter(prefix="/widget", tags=["widget"])


def _refuse_suspended(org: Organization) -> None:
    if org.suspended_at is not None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="This chatbot is not available"
        )


def _get_widget_session(db: Session, token: str) -> SessionModel:
    payload = decode_token(token)
    if payload is None or payload.get("type") != "widget":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired widget session",
        )
    bind_organization(db, payload.get("org_id"))
    session = (
        db.query(SessionModel)
        .filter(SessionModel.id == UUID(payload["sub"]))
        .first()
    )
    if not session:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Session not found",
        )
    _refuse_suspended(session.organization)
    return session


def get_widget_session(
    request: Request,
    db: Session = Depends(get_db),
) -> SessionModel:
    """Dependency to get widget session from the Authorization header, with ``db`` bound to its organization."""
    auth_header = request.headers.get("Authorization", "")
    token = auth_header.replace("Bearer ", "")
    if not token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing widget token",
        )

    return _get_widget_session(db, token)


def _check_session_id(payload: WidgetMessageRequest, session: SessionModel) -> None:
    if payload.session_id is not None and payload.session_id != session.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="The token belongs to another session",
        )


def _chatbot_context(db: Session, session: SessionModel) -> tuple:
    """Load the session's chatbot and its applicable policies for the pipeline."""
    chatbot = db.query(Chatbot).filter(Chatbot.id == session.chatbot_id).first()
    if chatbot is None:  # deleted; the visitor's page still shows it
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Chatbot not found")
    policies = (
        db.query(Policy)
        .filter(
            Policy.organization_id == session.organization_id,
            (Policy.chatbot_id == session.chatbot_id) | (Policy.chatbot_id.is_(None)),
        )
        .all()
    ) + trash.deleted_sources(db, session.organization_id)
    reranker_enabled = (
        chatbot.config.get("reranker_enabled") if chatbot.config else None
    )
    return chatbot, policies, reranker_enabled


@router.post(
    "/sessions",
    response_model=WidgetSessionResponse,
    dependencies=[Depends(limit_address("widget-session", "rate_limit_per_ip"))],
)
def create_widget_session(
    payload: WidgetSessionCreate,
    db: Session = Depends(get_db),
):
    bind_platform(db)  # a visitor knows only the chatbot id
    chatbot = db.query(Chatbot).filter(Chatbot.id == payload.chatbot_id).first()
    if not chatbot:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Chatbot not found",
        )

    bind_organization(db, chatbot.organization_id)
    _refuse_suspended(chatbot.organization)
    session = SessionModel(
        organization_id=chatbot.organization_id,
        chatbot_id=chatbot.id,
        customer_id=payload.customer_id,
        metadata_=payload.metadata,
    )
    db.add(session)
    db.commit()
    db.refresh(session)

    token = create_access_token(
        subject=str(session.id),
        organization_id=chatbot.organization_id,
        extra_claims={
            "type": "widget",
            "chatbot_id": str(chatbot.id),
        },
    )

    return WidgetSessionResponse(
        session_id=str(session.id),
        token=token,
    )


def visitor_answer_slot(session: SessionModel = Depends(get_widget_session)):
    with answer_slot(session.organization_id):
        yield


@router.post(
    "/messages",
    response_model=WidgetMessageResponse,
    dependencies=[Depends(visitor_answer_slot)],
)
def send_widget_message(
    payload: WidgetMessageRequest,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
    session: SessionModel = Depends(get_widget_session),
):
    _check_session_id(payload, session)
    hit("widget-visitor", str(session.id), get_settings().rate_limit_per_session)
    hit("widget-org", str(session.organization_id), get_settings().rate_limit_per_org)
    limit_messages(request, session.organization_id, str(session.id))
    take_message(db, session.organization)
    user_msg = Message(
        session_id=session.id,
        role="user",
        content=payload.content,
        metadata_=payload.metadata,
    )
    db.add(user_msg)
    chatbot, policies, reranker_enabled = _chatbot_context(db, session)
    session_id, org_id, chatbot_id = session.id, session.organization_id, session.chatbot_id
    release_connection(db, chatbot, *policies)

    pipeline = ResponsePipeline()
    result = pipeline.run(
        query=payload.content,
        session_id=str(session_id),
        organization_id=str(org_id),
        chatbot_id=str(chatbot_id),
        behaviour=chatbot.behaviour if chatbot else "balanced",
        db=db,
        policies=policies,
        reranker_enabled=reranker_enabled,
    )

    # Expose per-stage pipeline timing (ms) to load-test clients via a header.
    # Load tests read this to build p50/p95/p99 per stage without touching the API schema.
    timings = result.get("timings")
    if timings:
        import json

        response.headers["X-Pipeline-Timings"] = json.dumps(timings)

    count_message(db, org_id)
    bot_msg = Message(
        session_id=session_id,
        role="assistant",
        content=result["reply"],
    )
    db.add(bot_msg)
    db.commit()

    return WidgetMessageResponse(
        reply=result["reply"],
        session_id=str(session_id),
    )


@router.post("/messages/stream", dependencies=[Depends(visitor_answer_slot)])
def send_widget_message_stream(
    payload: WidgetMessageRequest,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
    session: SessionModel = Depends(get_widget_session),
):
    """Streaming variant of ``POST /messages``.

    Returns a Server-Sent-Events (text/event-stream) response. Events are
    JSON-encoded ``data:`` frames: ``meta``, ``token`` (per LLM delta),
    optionally ``notice``/``error``, and a final ``done`` carrying the reply,
    time-to-first-token and total latency. See ResponsePipeline.run_stream().
    """
    from fastapi.responses import StreamingResponse

    _check_session_id(payload, session)
    hit("widget-visitor", str(session.id), get_settings().rate_limit_per_session)
    hit("widget-org", str(session.organization_id), get_settings().rate_limit_per_org)
    limit_messages(request, session.organization_id, str(session.id))
    take_message(db, session.organization)
    user_msg = Message(
        session_id=session.id,
        role="user",
        content=payload.content,
        metadata_=payload.metadata,
    )
    db.add(user_msg)
    chatbot, policies, reranker_enabled = _chatbot_context(db, session)
    session_id, org_id, chatbot_id = session.id, session.organization_id, session.chatbot_id
    release_connection(db, chatbot, *policies)

    pipeline = ResponsePipeline()
    return StreamingResponse(
        sse_wrap(
            store_reply(
                pipeline.run_stream(
                    query=payload.content,
                    session_id=str(session_id),
                    organization_id=str(org_id),
                    chatbot_id=str(chatbot_id),
                    behaviour=chatbot.behaviour if chatbot else "balanced",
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
