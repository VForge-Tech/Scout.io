from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, get_db_with_org
from app.api.idempotency import Once
from app.api.pagination import Page
from app.core import trash
from app.models import Chatbot, Policy, User
from app.schemas.policy import PolicyCreate, PolicyRead, PolicyUpdate

router = APIRouter(tags=["policies"])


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


def _get_policy(db: Session, policy_id: UUID, org_id: UUID) -> Policy:
    policy = (
        db.query(Policy)
        .filter(Policy.id == policy_id, Policy.organization_id == org_id)
        .first()
    )
    if not policy:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Policy not found",
        )
    return policy


def _change(db: Session, policy: Policy, payload: PolicyUpdate) -> Policy:
    for field, value in payload.model_dump(exclude_unset=True).items():
        setattr(policy, field, value)
    db.commit()
    db.refresh(policy)
    return policy


def _restore(db: Session, policy: Policy) -> Policy:
    trash.restore(db, policy)
    db.commit()
    db.refresh(policy)
    return policy


@router.get(
    "/chatbots/{chatbot_id}/policies",
    response_model=list[PolicyRead],
)
def list_policies(
    chatbot_id: UUID,
    page: Page = Depends(),
    db: Session = Depends(get_db_with_org),
    user: User = Depends(get_current_user),
):
    _get_chatbot(db, chatbot_id, user)
    return page.of(
        db.query(Policy).filter(
            Policy.organization_id == user.organization_id,
            Policy.chatbot_id == chatbot_id,
        ),
        Policy.created_at,
        Policy.id,
    )


@router.post(
    "/chatbots/{chatbot_id}/policies",
    response_model=PolicyRead,
    status_code=status.HTTP_201_CREATED,
)
def create_policy(
    chatbot_id: UUID,
    payload: PolicyCreate,
    db: Session = Depends(get_db_with_org),
    user: User = Depends(get_current_user),
    once: Once = Depends(),
):
    _get_chatbot(db, chatbot_id, user)
    policy = Policy(
        organization_id=user.organization_id,
        chatbot_id=chatbot_id,
        name=payload.name,
        policy_type=payload.policy_type,
        rules=payload.rules,
    )
    db.add(policy)
    db.flush()
    db.refresh(policy)
    created = PolicyRead.model_validate(policy)
    once.save(created, status.HTTP_201_CREATED)
    db.commit()
    return created


@router.get(
    "/chatbots/{chatbot_id}/policies/{policy_id}",
    response_model=PolicyRead,
)
def get_policy(
    chatbot_id: UUID,
    policy_id: UUID,
    db: Session = Depends(get_db_with_org),
    user: User = Depends(get_current_user),
):
    _get_chatbot(db, chatbot_id, user)
    return _get_policy(db, policy_id, user.organization_id)


@router.put(
    "/chatbots/{chatbot_id}/policies/{policy_id}",
    response_model=PolicyRead,
)
def update_policy(
    chatbot_id: UUID,
    policy_id: UUID,
    payload: PolicyUpdate,
    db: Session = Depends(get_db_with_org),
    user: User = Depends(get_current_user),
):
    _get_chatbot(db, chatbot_id, user)
    policy = _get_policy(db, policy_id, user.organization_id)
    return _change(db, policy, payload)


@router.delete(
    "/chatbots/{chatbot_id}/policies/{policy_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
def delete_policy(
    chatbot_id: UUID,
    policy_id: UUID,
    db: Session = Depends(get_db_with_org),
    user: User = Depends(get_current_user),
):
    _get_chatbot(db, chatbot_id, user)
    trash.delete(db, _get_policy(db, policy_id, user.organization_id))
    db.commit()
    return None


@router.post(
    "/chatbots/{chatbot_id}/policies/{policy_id}/restore",
    response_model=PolicyRead,
)
def restore_policy(
    chatbot_id: UUID,
    policy_id: UUID,
    db: Session = Depends(get_db_with_org),
    user: User = Depends(get_current_user),
):
    """Bring back a policy deleted in the last ten minutes."""
    _get_chatbot(db, chatbot_id, user)
    return _restore(db, trash.find(db, "policy", policy_id, user.organization_id))


@router.get(
    "/policies",
    response_model=list[PolicyRead],
)
def list_org_policies(
    page: Page = Depends(),
    db: Session = Depends(get_db_with_org),
    user: User = Depends(get_current_user),
):
    return page.of(
        db.query(Policy).filter(
            Policy.organization_id == user.organization_id,
            Policy.chatbot_id.is_(None),
        ),
        Policy.created_at,
        Policy.id,
    )


@router.post(
    "/policies",
    response_model=PolicyRead,
    status_code=status.HTTP_201_CREATED,
)
def create_org_policy(
    payload: PolicyCreate,
    db: Session = Depends(get_db_with_org),
    user: User = Depends(get_current_user),
    once: Once = Depends(),
):
    policy = Policy(
        organization_id=user.organization_id,
        name=payload.name,
        policy_type=payload.policy_type,
        rules=payload.rules,
    )
    db.add(policy)
    db.flush()
    db.refresh(policy)
    created = PolicyRead.model_validate(policy)
    once.save(created, status.HTTP_201_CREATED)
    db.commit()
    return created


def _get_org_policy(db: Session, policy_id: UUID, user: User) -> Policy:
    """A policy of the whole organization, so not one that belongs to a chatbot."""
    policy = _get_policy(db, policy_id, user.organization_id)
    if policy.chatbot_id is not None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Policy not found")
    return policy


@router.put("/policies/{policy_id}", response_model=PolicyRead)
def update_org_policy(
    policy_id: UUID,
    payload: PolicyUpdate,
    db: Session = Depends(get_db_with_org),
    user: User = Depends(get_current_user),
):
    return _change(db, _get_org_policy(db, policy_id, user), payload)


@router.delete("/policies/{policy_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_org_policy(
    policy_id: UUID,
    db: Session = Depends(get_db_with_org),
    user: User = Depends(get_current_user),
):
    trash.delete(db, _get_org_policy(db, policy_id, user))
    db.commit()
    return None


@router.post("/policies/{policy_id}/restore", response_model=PolicyRead)
def restore_org_policy(
    policy_id: UUID,
    db: Session = Depends(get_db_with_org),
    user: User = Depends(get_current_user),
):
    """Bring back an organization policy deleted in the last ten minutes."""
    return _restore(
        db, trash.find(db, "policy", policy_id, user.organization_id, chatbot_id=None)
    )
