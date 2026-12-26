"""Cache keys that start with the organization, so one tenant can be purged."""

import hashlib


def cache_key(
    kind: str, organization_id: str, chatbot_id: str | None, variant: str, query: str
) -> str:
    """``variant`` stands for everything else the value depends on, such as policies."""
    raw = "\x1f".join((chatbot_id or "", variant, query.strip()))
    return f"{kind}:{organization_id}:{hashlib.sha256(raw.encode()).hexdigest()}"


def _scan(client, prefix: str):
    return client.scan_iter(match=f"{prefix}*", count=500)


def delete_prefix(client, prefix: str) -> int:
    if not client:
        return 0
    keys = list(_scan(client, prefix))
    return int(client.delete(*keys)) if keys else 0


def count_prefix(client, prefix: str) -> int:
    return sum(1 for _ in _scan(client, prefix)) if client else 0
