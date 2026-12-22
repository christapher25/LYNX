"""P-ENROL: single-use enrolment codes, the only way to a user's FIRST passkey (LEAD, 2026-12-16).

A code is 256 random bits, stored only as its SHA-256, bound to one user, short-lived (config.ENROLMENT_CODE_TTL_S) and spent by the request that begins the
ceremony. Issuing a code removes the user's earlier codes and any ceremony still open for them. Nothing here logs or stores a code."""
from __future__ import annotations

import hashlib
import secrets
from datetime import datetime, timedelta, timezone

from sqlalchemy import delete, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

import config
from api.privacy.userstore import AccountEvent, AppUser, AuthChallenge, DatabaseUnavailable, EnrolmentCode, PasskeyCredential

CODE_BYTES = 32
MAX_TTL_S = 24 * 3600
PURPOSE = "enrol"                                           # the challenge purpose: not interchangeable with "register" or "login"


class EnrolmentRefused(Exception):
    """No code can be issued for this user."""


def code_hash(code: str) -> str:
    return hashlib.sha256(code.encode("utf-8")).hexdigest()


def may_enrol(session: Session, user_id: str) -> bool:
    """An existing account, not waiting to be deleted, with no passkey yet. Anyone holding a passkey adds more from a signed-in session."""
    user = session.get(AppUser, user_id)
    if user is None or user.deletion_requested_at is not None:
        return False
    return session.execute(select(PasskeyCredential.id).where(PasskeyCredential.user_id == user_id)).first() is None


def issue_code(engine, user_id: str, *, ttl_s: int | None = None, clock=None) -> str:
    """The new code, in clear, for the caller to show once."""
    ttl_s = config.ENROLMENT_CODE_TTL_S if ttl_s is None else ttl_s
    if not 0 < ttl_s <= MAX_TTL_S:
        raise ValueError("an enrolment code lives 24 hours or less")
    now = (clock or (lambda: datetime.now(timezone.utc)))()
    code = secrets.token_urlsafe(CODE_BYTES)
    try:
        with Session(engine) as s, s.begin():
            if not may_enrol(s, user_id):
                raise EnrolmentRefused("no such account, or it is being deleted, or it already has a passkey")
            s.execute(delete(EnrolmentCode).where((EnrolmentCode.user_id == user_id) | (EnrolmentCode.expires_at <= now)))
            s.execute(delete(AuthChallenge).where(AuthChallenge.user_id == user_id, AuthChallenge.purpose == PURPOSE))
            s.add(EnrolmentCode(code_hash=code_hash(code), user_id=user_id, created_at=now, expires_at=now + timedelta(seconds=ttl_s)))
            s.add(AccountEvent(user_id=user_id, event="enrol_code_issued", actor="operator", at=now))
    except SQLAlchemyError:
        raise DatabaseUnavailable("the database refused the request (details withheld)") from None
    return code


def consume_code(engine, code: str, now: datetime) -> str | None:
    """The user the code belongs to, once. One DELETE decides: a used, expired or unknown code removes nothing."""
    digest = code_hash(code)
    with Session(engine) as s, s.begin():
        user_id = s.execute(select(EnrolmentCode.user_id).where(EnrolmentCode.code_hash == digest)).scalar()
        won = s.execute(delete(EnrolmentCode).where(EnrolmentCode.code_hash == digest, EnrolmentCode.expires_at > now)).rowcount == 1
    return user_id if won else None
