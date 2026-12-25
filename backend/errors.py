"""API error types."""


class APIError(Exception):
    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message


class RateLimitError(APIError):
    def __init__(self):
        super().__init__(429, "rate_limited", "Too many requests. Slow down.")
