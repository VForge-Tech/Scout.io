"""How many answers one process writes at the same time.

Each answer holds a server thread while it waits for the model. Without a limit,
a slow provider takes all threads (40 by default), and sign-in and health checks
wait with it. The share per organization keeps one busy tenant from taking all.
"""

import threading
from collections import Counter
from collections.abc import Iterator
from contextlib import contextmanager

from app.core.ai.errors import AIBusyError
from app.core.config import get_settings
from app.core.metrics import ANSWERS_REFUSED

_lock = threading.Lock()
_active: Counter[str] = Counter()


@contextmanager
def answer_slot(organization_id) -> Iterator[None]:
    settings, owner = get_settings(), str(organization_id)
    with _lock:
        full = (
            _active.total() >= settings.max_concurrent_answers
            or _active[owner] >= settings.max_concurrent_answers_per_org
        )
        if not full:
            _active[owner] += 1
    if full:
        ANSWERS_REFUSED.inc()
        raise AIBusyError("Many questions are being answered right now. Try again in a few seconds.", 5)
    try:
        yield
    finally:
        with _lock:
            _active[owner] -= 1
            if not _active[owner]:
                del _active[owner]
