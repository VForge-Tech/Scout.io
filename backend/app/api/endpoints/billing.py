import hashlib
import json
import logging
from datetime import datetime, timezone
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app.api.deps import get_db, get_db_with_org, require_sign_in
from app.api.idempotency import Once
from app.core.rate_limit import client_address
from app.core.billing import razorpay_client
from app.core.billing.limits import billing_enabled, usage_summary
from app.core.billing.plans import PLANS, PlanTier, get_plan
from app.db.session import bind_platform
from app.models import AuditLog, InboundEvent, Organization, User
from app.schemas.billing import (
    CancelSubscriptionRequest,
    CancelSubscriptionResponse,
    ChangePlanRequest,
    ChangePlanResponse,
    CheckoutSessionRequest,
    CheckoutSessionResponse,
    InvoiceRead,
    SubscriptionDetail,
    WebhookResponse,
)
from app.utils.audit import create_audit_log

router = APIRouter(tags=["billing"])
logger = logging.getLogger(__name__)


def _require_billing_enabled() -> None:
    if not billing_enabled():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Billing is not enabled in this environment",
        )


def _get_org(db: Session, org_id: UUID) -> Organization:
    org = db.query(Organization).filter(Organization.id == org_id).first()
    if not org:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Organization not found",
        )
    return org


def _plan_for_razorpay(plan_id: str | None) -> PlanTier | None:
    """Reverse-lookup a PlanTier from its Razorpay plan id."""
    if not plan_id:
        return None
    for plan in PLANS.values():
        if plan.razorpay_plan_id == plan_id:
            return plan
    return None


def _to_dt(ts: int | None) -> datetime | None:
    return datetime.fromtimestamp(ts, tz=timezone.utc) if ts else None


# States Razorpay never brings a subscription back from.
_ENDED = ("cancelled", "completed", "expired")


def _open_checkout(org: Organization, plan: PlanTier) -> dict | None:
    """The unpaid subscription for this plan, if there is one to continue.

    Refuses when the organization has a subscription that is or may be charged, and
    cancels an unpaid one for another plan, so that only one can ever be paid.
    """
    if not org.razorpay_subscription_id:
        return None
    current = razorpay_client.fetch_subscription(org.razorpay_subscription_id)
    if current.get("status") in _ENDED:
        return None
    if current.get("status") != "created":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "Your organization already has a subscription. Change its plan, or cancel "
                "it and subscribe again when it has ended."
            ),
        )
    if current.get("plan_id") == plan.razorpay_plan_id and current.get("short_url"):
        return current
    razorpay_client.cancel_subscription(org.razorpay_subscription_id)
    return None


@router.get("/organizations/me/billing")
def get_billing(
    db: Session = Depends(get_db_with_org),
    user: User = Depends(require_sign_in),
):
    org = _get_org(db, user.organization_id)
    return usage_summary(db, org)


@router.post(
    "/organizations/me/billing/checkout-session",
    response_model=CheckoutSessionResponse,
)
def create_checkout_session(
    payload: CheckoutSessionRequest,
    request: Request,
    db: Session = Depends(get_db_with_org),
    user: User = Depends(require_sign_in),
    once: Once = Depends(),
):
    """Create a Razorpay Subscription for the plan the user selects.

    An organization has one subscription at a time, see ``_open_checkout``. Ensures a Razorpay customer exists for the org, then creates a subscription
    against the plan's configured Razorpay Plan ID. The returned checkout/short
    URL is where the user completes payment (Razorpay-hosted).
    """
    _require_billing_enabled()
    plan = get_plan(payload.plan)
    if plan.price_inr <= 0 or payload.plan not in PLANS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Unsupported plan. Choose one of: starter, growth, scale.",
        )

    # Two checkouts at once would both find no subscription, so one waits for the other.
    # key_share: other tables can still get rows that point at the organization.
    org = (
        db.query(Organization)
        .filter(Organization.id == user.organization_id)
        .populate_existing()
        .with_for_update(key_share=True)
        .one()
    )

    try:
        subscription = _open_checkout(org, plan)
        started = subscription is None
        if started:
            customer_id = org.razorpay_customer_id or razorpay_client.create_customer(
                org_id=str(org.id),
                org_name=org.name,
                email=user.email,
            )["id"]
            subscription = razorpay_client.create_subscription(
                customer_id=customer_id,
                plan_key=plan.key,
                org_id=str(org.id),
                org_name=org.name,
            )
            org.razorpay_customer_id = customer_id
            org.razorpay_subscription_id = subscription["id"]
    except razorpay_client.RazorpayError as e:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=str(e),
        ) from e

    created = CheckoutSessionResponse(
        subscription_id=subscription["id"],
        checkout_url=subscription.get("short_url"),
        plan=plan.key,
        status=subscription.get("status", "created"),
    )
    once.save(created)
    db.commit()
    if not started:
        return created

    create_audit_log(
        db,
        action="billing.checkout_session_created",
        user_id=user.id,
        organization_id=org.id,
        details={
            "plan": plan.key,
            "customer_id": customer_id,
            "subscription_id": subscription["id"],
        },
        ip_address=client_address(request),
    )

    return created


@router.get(
    "/organizations/me/billing/subscription",
    response_model=SubscriptionDetail,
)
def get_subscription_detail(
    db: Session = Depends(get_db_with_org),
    user: User = Depends(require_sign_in),
):
    """Return the org's Razorpay subscription + invoice history.

    Without a subscription, or with one that was never paid or has ended,
    ``has_subscription`` is False: the way on is a checkout, not a change of plan.
    """
    _require_billing_enabled()
    org = _get_org(db, user.organization_id)

    if not org.razorpay_subscription_id:
        return SubscriptionDetail(has_subscription=False)

    try:
        sub = razorpay_client.fetch_subscription(org.razorpay_subscription_id)
    except razorpay_client.RazorpayError as e:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=str(e),
        ) from e

    plan = _plan_for_razorpay(sub.get("plan_id"))
    invoices = []
    try:
        for inv in razorpay_client.list_subscription_invoices(org.razorpay_subscription_id):
            invoices.append(
                InvoiceRead(
                    id=inv.get("id"),
                    status=inv.get("status"),
                    amount_paise=inv.get("amount"),
                    currency=inv.get("currency"),
                    issued_at=_to_dt(inv.get("issued_at")),
                    paid_at=_to_dt(inv.get("paid_at")),
                )
            )
    except razorpay_client.RazorpayError:
        # Invoice history is best-effort; don't fail the whole detail view.
        invoices = []

    return SubscriptionDetail(
        has_subscription=sub.get("status") not in ("created", *_ENDED),
        subscription_id=org.razorpay_subscription_id,
        plan_id=sub.get("plan_id"),
        plan_key=plan.key if plan else org.plan,
        status=sub.get("status"),
        current_start=_to_dt(sub.get("current_start")),
        current_end=_to_dt(sub.get("current_end")),
        next_charge_on=_to_dt(sub.get("charge_at")),
        payment_method=sub.get("payment_method"),
        cancel_at_cycle_end=sub.get("cancel_at_cycle_end"),
        invoices=invoices,
    )


@router.post(
    "/organizations/me/billing/subscription/change-plan",
    response_model=ChangePlanResponse,
)
def change_plan(
    payload: ChangePlanRequest,
    request: Request,
    db: Session = Depends(get_db_with_org),
    user: User = Depends(require_sign_in),
):
    """Upgrade/downgrade the org's existing subscription via Razorpay's API.

    Razorpay has no self-serve portal, so plan changes call ``subscription.edit``
    directly. ``schedule_change_at`` = ``now`` (immediate) or ``cycle_end``.
    """
    _require_billing_enabled()
    plan = get_plan(payload.plan)
    if plan.price_inr <= 0 or payload.plan not in PLANS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Unsupported plan. Choose one of: starter, growth, scale.",
        )
    if payload.schedule_change_at not in ("now", "cycle_end"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="schedule_change_at must be 'now' or 'cycle_end'.",
        )

    org = _get_org(db, user.organization_id)
    if not org.razorpay_subscription_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No active subscription to change. Subscribe to a plan first.",
        )

    try:
        updated = razorpay_client.update_subscription(
            org.razorpay_subscription_id,
            plan_id=plan.razorpay_plan_id,
            schedule_change_at=payload.schedule_change_at,
        )
    except razorpay_client.RazorpayError as e:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=str(e),
        ) from e

    # Reflect the new plan immediately so limits update right away (webhook
    # confirms the charge).
    org.plan = plan.key
    db.commit()

    create_audit_log(
        db,
        action="billing.plan_changed",
        user_id=user.id,
        organization_id=org.id,
        details={
            "plan": plan.key,
            "schedule_change_at": payload.schedule_change_at,
            "subscription_id": org.razorpay_subscription_id,
        },
        ip_address=client_address(request),
    )

    return ChangePlanResponse(
        subscription_id=org.razorpay_subscription_id,
        plan=plan.key,
        schedule_change_at=payload.schedule_change_at,
        status=updated.get("status"),
        next_charge_on=_to_dt(updated.get("charge_at")),
    )


@router.post(
    "/organizations/me/billing/subscription/cancel",
    response_model=CancelSubscriptionResponse,
)
def cancel_subscription(
    payload: CancelSubscriptionRequest,
    request: Request,
    db: Session = Depends(get_db_with_org),
    user: User = Depends(require_sign_in),
):
    """Cancel the org's Razorpay subscription.

    Defaults to ``cancel_at_cycle_end=True`` so the customer keeps access until
    the paid period ends — the org keeps its plan until Razorpay fires
    ``subscription.cancelled`` at cycle end (which flips enforcement). An
    immediate cancel (``cancel_at_cycle_end=False``) flags the org as cancelled
    right away.
    """
    _require_billing_enabled()
    org = _get_org(db, user.organization_id)
    if not org.razorpay_subscription_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No active subscription to cancel.",
        )

    try:
        cancelled = razorpay_client.cancel_subscription(
            org.razorpay_subscription_id,
            cancel_at_cycle_end=payload.cancel_at_cycle_end,
        )
    except razorpay_client.RazorpayError as e:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=str(e),
        ) from e

    if not payload.cancel_at_cycle_end:
        org.plan_status = "cancelled"
        db.commit()

    create_audit_log(
        db,
        action="billing.plan_cancelled",
        user_id=user.id,
        organization_id=org.id,
        details={
            "subscription_id": org.razorpay_subscription_id,
            "cancel_at_cycle_end": payload.cancel_at_cycle_end,
        },
        ip_address=client_address(request),
    )

    return CancelSubscriptionResponse(
        subscription_id=org.razorpay_subscription_id,
        status=cancelled.get("status"),
        cancel_at_cycle_end=payload.cancel_at_cycle_end,
        current_end=_to_dt(cancelled.get("current_end")),
    )


@router.post(
    "/webhooks/razorpay",
    response_model=WebhookResponse,
)
async def razorpay_webhook(request: Request, db: Session = Depends(get_db)):
    """Handle Razorpay subscription webhooks.

    Verifies the X-Razorpay-Signature header (HMAC-SHA256 of the raw body) before
    trusting any event. Handles subscription.activated, subscription.charged,
    subscription.cancelled, and subscription.halted, updating the org's plan and
    status accordingly. Unsigned or invalidly-signed payloads are rejected.

    Razorpay sends an event again when it gets no answer in time, and in any
    order, so an event id counts once and an event older than the last one
    applied changes nothing.
    """
    _require_billing_enabled()
    raw_body = await request.body()
    signature = request.headers.get("X-Razorpay-Signature")

    if not razorpay_client.verify_webhook_signature(raw_body, signature):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid Razorpay webhook signature",
        )
    try:
        event = json.loads(raw_body)
    except json.JSONDecodeError:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid JSON payload",
        )
    event_id = request.headers.get("X-Razorpay-Event-Id")
    if not event_id or len(event_id) > 100:
        event_id = hashlib.sha256(raw_body).hexdigest()
    # The same event may be waiting for this one's transaction, so not on the event loop.
    return await run_in_threadpool(_apply_razorpay_event, db, event, event_id)


# subscription event -> (plan_status, audit action)
_SUBSCRIPTION_EVENTS = {
    "subscription.activated": ("active", "billing.plan_activated"),
    "subscription.charged": ("active", "billing.subscription_charged"),
    "subscription.cancelled": ("cancelled", "billing.plan_cancelled"),
    "subscription.halted": ("halted", "billing.plan_halted"),
}


def _apply_razorpay_event(db: Session, event: dict, event_id: str) -> WebhookResponse:
    bind_platform(db)  # signature checked; the event names the organization
    event_type = event.get("event", "")
    entity = (event.get("payload") or {}).get("subscription") or {}
    subscription_data = entity.get("entity") or {}
    sub_id = subscription_data.get("id")
    notes = subscription_data.get("notes") or {}
    org_id = notes.get("organization_id")

    query = db.query(Organization).with_for_update()  # events of one organization in turn
    org = None
    if org_id:
        try:
            org = query.filter(Organization.id == UUID(str(org_id))).first()
        except ValueError:
            pass
    elif sub_id:
        # Fall back to matching by stored subscription id
        org = query.filter(Organization.razorpay_subscription_id == sub_id).first()
    if not org:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Organization not found for webhook event",
        )
    if event_type not in _SUBSCRIPTION_EVENTS:
        # Acknowledge but ignore unknown subscription events
        return WebhookResponse(status="ignored", event=event_type)
    ours = org.razorpay_subscription_id
    if event_type != "subscription.activated" and sub_id and ours and sub_id != ours:
        # The end of a replaced subscription must not end the one that replaced it.
        logger.warning("%s for %s, but the subscription is %s", event_type, sub_id, ours)
        return WebhookResponse(status="ignored", event=event_type)
    if db.get(InboundEvent, ("razorpay", event_id)):
        return WebhookResponse(status="duplicate", event=event_type)
    db.add(InboundEvent(provider="razorpay", event_id=event_id, organization_id=org.id))

    happened = _to_dt(event.get("created_at"))
    applied = org.billing_event_at
    if applied is not None and applied.tzinfo is None:  # SQLite
        applied = applied.replace(tzinfo=timezone.utc)
    if happened and applied and happened < applied:
        db.commit()
        return WebhookResponse(status="outdated", event=event_type)

    org.billing_event_at = happened or applied
    org.plan_status, action = _SUBSCRIPTION_EVENTS[event_type]
    if event_type == "subscription.activated":
        org.plan = notes.get("plan") or org.plan
        org.razorpay_subscription_id = sub_id or org.razorpay_subscription_id
    db.add(
        AuditLog(
            action=action,
            organization_id=org.id,
            details={
                "event": event_type,
                "event_id": event_id,
                "subscription_id": sub_id,
                "plan": org.plan,
                "plan_status": org.plan_status,
            },
        )
    )
    db.commit()
    return WebhookResponse(status="ok", event=event_type)
