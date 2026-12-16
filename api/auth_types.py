"""R23-2c: the small types of the sign-in service. No database and no WebAuthn import here, so api.main can use them without loading the user store
(the user store is created and opened by the process that runs the app, never at import)."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

MAX_ACCESS_TTL_S = 15 * 60                      # AUTH-3: never more


class AuthRefused(Exception):
    """Sign-in, registration or refresh refused. The text is for the log, never for the client."""


@dataclass(frozen=True)
class Settings:
    rp_id: str
    origin: str
    rp_name: str
    challenge_ttl_s: int = 300
    access_ttl_s: int = MAX_ACCESS_TTL_S
    refresh_ttl_s: int = 30 * 24 * 3600

    def __post_init__(self):
        if not (0 < self.access_ttl_s <= MAX_ACCESS_TTL_S):
            raise ValueError("access tokens live 15 minutes or less")
        if not (0 < self.challenge_ttl_s <= 600):
            raise ValueError("a challenge lives 10 minutes or less")
        if not self.rp_id or not self.origin or not self.rp_name:
            raise ValueError("rp_id, origin and rp_name are required")


@dataclass(frozen=True)
class Principal:
    user_id: str
    tier: str
    session_id: str


@dataclass(frozen=True)
class TokenPair:
    access_token: str
    refresh_token: str
    access_expires_at: datetime
    refresh_expires_at: datetime


def settings_from_config() -> Settings:
    import config
    return Settings(rp_id=config.WEBAUTHN_RP_ID, origin=config.WEBAUTHN_ORIGIN, rp_name=config.WEBAUTHN_RP_NAME)
