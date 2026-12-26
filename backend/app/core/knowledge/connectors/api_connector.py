import json

from app.core.knowledge.connectors.base import BaseKnowledgeConnector, ConnectorConfig
from app.core.knowledge.connectors.registry import ConnectorRegistry
from app.core.net import OutboundError, fetch


class APIConnector(BaseKnowledgeConnector):
    connector_type = "api"

    def validate(self, config: ConnectorConfig) -> bool:
        return bool(config.uri)

    def sync(self, config: ConnectorConfig) -> list[tuple[str, dict]]:
        method = str(config.config.get("method", "GET")).upper()
        if method not in ("GET", "POST"):
            raise OutboundError(f"Unsupported method {method}")
        response = fetch(
            config.uri,
            method=method,
            headers=config.config.get("headers") or {},
            json=(config.config.get("body") or {}) if method == "POST" else None,
        )
        try:
            data = json.loads(response.text)
        except ValueError as exc:
            raise OutboundError("The API did not return JSON") from exc

        if isinstance(data, list):
            return [(str(item), {}) for item in data]
        if isinstance(data, dict):
            return [("\n".join(f"{k}: {v}" for k, v in data.items()), {})]
        return [(str(data), {})]


ConnectorRegistry.register("api", APIConnector)
