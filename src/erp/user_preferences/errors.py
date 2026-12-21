"""Application errors shared by the settings API and module admission."""


class UserPreferencesError(Exception):
    def __init__(self, status: int, code: str, message: str, *, proof_reason: str | None = None):
        self.proof_reason = proof_reason
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message
