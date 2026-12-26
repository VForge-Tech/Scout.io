"""Visitors chatting while the dashboard is open: the load on the database.

Three visitors for every dashboard user. Each visitor asks a different question
every time, so answers do not come from a cache. See README.md, "Data path".
"""

import random

from common import load_seed_state, pick_org_session
from locust import HttpUser, between, task

ORGS = load_seed_state()["orgs"]


class Visitor(HttpUser):
    weight = 3
    wait_time = between(0.5, 1.5)

    @task
    def ask(self):
        session = pick_org_session(random.choice(ORGS))
        self.client.post(
            "/api/v1/widget/messages",
            json={"content": f"Question number {random.getrandbits(40)}?"},
            headers={"Authorization": f"Bearer {session['token']}"},
            name="widget message",
        )


class Dashboard(HttpUser):
    weight = 1
    wait_time = between(0.5, 1.5)

    def on_start(self):
        self.client.headers["Authorization"] = f"Bearer {random.choice(ORGS)['user_token']}"

    @task
    def sessions(self):
        self.client.get("/api/v1/organizations/me/sessions", name="session list")

    @task
    def analytics(self):
        self.client.get("/api/v1/analytics/organization", name="analytics")

    @task
    def billing(self):
        self.client.get("/api/v1/organizations/me/billing", name="billing usage")

    @task
    def chatbots(self):
        self.client.get("/api/v1/chatbots", name="chatbot list")
