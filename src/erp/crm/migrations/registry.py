from __future__ import annotations

from metatables.migrations import build_metatable_model_registry
from src.erp.crm.metatables import MODELS

from .google_oauth import GoogleOAuthAttempt, GoogleOAuthConnection


def metatable_provider_models() -> list[type]:
    return build_metatable_model_registry(
        MODELS.values(), (GoogleOAuthAttempt, GoogleOAuthConnection),
    )


__all__ = ["metatable_provider_models"]
