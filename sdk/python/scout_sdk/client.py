from __future__ import annotations

from dataclasses import dataclass
from typing import Any
from urllib.parse import quote

import httpx


@dataclass
class ScoutConfig:
    api_key: str
    base_url: str  # where your Scout.io API runs, for example https://api.example.com
    timeout: float = 60


class ScoutClient:
    """Asks chatbots and reads conversations with an API key.

    Keep the key on a server. A browser should use the widget, which needs no key.
    """

    def __init__(self, config: ScoutConfig, http: httpx.Client | None = None):
        self.config = config
        self._http = http or httpx.Client(timeout=config.timeout)
        self._tokens: dict[str, str] = {}  # session id -> token of that conversation

    def close(self) -> None:
        self._http.close()

    def _request(self, method: str, path: str, token: str | None = None, **kwargs) -> Any:
        headers = (
            {"Authorization": f"Bearer {token}"} if token else {"X-API-Key": self.config.api_key}
        )
        url = f"{self.config.base_url.rstrip('/')}/api/v1{path}"
        response = self._http.request(method, url, headers=headers, **kwargs)
        response.raise_for_status()
        return response.json()

    def send_message(
        self, chatbot_id: str, content: str, session_id: str | None = None
    ) -> dict[str, Any]:
        """Ask a question. Returns ``reply`` and ``session_id``.

        Pass the ``session_id`` back to continue. Only the client that started a
        conversation can continue it.
        """
        if session_id is None:
            started = self._request("POST", "/widget/sessions", json={"chatbot_id": chatbot_id})
            session_id = started["session_id"]
            self._tokens[session_id] = started["token"]
        elif session_id not in self._tokens:
            raise ValueError("This client did not start that conversation")
        return self._request(
            "POST",
            "/widget/messages",
            token=self._tokens[session_id],
            json={"content": content},
        )

    def get_history(self, session_id: str, limit: int = 200) -> list[dict[str, Any]]:
        """Up to ``limit`` (at most 200) messages of a conversation, oldest first."""
        path = f"/organizations/me/sessions/{quote(session_id, safe='')}/messages"
        return self._request("GET", path, params={"limit": limit})

    def search_knowledge(
        self, query: str, top_k: int = 5, chatbot_id: str | None = None
    ) -> list[dict[str, Any]]:
        """The passages the organization's sources hold for a query, best first."""
        params: dict[str, Any] = {"query": query, "top_k": top_k}
        if chatbot_id:
            params["chatbot_id"] = chatbot_id
        return self._request("GET", "/debug/retrieve", params=params)["results"]
