"""R23-2c: passkey sign-in (AUTH-1), short-lived tokens with rotating refresh (AUTH-3) and a server-side session store (AUTH-4).

There is no password and no fallback anywhere. A user signs in with a discoverable passkey (user verification REQUIRED); the server never sees a biometric.
 - Challenges: 32 random bytes, stored only as a SHA-256 hash, single use (deleted by the one statement that consumes them, BEFORE the signature is checked,
   so a failed attempt burns it), short expiry, and bound to the purpose (register or login) and, for a registration, to the user. Origin and RP ID come
   from config (WEBAUTHN_ORIGIN, WEBAUTHN_RP_ID); the library checks both against the browser's client data.
 - Sign counter: a counter that does not rise is refused (both zero is allowed: some synced passkeys never count).
 - Tokens: access <= 15 minutes, refresh rotates on every use; presenting a used refresh token revokes the whole session (the family). Only SHA-256 hashes
   are stored. Every request reads the session row: revoking it takes effect on the next request (no cache).
Credentials live in the R23-1b user store tables (api/privacy/userstore.py). Every failure is an AuthRefused with a short reason for the log; the HTTP layer
sends one generic body."""
from __future__ import annotations

import hashlib
import json
import secrets
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from loguru import logger
from sqlalchemy import delete, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from webauthn import (generate_authentication_options, generate_registration_options, options_to_json, verify_authentication_response,
                      verify_registration_response)
from webauthn.helpers import base64url_to_bytes, bytes_to_base64url
from webauthn.helpers.structs import (AuthenticatorSelectionCriteria, PublicKeyCredentialDescriptor, ResidentKeyRequirement, UserVerificationRequirement)

from api.auth_types import MAX_ACCESS_TTL_S, AuthRefused, Principal, Settings, TokenPair  # noqa: F401
from api.privacy import enrolment
from api.privacy.userstore import (AppUser, AuthChallenge, AuthSession, AuthToken, PasskeyCredential, UserStore, as_utc,
                                   KeyShredFailed, UserNotFound)

UTC = timezone.utc
CHALLENGE_BYTES = 32


def _h(value: str | bytes) -> str:
    return hashlib.sha256(value if isinstance(value, bytes) else value.encode("utf-8")).hexdigest()


def _credential_dict(credential) -> dict:
    try:
        d = json.loads(credential) if isinstance(credential, (str, bytes)) else credential
    except ValueError:
        raise AuthRefused("credential is not JSON") from None
    if not isinstance(d, dict) or not isinstance(d.get("id"), str) or not isinstance(d.get("response"), dict):
        raise AuthRefused("credential has the wrong shape")
    try:
        d["id"].encode("utf-8")                              # a lone surrogate would fail inside the database driver
    except UnicodeEncodeError:
        raise AuthRefused("credential id is not text") from None
    return d


def _challenge_of(d: dict) -> bytes:
    """The challenge the browser signed, from its client data. The server only trusts it after it finds (and consumes) its own record of it."""
    try:
        raw = base64url_to_bytes(d["response"]["clientDataJSON"])
        return base64url_to_bytes(json.loads(raw)["challenge"])
    except (KeyError, ValueError, TypeError):
        raise AuthRefused("client data has no readable challenge") from None


class AuthService:
    def __init__(self, store: UserStore, settings: Settings, *, clock=None):
        self.store, self.engine, self.vault, self.s = store, store.engine, store.vault, settings
        self.clock = clock or (lambda: datetime.now(UTC))

    # ------------------------------------------------------------------------------------------------ challenges
    def _issue_challenge(self, purpose: str, user_id: str | None) -> bytes:
        ch = secrets.token_bytes(CHALLENGE_BYTES)
        with Session(self.engine) as s, s.begin():
            s.execute(delete(AuthChallenge).where(AuthChallenge.expires_at <= self.clock()))          # housekeeping: expired ones go
            s.add(AuthChallenge(challenge_hash=_h(ch), purpose=purpose, user_id=user_id, expires_at=self.clock() + timedelta(seconds=self.s.challenge_ttl_s)))
        return ch

    def _consume_challenge(self, challenge: bytes, purpose: str, user_id: str | None) -> None:
        """One DELETE statement: it finds the live record and removes it, or removes nothing. Used, expired, unknown or wrongly bound -> refused."""
        with Session(self.engine) as s, s.begin():
            q = delete(AuthChallenge).where(AuthChallenge.challenge_hash == _h(challenge), AuthChallenge.purpose == purpose,
                                            AuthChallenge.expires_at > self.clock())
            q = q.where(AuthChallenge.user_id == user_id) if user_id is not None else q.where(AuthChallenge.user_id.is_(None))
            if s.execute(q).rowcount != 1:
                raise AuthRefused("challenge is unknown, used, expired or not for this request")

    # ------------------------------------------------------------------------------------------------ registration
    def begin_registration(self, user_id: str) -> str:
        """Options (JSON text) for adding a passkey to an existing account. The caller has already proved the user may do this (a live session, or a
        single-use enrolment/recovery code in a later task)."""
        with Session(self.engine) as s:
            if s.get(AppUser, user_id) is None:
                raise AuthRefused("no such user")
            held = [PublicKeyCredentialDescriptor(id=base64url_to_bytes(c)) for c in
                    s.execute(select(PasskeyCredential.credential_id).where(PasskeyCredential.user_id == user_id)).scalars()]
        return self._registration_options(user_id, "register", held)

    def _registration_options(self, user_id: str, purpose: str, held: list) -> str:
        opts = generate_registration_options(
            rp_id=self.s.rp_id, rp_name=self.s.rp_name, user_id=user_id.encode("utf-8"), user_name=user_id, user_display_name="LYNX user",
            challenge=self._issue_challenge(purpose, user_id), exclude_credentials=held,
            authenticator_selection=AuthenticatorSelectionCriteria(resident_key=ResidentKeyRequirement.REQUIRED,
                                                                   user_verification=UserVerificationRequirement.REQUIRED))
        return options_to_json(opts)

    def finish_registration(self, user_id: str, credential, device_label: str) -> str:
        """Verifies the attestation and stores the credential; returns its id. A credential id that anyone already holds is refused."""
        d = self._checked_registration(credential, device_label)
        self._consume_challenge(_challenge_of(d), "register", user_id)
        v = self._verify_registration(d)
        try:
            with Session(self.engine) as s, s.begin():
                return self._store_credential(s, user_id, v, device_label)
        except IntegrityError:
            raise AuthRefused("this credential is already registered") from None

    def _checked_registration(self, credential, device_label: str) -> dict:
        if not isinstance(device_label, str) or not device_label.strip() or len(device_label) > 200:
            raise AuthRefused("device label must be 1 to 200 characters")
        return _credential_dict(credential)

    def _verify_registration(self, d: dict):
        try:
            v = verify_registration_response(credential=d, expected_challenge=_challenge_of(d), expected_rp_id=self.s.rp_id,
                                             expected_origin=self.s.origin, require_user_verification=True)
        except Exception as exc:                                                                      # the library's own exception types: all are a refusal
            raise AuthRefused(f"registration did not verify ({type(exc).__name__})") from None
        return v

    def _store_credential(self, s: Session, user_id: str, v, device_label: str) -> str:
        cid = bytes_to_base64url(v.credential_id)
        if s.get(AppUser, user_id) is None:
            raise AuthRefused("no such user")
        if s.execute(select(PasskeyCredential.id).where(PasskeyCredential.credential_id == cid)).first() is not None:
            raise AuthRefused("this credential is already registered")
        s.add(PasskeyCredential(user_id=user_id, credential_id=cid, public_key=bytes_to_base64url(v.credential_public_key), sign_count=int(v.sign_count),
                                device_label=self.vault.encrypt_for(user_id, "device_label", device_label.strip()), created_at=self.clock()))
        return cid

    # ------------------------------------------------------------------------------------------------ first passkey (P-ENROL): a code instead of a session
    def begin_enrolment(self, code: str) -> str:
        """Spends the code and returns the registration options. The browser then holds the only proof: this ceremony's challenge."""
        user_id = enrolment.consume_code(self.engine, code, self.clock())
        if user_id is not None:
            with Session(self.engine) as s:
                if not enrolment.may_enrol(s, user_id):
                    user_id = None
        if user_id is None:
            raise AuthRefused("enrolment refused")                        # one reason for every case, in the log too
        return self._registration_options(user_id, enrolment.PURPOSE, [])

    def finish_enrolment(self, credential, device_label: str) -> TokenPair:
        d = self._checked_registration(credential, device_label)
        challenge = _challenge_of(d)
        with Session(self.engine) as s:
            user_id = s.execute(select(AuthChallenge.user_id).where(AuthChallenge.challenge_hash == _h(challenge),
                                                                    AuthChallenge.purpose == enrolment.PURPOSE)).scalar()
        if user_id is None:
            raise AuthRefused("enrolment refused")
        self._consume_challenge(challenge, enrolment.PURPOSE, user_id)
        v = self._verify_registration(d)
        try:
            with Session(self.engine) as s, s.begin():
                # two ceremonies can be open for one user: the second waits here and then sees the first one's passkey
                s.execute(select(AppUser.id).where(AppUser.id == user_id).with_for_update())
                if not enrolment.may_enrol(s, user_id):
                    raise AuthRefused("enrolment refused")
                self._store_credential(s, user_id, v, device_label)
                return self._new_session(s, user_id)
        except IntegrityError:
            raise AuthRefused("this credential is already registered") from None

    # ------------------------------------------------------------------------------------------------ sign-in
    def begin_login(self) -> str:
        opts = generate_authentication_options(rp_id=self.s.rp_id, challenge=self._issue_challenge("login", None),
                                               user_verification=UserVerificationRequirement.REQUIRED)
        return options_to_json(opts)

    def _verify_assertion(self, credential, purpose: str, bound_user: str | None) -> tuple[str, int, int, int]:
        """A passkey assertion over a challenge of this purpose: (the credential's user, its row id, the old count, the new count)."""
        d = _credential_dict(credential)
        challenge = _challenge_of(d)
        self._consume_challenge(challenge, purpose, bound_user)
        with Session(self.engine) as s:
            row = s.execute(select(PasskeyCredential).where(PasskeyCredential.credential_id == d["id"])).scalar_one_or_none()
            if row is None:
                raise AuthRefused("unknown credential")
            user_id, pub, count, rid = row.user_id, base64url_to_bytes(row.public_key), int(row.sign_count), row.id
        handle = d["response"].get("userHandle")
        if handle:
            try:
                if base64url_to_bytes(handle).decode("utf-8") != user_id:
                    raise AuthRefused("user handle does not match the credential")
            except (ValueError, UnicodeDecodeError):
                raise AuthRefused("user handle is unreadable") from None
        try:
            v = verify_authentication_response(credential=d, expected_challenge=challenge, expected_rp_id=self.s.rp_id, expected_origin=self.s.origin,
                                               credential_public_key=pub, credential_current_sign_count=count, require_user_verification=True)
        except Exception as exc:
            raise AuthRefused(f"assertion did not verify ({type(exc).__name__})") from None
        new = int(v.new_sign_count)
        if (count or new) and new <= count:                                   # both zero: an authenticator that never counts; anything else must rise
            raise AuthRefused("sign counter did not increase (cloned authenticator?)")
        return user_id, rid, count, new

    def finish_login(self, credential) -> TokenPair:
        user_id, rid, count, new = self._verify_assertion(credential, "login", None)
        with Session(self.engine) as s, s.begin():
            if s.execute(update(PasskeyCredential).where(PasskeyCredential.id == rid, PasskeyCredential.sign_count == count)
                         .values(sign_count=new, last_used_at=self.clock())).rowcount != 1:
                raise AuthRefused("sign counter changed during sign-in")        # two sign-ins at once: one of them loses
            if s.get(AppUser, user_id) is None:
                raise AuthRefused("no such user")
            return self._new_session(s, user_id)

    # ------------------------------------------------------------------------------------------------ account deletion (ACCOUNT-1)
    def begin_deletion(self, user_id: str) -> str:
        """Options for the fresh passkey check before an account is deleted: a challenge of its own purpose, bound to this user."""
        with Session(self.engine) as s:
            held = [PublicKeyCredentialDescriptor(id=base64url_to_bytes(c)) for c in
                    s.execute(select(PasskeyCredential.credential_id).where(PasskeyCredential.user_id == user_id)).scalars()]
        opts = generate_authentication_options(rp_id=self.s.rp_id, challenge=self._issue_challenge("delete_account", user_id),
                                               allow_credentials=held, user_verification=UserVerificationRequirement.REQUIRED)
        return options_to_json(opts)

    def confirm_deletion(self, user_id: str, credential) -> None:
        """Deletes the account at once, only on an assertion by one of this user's own passkeys over this user's deletion challenge."""
        owner, *_ = self._verify_assertion(credential, "delete_account", user_id)
        if owner != user_id:
            raise AuthRefused("the passkey belongs to another account")
        try:
            self.store.delete_user(user_id, actor="user")
        except UserNotFound:
            raise AuthRefused("no such user") from None
        except KeyShredFailed:                                                # the account is gone; the purge removes the key, and it is logged
            pass

    # ------------------------------------------------------------------------------------------------ the user's own data (ACCOUNT-1)
    def export_account(self, user_id: str) -> dict:
        """Everything held about this user: the registered fields, the consent records, the account events and the passkeys."""
        try:
            return {**self.store.export_user(user_id), "passkeys": self.list_credentials(user_id)}
        except UserNotFound:                                                  # deleted between the token check and here
            raise AuthRefused("no such user") from None

    def give_consent(self, user_id: str, what: str, version: str) -> None:
        """One open record per (what, version): saying yes again adds nothing."""
        held = self.export_account(user_id)["consent"]
        if not any(c["what"] == what and c["version"] == version and c["withdrawn_at"] is None for c in held):
            self.store.record_consent(user_id, what, version)

    def withdraw_consent(self, user_id: str, what: str) -> None:
        try:
            self.store.withdraw_consent(user_id, what)
        except UserNotFound:
            raise AuthRefused("no such user") from None

    # ------------------------------------------------------------------------------------------------ tokens
    def _new_session(self, s: Session, user_id: str) -> TokenPair:
        sid = str(uuid.uuid4())
        s.add(AuthSession(id=sid, user_id=user_id, created_at=self.clock()))
        s.flush()
        return self._issue_tokens(s, sid)

    def _issue_tokens(self, s: Session, session_id: str) -> TokenPair:
        now = self.clock()
        access, refresh = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
        a_exp, r_exp = now + timedelta(seconds=self.s.access_ttl_s), now + timedelta(seconds=self.s.refresh_ttl_s)
        s.add(AuthToken(token_hash=_h(access), session_id=session_id, kind="access", expires_at=a_exp, used=False))
        s.add(AuthToken(token_hash=_h(refresh), session_id=session_id, kind="refresh", expires_at=r_exp, used=False))
        return TokenPair(access, refresh, a_exp, r_exp)

    def _revoke(self, s: Session, session_id: str, reason: str) -> None:
        s.execute(update(AuthSession).where(AuthSession.id == session_id, AuthSession.revoked_at.is_(None)).values(revoked_at=self.clock(), revoked_reason=reason))

    def authenticate(self, access_token: str | None) -> Principal | None:
        """The user behind a live access token, or None. Reads the session row on every call: a revoked session is refused at once."""
        if not access_token:
            return None
        with Session(self.engine) as s:
            tok = s.get(AuthToken, _h(access_token))
            if tok is None or tok.kind != "access" or as_utc(tok.expires_at) <= self.clock():
                return None
            sess = s.get(AuthSession, tok.session_id)
            if sess is None or sess.revoked_at is not None:
                return None
            user = s.get(AppUser, sess.user_id)
            if user is None:
                return None
            return Principal(user_id=user.id, tier=user.tier, session_id=sess.id)

    def refresh(self, refresh_token: str) -> TokenPair:
        """Rotation: the old refresh token is spent and a new pair is issued. A SPENT token presented again means it leaked: the session dies."""
        reused = None
        with Session(self.engine) as s, s.begin():
            tok = s.get(AuthToken, _h(refresh_token)) if refresh_token else None
            if tok is None or tok.kind != "refresh":
                raise AuthRefused("unknown refresh token")
            sess = s.get(AuthSession, tok.session_id)
            if sess is None or sess.revoked_at is not None:
                raise AuthRefused("session is revoked")
            if as_utc(tok.expires_at) <= self.clock():
                raise AuthRefused("refresh token expired")
            won = s.execute(update(AuthToken).where(AuthToken.token_hash == tok.token_hash, AuthToken.used.is_(False)).values(used=True)).rowcount == 1
            if won:
                return self._issue_tokens(s, tok.session_id)
            reused = tok.session_id
        with Session(self.engine) as s, s.begin():                              # outside the failed transaction, so the revocation is committed
            self._revoke(s, reused, "refresh_reuse")
        logger.warning("refresh token reuse: session {} revoked", reused)
        raise AuthRefused("refresh token was already used; the session is revoked")

    def list_credentials(self, user_id: str) -> list[dict]:
        """The user's own passkeys: an id, the device label (decrypted with the user's own key) and when it was added and last used."""
        with Session(self.engine) as s:
            rows = s.execute(select(PasskeyCredential).where(PasskeyCredential.user_id == user_id).order_by(PasskeyCredential.id)).scalars().all()
            return [{"credential_id": r.credential_id, "device_label": self.vault.decrypt_for(user_id, "device_label", r.device_label),
                     "created_at": as_utc(r.created_at).isoformat(), "last_used_at": as_utc(r.last_used_at).isoformat() if r.last_used_at else None}
                    for r in rows]

    def logout(self, access_token: str) -> bool:
        p = self.authenticate(access_token)
        if p is None:
            return False
        with Session(self.engine) as s, s.begin():
            self._revoke(s, p.session_id, "logout")
        return True

    def revoke_all(self, user_id: str, reason: str = "revoked") -> int:
        with Session(self.engine) as s, s.begin():
            ids = list(s.execute(select(AuthSession.id).where(AuthSession.user_id == user_id, AuthSession.revoked_at.is_(None))).scalars())
            for sid in ids:
                self._revoke(s, sid, reason)
        return len(ids)


def build_default_service() -> "AuthService | None":
    """The service the app uses when none is injected. It exists ONLY when the RP ID, the origin and the RP name are all configured (environment, through
    config.py; no defaults in code); otherwise None and sign-in answers 503. Never a partial service: any missing piece (database URL, key store, master key)
    raises nothing here but returns None after logging WHICH KIND of failure, not its text."""
    import os
    import config
    from api.privacy import userstore
    if not all((os.environ.get(n) or "").strip() for n in ("WEBAUTHN_RP_ID", "WEBAUTHN_ORIGIN", "WEBAUTHN_RP_NAME")):
        return None
    try:
        from api.auth_types import settings_from_config
        settings = settings_from_config()
        store = userstore.UserStore(userstore.make_engine(), userstore._open_vault())
        return AuthService(store, settings)
    except Exception as exc:                                                  # noqa: BLE001 - configuration, database or key-store problem: fail closed
        logger.error("sign-in is configured but the service could not be built ({}); sign-in stays unavailable", type(exc).__name__)
        return None
