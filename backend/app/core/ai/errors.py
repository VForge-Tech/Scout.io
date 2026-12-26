"""Why no answer can be given now. The messages are safe to show to anyone."""


class AIError(Exception):
    code = "unavailable"

    def __init__(self, message: str, retry_after: int):
        super().__init__(message)
        self.retry_after = retry_after


class AIBudgetError(AIError):
    """A spending limit is reached or cannot be checked."""

    code = "ai_budget"


class AIBusyError(AIError):
    """Too many answers are being written at the moment."""

    code = "busy"


class AIUnavailableError(AIError):
    """Models or the knowledge base cannot be reached."""

    def __init__(
        self,
        message: str = "The assistant cannot answer at the moment. Try again in a minute.",
        retry_after: int = 30,
    ):
        super().__init__(message, retry_after)
