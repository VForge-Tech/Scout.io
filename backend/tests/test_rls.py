"""Isolation between organizations as the API enforces it.

The database side (row-level security) is tested in tests/postgres/.
"""

import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.security import create_access_token, hash_password
from app.db.session import get_db_for_admin
from app.main import app
from app.models import Chatbot, Organization, Policy, User


@pytest.fixture
def two_orgs(db: Session):
    """Create two organizations with users and data."""
    # Org A
    org_a = Organization(id=uuid.uuid4(), name="Org A")
    db.add(org_a)
    user_a = User(
        id=uuid.uuid4(),
        email="usera@orga.com",
        hashed_password=hash_password("pass123"),
        organization_id=org_a.id,
        role="member",
        full_name="User A",
    )
    db.add(user_a)

    chatbot_a = Chatbot(
        id=uuid.uuid4(),
        organization_id=org_a.id,
        name="Chatbot A",
        behaviour="balanced",
    )
    db.add(chatbot_a)

    policy_a = Policy(
        id=uuid.uuid4(),
        organization_id=org_a.id,
        chatbot_id=chatbot_a.id,
        name="Policy A",
        policy_type="source_filter",
        rules={"allowed_source_ids": []},
    )
    db.add(policy_a)

    # Org B
    org_b = Organization(id=uuid.uuid4(), name="Org B")
    db.add(org_b)
    user_b = User(
        id=uuid.uuid4(),
        email="userb@orgb.com",
        hashed_password=hash_password("pass123"),
        organization_id=org_b.id,
        role="member",
        full_name="User B",
    )
    db.add(user_b)

    chatbot_b = Chatbot(
        id=uuid.uuid4(),
        organization_id=org_b.id,
        name="Chatbot B",
        behaviour="balanced",
    )
    db.add(chatbot_b)

    policy_b = Policy(
        id=uuid.uuid4(),
        organization_id=org_b.id,
        chatbot_id=chatbot_b.id,
        name="Policy B",
        policy_type="source_filter",
        rules={"allowed_source_ids": []},
    )
    db.add(policy_b)

    db.commit()

    return {
        "org_a": org_a,
        "user_a": user_a,
        "chatbot_a": chatbot_a,
        "policy_a": policy_a,
        "org_b": org_b,
        "user_b": user_b,
        "chatbot_b": chatbot_b,
        "policy_b": policy_b,
    }


@pytest.fixture
def client_a(two_orgs, client: TestClient):
    """Test client authenticated as user from Org A."""
    token = create_access_token(
        subject=str(two_orgs["user_a"].id),
        organization_id=two_orgs["org_a"].id,
        extra_claims={"role": "member"},
    )
    client.headers.update({"Authorization": f"Bearer {token}"})
    return client


@pytest.fixture
def client_b(two_orgs, client: TestClient):
    """Test client authenticated as user from Org B."""
    token = create_access_token(
        subject=str(two_orgs["user_b"].id),
        organization_id=two_orgs["org_b"].id,
        extra_claims={"role": "member"},
    )
    client.headers.update({"Authorization": f"Bearer {token}"})
    return client


@pytest.fixture
def platform_admin_client(two_orgs, db: Session, client: TestClient):
    """Test client authenticated as platform admin."""
    admin_org = Organization(id=uuid.uuid4(), name="Admin Org")
    db.add(admin_org)
    admin_user = User(
        id=uuid.uuid4(),
        email="admin@platform.com",
        hashed_password=hash_password("admin123"),
        organization_id=admin_org.id,
        role="platform_admin",
        full_name="Platform Admin",
        mfa_enabled=True,
    )
    db.add(admin_user)
    db.commit()

    token = create_access_token(
        subject=str(admin_user.id),
        organization_id=admin_org.id,
        extra_claims={"role": "platform_admin"},
    )
    client.headers.update({"Authorization": f"Bearer {token}"})
    return client


# =============================================================================
# Application-level org isolation tests (work on SQLite)
# =============================================================================

def test_app_level_org_a_cannot_read_org_b_chatbots(client_a, two_orgs):
    """Org A user cannot read Org B's chatbots via API (app-level filtering)."""
    response = client_a.get("/api/v1/chatbots")
    assert response.status_code == 200
    chatbots = response.json()
    assert len(chatbots) == 1
    assert chatbots[0]["name"] == "Chatbot A"

    # Try to directly access Org B's chatbot by ID - should 404
    response = client_a.get(
        f"/api/v1/chatbots/{two_orgs['chatbot_b'].id}"
    )
    assert response.status_code == 404


def test_app_level_org_a_cannot_read_org_b_policies(client_a, two_orgs):
    """Org A user cannot read Org B's policies via API."""
    response = client_a.get(
        f"/api/v1/chatbots/{two_orgs['chatbot_b'].id}/policies"
    )
    assert response.status_code == 404  # Chatbot not found due to app-level filtering


def test_app_level_org_b_cannot_read_org_a_data(client_b, two_orgs):
    """Org B user cannot read Org A's data via API."""
    response = client_b.get("/api/v1/chatbots")
    assert response.status_code == 200
    chatbots = response.json()
    assert len(chatbots) == 1
    assert chatbots[0]["name"] == "Chatbot B"


def test_app_level_platform_admin_can_read_all_organizations(platform_admin_client, two_orgs):
    """Platform admin can read all organizations via admin endpoints."""
    response = platform_admin_client.get("/api/v1/admin/organizations")
    assert response.status_code == 200
    orgs = response.json()
    # Should see both test orgs plus admin org
    assert len(orgs) >= 2
    org_names = {o["name"] for o in orgs}
    assert "Org A" in org_names
    assert "Org B" in org_names


def test_app_level_platform_admin_can_read_any_org(platform_admin_client, two_orgs):
    """Platform admin can access any specific org's data."""
    response = platform_admin_client.get(f"/api/v1/admin/organizations/{two_orgs['org_a'].id}")
    assert response.status_code == 200
    org = response.json()
    assert org["name"] == "Org A"

    response = platform_admin_client.get(f"/api/v1/admin/organizations/{two_orgs['org_b'].id}")
    assert response.status_code == 200
    org = response.json()
    assert org["name"] == "Org B"


def test_app_level_regular_admin_cannot_access_platform_admin_endpoints(two_orgs, db: Session, client: TestClient):
    """Regular org admin (not platform_admin) cannot access platform admin endpoints."""
    # Create a regular admin user in Org A
    admin_user = User(
        id=uuid.uuid4(),
        email="admina@orga.com",
        hashed_password=hash_password("admin123"),
        organization_id=two_orgs["org_a"].id,
        role="admin",
        full_name="Org A Admin",
    )
    db.add(admin_user)
    db.commit()

    token = create_access_token(
        subject=str(admin_user.id),
        organization_id=two_orgs["org_a"].id,
        extra_claims={"role": "admin"},
    )
    client.headers.update({"Authorization": f"Bearer {token}"})

    # Should not be able to access admin endpoints requiring platform_admin
    response = client.get("/api/v1/admin/organizations")
    assert response.status_code == 403  # Forbidden - not platform_admin


# =============================================================================
# Widget session tests (app-level)
# =============================================================================

def test_widget_session_creates_with_org_context(two_orgs, client: TestClient):
    """Widget session creation includes org context in token."""
    response = client.post(
        "/api/v1/widget/sessions",
        json={"chatbot_id": str(two_orgs["chatbot_a"].id), "customer_id": "test-customer"}
    )
    assert response.status_code == 200
    data = response.json()
    assert "session_id" in data
    assert "token" in data
    
    # Verify token contains org_id
    from app.core.security import decode_token
    payload = decode_token(data["token"])
    assert payload["type"] == "widget"
    assert payload["org_id"] == str(two_orgs["org_a"].id)
    assert payload["chatbot_id"] == str(two_orgs["chatbot_a"].id)