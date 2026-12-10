"""Errors shared by the dispatcher and all public API shapes."""


class RouterError(Exception):
    def __init__(self, status: int, code: str, message: str, retryable: bool = False) -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message
        self.retryable = retryable


class _FixedError(RouterError):
    status: int
    code: str
    retryable = False

    def __init__(self, message: str) -> None:
        super().__init__(self.status, self.code, message, self.retryable)


class Unauthorized(_FixedError):
    status = 401
    code = "unauthorized"


class ModelNotInSlot(_FixedError):
    status = 404
    code = "model_not_found"


class NotFound(_FixedError):
    status = 404
    code = "not_found"


class Conflict(_FixedError):
    status = 409
    code = "conflict"


class Invalid(_FixedError):
    status = 422
    code = "invalid_request"


class SlotUnavailable(_FixedError):
    status = 503
    code = "slot_unavailable"


class BackendUnavailable(_FixedError):
    status = 502
    code = "backend_unavailable"
    retryable = True


class BackendBusy(_FixedError):
    status = 503
    code = "backend_busy"
    retryable = True


class BackendRejected(RouterError):
    def __init__(self, status: int, message: str) -> None:
        super().__init__(status, "backend_rejected", message)


class AllBackendsFailed(RouterError):
    def __init__(self, message: str, all_busy: bool = False) -> None:
        super().__init__(503 if all_busy else 502, "all_backends_failed", message)
