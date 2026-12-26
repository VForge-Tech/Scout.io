from collections import defaultdict
from uuid import UUID

from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, get_db_admin, get_db_with_org, require_platform_admin
from app.api.pagination import MAX_PAGE, Page
from app.models import (
    AnalyticsEvent,
    ChatSession,
    Chatbot,
    KnowledgeSource,
    Organization,
    User,
)
from app.schemas.analytics import (
    FeedbackCreate,
    FeedbackItem,
    FunnelOrgRow,
    OnboardingChecklistResponse,
    OnboardingFunnelResponse,
    OnboardingStepInfo,
)

router = APIRouter(tags=["onboarding", "feedback"])

ONBOARDING_STEPS = [
    {"step": "create_chatbot", "label": "Create your first chatbot"},
    {"step": "add_knowledge_source", "label": "Add your first knowledge source"},
    {"step": "test_widget", "label": "Test your widget"},
    {"step": "invite_teammate", "label": "Invite a teammate"},
]


def _compute_steps(db: Session, org_id: UUID) -> dict[str, bool]:
    has_chatbot = (
        db.query(Chatbot.id).filter(Chatbot.organization_id == org_id).first() is not None
    )
    has_source = (
        db.query(KnowledgeSource.id)
        .filter(KnowledgeSource.organization_id == org_id)
        .first()
        is not None
    )
    has_session = (
        db.query(ChatSession.id).filter(ChatSession.organization_id == org_id).first() is not None
    )
    user_count = (
        db.query(func.count(User.id)).filter(User.organization_id == org_id).scalar() or 0
    )
    return {
        "create_chatbot": has_chatbot,
        "add_knowledge_source": has_source,
        "test_widget": has_session,
        "invite_teammate": user_count >= 2,
    }


def _record_completed_steps(db: Session, org_id: UUID, state: dict[str, bool]) -> None:
    recorded: set[str] = set()
    for ev in (
        db.query(AnalyticsEvent)
        .filter(
            AnalyticsEvent.organization_id == org_id,
            AnalyticsEvent.event_type == "onboarding.step",
        )
        .all()
    ):
        step = (ev.payload or {}).get("step")
        if step:
            recorded.add(step)

    for item in ONBOARDING_STEPS:
        step = item["step"]
        if state[step] and step not in recorded:
            db.add(
                AnalyticsEvent(
                    event_type="onboarding.step",
                    organization_id=org_id,
                    payload={"step": step, "label": item["label"]},
                )
            )
    db.commit()


@router.get("/analytics/onboarding", response_model=OnboardingChecklistResponse)
def get_onboarding_checklist(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db_with_org),
):
    state = _compute_steps(db, user.organization_id)
    _record_completed_steps(db, user.organization_id, state)
    steps = [
        OnboardingStepInfo(step=item["step"], label=item["label"], completed=state[item["step"]])
        for item in ONBOARDING_STEPS
    ]
    return OnboardingChecklistResponse(
        steps=steps,
        completed_count=sum(1 for s in steps if s.completed),
    )


@router.post("/analytics/feedback")
def submit_feedback(
    payload: FeedbackCreate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db_with_org),
):
    event = AnalyticsEvent(
        event_type="feedback",
        organization_id=user.organization_id,
        chatbot_id=UUID(payload.chatbot_id) if payload.chatbot_id else None,
        source_id=UUID(payload.source_id) if payload.source_id else None,
        payload={
            "rating": payload.rating,
            "message": payload.message,
            "context": payload.context,
        },
    )
    db.add(event)
    db.commit()
    return {"status": "tracked"}


def _organizations_with(column):
    """Ids of the organizations that own at least one row of the column's table."""
    return select(column).distinct()


STEP_OWNERS = {
    "has_chatbot": _organizations_with(Chatbot.organization_id),
    "has_knowledge_source": _organizations_with(KnowledgeSource.organization_id),
    "has_widget_session": _organizations_with(ChatSession.organization_id),
    "has_teammate": select(User.organization_id)
    .group_by(User.organization_id)
    .having(func.count(User.id) >= 2),
}


@router.get("/admin/onboarding/funnel", response_model=OnboardingFunnelResponse)
def get_onboarding_funnel(
    page: Page = Depends(),
    admin: User = Depends(require_platform_admin),
    db: Session = Depends(get_db_admin),
):
    """Totals over all organizations, a page of them (newest first) and recent feedback."""
    orgs = page.of(
        db.query(Organization), Organization.created_at, Organization.id, newest_first=True
    )
    org_ids = [org.id for org in orgs]

    steps_by_org: dict[UUID, set[str]] = defaultdict(set)
    for org_id, payload in db.query(AnalyticsEvent.organization_id, AnalyticsEvent.payload).filter(
        AnalyticsEvent.event_type == "onboarding.step",
        AnalyticsEvent.organization_id.in_(org_ids),
    ):
        if (payload or {}).get("step"):
            steps_by_org[org_id].add(payload["step"])

    done = {
        step: set(db.scalars(owners.where(owners.selected_columns[0].in_(org_ids))))
        for step, owners in STEP_OWNERS.items()
    }
    funnel = [
        FunnelOrgRow(
            organization_id=org.id,
            name=org.name,
            created_at=org.created_at,
            steps_completed=sorted(steps_by_org[org.id]),
            **{step: org.id in owners for step, owners in done.items()},
        )
        for org in orgs
    ]

    feedback = [
        FeedbackItem(
            id=ev.id,
            organization_id=ev.organization_id,
            org_name=org_name,
            chatbot_id=ev.chatbot_id,
            source_id=ev.source_id,
            rating=(ev.payload or {}).get("rating"),
            message=(ev.payload or {}).get("message"),
            context=(ev.payload or {}).get("context"),
            timestamp=ev.timestamp,
        )
        for ev, org_name in db.query(AnalyticsEvent, Organization.name)
        .join(Organization, Organization.id == AnalyticsEvent.organization_id)
        .filter(AnalyticsEvent.event_type == "feedback")
        .order_by(AnalyticsEvent.timestamp.desc())
        .limit(MAX_PAGE)
    ]
    rating = AnalyticsEvent.payload["rating"].as_string()
    ratings = dict(
        db.query(rating, func.count(AnalyticsEvent.id))
        .filter(AnalyticsEvent.event_type == "feedback")
        .group_by(rating)
        .all()
    )

    def total(owners) -> int:
        return db.scalar(select(func.count()).select_from(owners.subquery())) or 0

    summary = {
        "total_organizations": db.scalar(select(func.count(Organization.id))) or 0,
        "with_chatbot": total(STEP_OWNERS["has_chatbot"]),
        "with_knowledge_source": total(STEP_OWNERS["has_knowledge_source"]),
        "with_widget_session": total(STEP_OWNERS["has_widget_session"]),
        "with_teammate": total(STEP_OWNERS["has_teammate"]),
        "feedback_up": ratings.get("up", 0),
        "feedback_down": ratings.get("down", 0),
    }

    return OnboardingFunnelResponse(summary=summary, funnel=funnel, feedback=feedback)
