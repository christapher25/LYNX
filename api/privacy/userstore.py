"""R23-1b (SEC-DATA part 2): the user store on SQLAlchemy 2.x, consent, export, deletion with crypto-shred, accounting retention and the purge job.

    python -m api.privacy.userstore create-tables --url-from-config     # creates only the tables that are missing; never drops or alters
    python -m api.privacy.userstore purge --log-dir DIR                  # accounts 30 days after the deletion request, logs older than 90 days

Personal data lives only in the three registered fields, always in the Vault's stored (ciphertext) form, under the user's OWN data key. That key is
wrapped by the master key and kept in the Vault's key store, never in the database; deleting it makes every copy of the user's values (a database dump
included) unreadable. Consent records and the payment reference are kept for config.ACCOUNTING_RETENTION_YEARS after a deletion, in `accounting_record`
(pseudonymous user id, kind, value, retained_until, created_at: no email, no blind index, no device label); the payment reference is re-encrypted under
the current version key, so rotation reaches it. With the retention unset the rows keep a NULL `retained_until` and are never purged.
The URL comes only from config.DATABASE_URL and is never printed; the tables are never created at app start. Queries use SQLAlchemy statements with bound
parameters only."""
from __future__ import annotations

import argparse
import json
import re
import sys
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

from loguru import logger
from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, String, Text, create_engine, delete, inspect, select
from sqlalchemy.engine import make_url
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column

import config
from api.privacy import crypto
from api.privacy.register import PERSONAL_FIELDS

UTC = timezone.utc
TIERS = ("lite", "pro", "max")
ACCOUNT_PURGE_DAYS = 30                       # an account is purged this long after its deletion request
LOG_PURGE_DAYS = 90                           # log files older than this are deleted
REPO_ROOT = Path(__file__).resolve().parents[2]
LOG_NAME = re.compile(r"\.log(\.\d+)?$")        # x.log and the rotated x.log.1, nothing else


class UserNotFound(Exception):
    pass


class DuplicateEmail(Exception):
    pass


class PurgeRefused(Exception):
    pass


class RetentionNotConfigured(Exception):
    pass


class KeyShredFailed(Exception):
    """The account is gone but its data key could not be removed from the Vault; the next purge shreds it."""


class DatabaseUnavailable(Exception):
    """A database failure with the details withheld: a driver message can carry the host, the user name or more."""


def as_utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def _iso(value: datetime | None) -> str | None:
    return as_utc(value).isoformat() if value is not None else None


def _add_years(moment: datetime, years: int) -> datetime:
    try:
        return moment.replace(year=moment.year + years)
    except ValueError:                                                      # 29 February -> 1 March
        return moment.replace(year=moment.year + years, month=3, day=1)


# ------------------------------------------------------------------------------------------------------------------ models
class Base(DeclarativeBase):
    pass


class AppUser(Base):
    __tablename__ = "app_user"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)                                 # random UUID
    email: Mapped[str] = mapped_column(Text)                                                      # ciphertext (the user's own key)
    email_idx: Mapped[str] = mapped_column(String(64), unique=True)                               # blind index (HMAC), hex
    device_label: Mapped[str] = mapped_column(Text)                                               # ciphertext
    payment_reference: Mapped[str | None] = mapped_column(Text, nullable=True)                    # ciphertext
    tier: Mapped[str] = mapped_column(String(16))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    deletion_requested_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class ConsentRecord(Base):
    __tablename__ = "consent_record"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("app_user.id"), index=True)
    what: Mapped[str] = mapped_column(String(64))
    version: Mapped[str] = mapped_column(String(32))
    given_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    withdrawn_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class AccountEvent(Base):
    """The DATA-7 audit trail. It carries no personal value, and it survives every deletion and purge."""
    __tablename__ = "account_event"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[str] = mapped_column(String(36), index=True)
    event: Mapped[str] = mapped_column(String(32))
    actor: Mapped[str] = mapped_column(String(16))
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class PasskeyCredential(Base):
    """R23-2c (AUTH-1): one passkey. The public key is not personal data; the device label is (ciphertext under the user's own key)."""
    __tablename__ = "passkey_credential"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("app_user.id"), index=True)
    credential_id: Mapped[str] = mapped_column(String(512), unique=True)                          # base64url; one credential belongs to ONE user
    public_key: Mapped[str] = mapped_column(Text)                                                 # base64url COSE key
    sign_count: Mapped[int] = mapped_column(Integer)
    device_label: Mapped[str] = mapped_column(Text)                                               # ciphertext
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class AuthChallenge(Base):
    """A WebAuthn challenge, kept server-side: single-use (deleted when consumed) with a short expiry. Only the SHA-256 of the challenge is stored."""
    __tablename__ = "auth_challenge"
    challenge_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    purpose: Mapped[str] = mapped_column(String(16))                                              # register | login | delete_account
    user_id: Mapped[str | None] = mapped_column(String(36), nullable=True)                        # set for a registration, None for a login
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class AuthSession(Base):
    """AUTH-4: the server-side session (and the refresh-token family). Revoked = refused on the very next request; nothing is cached."""
    __tablename__ = "auth_session"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("app_user.id"), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revoked_reason: Mapped[str | None] = mapped_column(String(32), nullable=True)


class AuthToken(Base):
    """AUTH-3: access (<= 15 minutes) and refresh tokens, as SHA-256 hashes only (DATA-5). A refresh token is used once; presenting a used one revokes
    the session."""
    __tablename__ = "auth_token"
    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    session_id: Mapped[str] = mapped_column(String(36), ForeignKey("auth_session.id"), index=True)
    kind: Mapped[str] = mapped_column(String(8))                                                  # access | refresh
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    used: Mapped[bool] = mapped_column(Boolean, default=False)


class EnrolmentCode(Base):
    """P-ENROL: a single-use code for a user's first passkey, as its SHA-256 only (api/privacy/enrolment.py)."""
    __tablename__ = "enrolment_code"
    code_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("app_user.id"), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class AccountingRecord(Base):
    """What must outlive an account for the statutory accounting period. No email, no blind index, no device label."""
    __tablename__ = "accounting_record"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[str] = mapped_column(String(36), index=True)                                 # the pseudonymous id; its key is gone
    kind: Mapped[str] = mapped_column(String(24))                                                # consent | payment_reference
    value: Mapped[str] = mapped_column(Text)                                                     # a version-key ciphertext, or a consent entry (JSON)
    retained_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)     # NULL: retention was not configured
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


# ------------------------------------------------------------------------------------------------------------------ connection and tables
def make_engine(url: str | None = None):
    """The engine for `url`, or for config.DATABASE_URL (the only source in production). An unusable URL never appears in the error."""
    try:
        parsed = make_url(url if url is not None else config.DATABASE_URL)
        if parsed.drivername == "postgresql":                                  # SQLAlchemy 2.1 would pick psycopg 3; the driver here is psycopg2 only
            parsed = parsed.set(drivername="postgresql+psycopg2")
        return create_engine(parsed, hide_parameters=True)                     # an error text must not carry the bound values (blind index, ciphertext)
    except RuntimeError:
        raise                                                                  # config's own message names the variable only
    except Exception:
        raise DatabaseUnavailable("the database URL is not usable (details withheld)") from None


def _schema_of(engine) -> str | None:
    return (engine.get_execution_options().get("schema_translate_map") or {}).get(None)


def create_tables(engine) -> list[str]:
    """Creates the tables that are missing and returns their names (sorted). Existing tables are left exactly as they are."""
    try:
        with engine.connect() as conn:
            have = {t for t in Base.metadata.tables if inspect(conn).has_table(t, schema=_schema_of(engine))}
        missing = sorted(set(Base.metadata.tables) - have)
        Base.metadata.create_all(engine, checkfirst=True)
        return missing
    except SQLAlchemyError:
        raise DatabaseUnavailable("the database could not be reached or refused the request (details withheld)") from None


# ------------------------------------------------------------------------------------------------------------------ the store
class UserStore:
    def __init__(self, engine, vault: crypto.Vault, *, clock=None):
        self.engine = engine
        self.vault = vault
        self.clock = clock or (lambda: datetime.now(UTC))

    # ---- helpers
    def _write_event(self, session: Session, user_id: str, event: str, actor: str, at: datetime | None = None) -> None:
        session.add(AccountEvent(user_id=user_id, event=event, actor=actor, at=at or self.clock()))

    def _get(self, session: Session, user_id: str) -> AppUser:
        user = session.get(AppUser, user_id)
        if user is None:
            raise UserNotFound("user not found")
        return user

    # ---- accounts
    def create_user(self, email: str, device_label: str, payment_reference: str | None = None, tier: str = "lite") -> str:
        if not isinstance(email, str) or not email.strip() or len(email) > 320:
            raise ValueError("email must be a non-empty string of at most 320 characters")
        if not isinstance(device_label, str) or not device_label.strip() or len(device_label) > 200:
            raise ValueError("device_label must be a non-empty string of at most 200 characters")
        if payment_reference is not None and (not isinstance(payment_reference, str) or not payment_reference.strip() or len(payment_reference) > 200):
            raise ValueError("payment_reference must be a non-empty string of at most 200 characters")
        if tier not in TIERS:
            raise ValueError("tier must be one of " + ", ".join(TIERS))
        idx = self.vault.blind_index(email)
        with Session(self.engine) as s:
            if s.execute(select(AppUser.id).where(AppUser.email_idx == idx)).first() is not None:
                raise DuplicateEmail("an account with this email already exists")
        user_id = str(uuid.uuid4())
        self.vault.create_user_key(user_id)
        try:
            with Session(self.engine) as s, s.begin():
                s.add(AppUser(id=user_id, email=self.vault.encrypt_for(user_id, "email", email.strip()), email_idx=idx,
                              device_label=self.vault.encrypt_for(user_id, "device_label", device_label),
                              payment_reference=(self.vault.encrypt_for(user_id, "payment_reference", payment_reference)
                                                 if payment_reference is not None else None),
                              tier=tier, created_at=self.clock(), deletion_requested_at=None))
                s.flush()
                self._write_event(s, user_id, "created", "user")
        except IntegrityError:                                                  # a concurrent duplicate
            self.vault.delete_user_key(user_id)
            raise DuplicateEmail("an account with this email already exists") from None
        except BaseException:
            self.vault.delete_user_key(user_id)
            raise
        return user_id

    def find_by_email(self, email: str) -> str | None:
        """By the blind index only: nothing is decrypted."""
        with Session(self.engine) as s:
            return s.execute(select(AppUser.id).where(AppUser.email_idx == self.vault.blind_index(email))).scalar()

    # ---- consent
    def record_consent(self, user_id: str, what: str, version: str) -> None:
        with Session(self.engine) as s, s.begin():
            self._get(s, user_id)
            now = self.clock()
            s.add(ConsentRecord(user_id=user_id, what=what, version=version, given_at=now, withdrawn_at=None))
            self._write_event(s, user_id, "consent_given", "user", now)

    def withdraw_consent(self, user_id: str, what: str) -> None:
        with Session(self.engine) as s, s.begin():
            self._get(s, user_id)
            now = self.clock()
            rows = s.execute(select(ConsentRecord).where(ConsentRecord.user_id == user_id, ConsentRecord.what == what,
                                                         ConsentRecord.withdrawn_at.is_(None))).scalars().all()
            for r in rows:
                r.withdrawn_at = now
            self._write_event(s, user_id, "consent_withdrawn", "user", now)

    # ---- export
    def export_user(self, user_id: str) -> dict:
        """Every registered field (decrypted), the consent records and the account events. Changes nothing."""
        with Session(self.engine) as s:
            u = self._get(s, user_id)
            user = dict(id=u.id, tier=u.tier, created_at=_iso(u.created_at), deletion_requested_at=_iso(u.deletion_requested_at))
            for field in PERSONAL_FIELDS:
                stored = getattr(u, field)
                user[field] = self.vault.decrypt_for(user_id, field, stored) if stored is not None else None
            consent = [dict(what=c.what, version=c.version, given_at=_iso(c.given_at), withdrawn_at=_iso(c.withdrawn_at))
                       for c in s.execute(select(ConsentRecord).where(ConsentRecord.user_id == user_id).order_by(ConsentRecord.id)).scalars()]
            events = [dict(event=e.event, actor=e.actor, at=_iso(e.at))
                      for e in s.execute(select(AccountEvent).where(AccountEvent.user_id == user_id).order_by(AccountEvent.id)).scalars()]
        return dict(user=user, consent=consent, events=events)

    # ---- deletion
    def request_deletion(self, user_id: str, actor: str = "user") -> None:
        with Session(self.engine) as s, s.begin():
            u = self._get(s, user_id)
            if u.deletion_requested_at is None:                                 # the first request counts; asking again does not restart the 30 days
                u.deletion_requested_at = self.clock()
                self._write_event(s, user_id, "deletion_requested", actor)

    def delete_user(self, user_id: str, actor: str = "user", *, now: datetime | None = None) -> None:
        """Hard-deletes the account and its consent records, keeps what the accounting rule needs in `accounting_record`, writes one audit event without a
        personal value, and only after the database commit removes the user's data key from the Vault (the crypto-shred)."""
        now = now or self.clock()
        years = config.ACCOUNTING_RETENTION_YEARS
        until = _add_years(now, years) if years else None
        with Session(self.engine) as s, s.begin():
            u = self._get(s, user_id)
            if u.payment_reference is not None:
                payment = self.vault.decrypt_for(user_id, "payment_reference", u.payment_reference)
                s.add(AccountingRecord(user_id=user_id, kind="payment_reference", value=self.vault.encrypt("payment_reference", payment),
                                       retained_until=until, created_at=now))
            for c in s.execute(select(ConsentRecord).where(ConsentRecord.user_id == user_id).order_by(ConsentRecord.id)).scalars():
                entry = json.dumps(dict(what=c.what, version=c.version, given_at=_iso(c.given_at), withdrawn_at=_iso(c.withdrawn_at)), sort_keys=True)
                s.add(AccountingRecord(user_id=user_id, kind="consent", value=entry, retained_until=until, created_at=now))
            s.flush()
            s.execute(delete(ConsentRecord).where(ConsentRecord.user_id == user_id))
            sessions = select(AuthSession.id).where(AuthSession.user_id == user_id)
            s.execute(delete(AuthToken).where(AuthToken.session_id.in_(sessions)))
            s.execute(delete(AuthSession).where(AuthSession.user_id == user_id))
            s.execute(delete(AuthChallenge).where(AuthChallenge.user_id == user_id))
            s.execute(delete(PasskeyCredential).where(PasskeyCredential.user_id == user_id))
            s.execute(delete(EnrolmentCode).where(EnrolmentCode.user_id == user_id))
            s.execute(delete(AppUser).where(AppUser.id == user_id))
            self._write_event(s, user_id, "deleted", actor, now)
        try:
            self.vault.delete_user_key(user_id)
        except Exception:
            logger.error("the data key of user {} could not be removed after the account was deleted; the next purge removes it", user_id)    # the id only
            raise KeyShredFailed("the user key could not be removed; the purge removes it") from None

    # ---- what is retained
    def retained(self, user_id: str) -> dict:
        out = dict(payment_reference=None, consent=[])
        with Session(self.engine) as s:
            for r in s.execute(select(AccountingRecord).where(AccountingRecord.user_id == user_id).order_by(AccountingRecord.id)).scalars():
                if r.kind == "payment_reference":
                    out["payment_reference"] = self.vault.decrypt("payment_reference", r.value)
                else:
                    out["consent"].append(json.loads(r.value))
        return out

    # ---- key rotation reaches the retained values
    def stored_values(self) -> list[str]:
        """The version-key ciphertexts in this database (the retained payment references); the users' own-key values do not depend on a version key."""
        with Session(self.engine) as s:
            return list(s.execute(select(AccountingRecord.value).where(AccountingRecord.kind == "payment_reference")).scalars())

    def key_ids_in_use(self) -> set[str]:
        return {crypto.Vault.key_id_of(v) for v in self.stored_values()}

    def rotate(self) -> int:
        """Re-encrypts every retained payment reference not already under the active key; returns how many (0 on a second run)."""
        active, n = self.vault.active_key_id, 0
        with Session(self.engine) as s, s.begin():
            for r in s.execute(select(AccountingRecord).where(AccountingRecord.kind == "payment_reference")).scalars():
                if crypto.Vault.key_id_of(r.value) != active:
                    r.value = self.vault.encrypt("payment_reference", self.vault.decrypt("payment_reference", r.value))
                    n += 1
        return n

    # ---- the purge job
    @staticmethod
    def _check_log_dir(log_dir) -> Path:
        path = Path(log_dir)
        if path.is_symlink() or not path.is_dir():
            raise PurgeRefused("the log directory must be an existing directory (not a link)")
        resolved = path.resolve()
        data = (REPO_ROOT / "data").resolve()
        if resolved == data or data in resolved.parents:
            raise PurgeRefused("the log directory must not be inside the data folder of the repository")
        return resolved

    def purge(self, *, log_dir, now: datetime | None = None) -> dict:
        """Accounts 30 days after their deletion request, accounting records past `retained_until`, log files older than 90 days in `log_dir` (a required
        argument: there is no default path). Refuses before doing anything when it must not run."""
        now = as_utc(now or self.clock())
        if config.LYNX_ENV == "production" and config.ACCOUNTING_RETENTION_YEARS is None:
            raise RetentionNotConfigured("ACCOUNTING_RETENTION_YEARS is not set")
        directory = self._check_log_dir(log_dir)
        accounts, shred_failed = 0, 0
        with Session(self.engine) as s:
            due = [(r.id, as_utc(r.deletion_requested_at)) for r in s.execute(
                select(AppUser.id, AppUser.deletion_requested_at).where(AppUser.deletion_requested_at.is_not(None)))]
        for user_id, requested in due:
            if now - requested >= timedelta(days=ACCOUNT_PURGE_DAYS):
                try:
                    self.delete_user(user_id, actor="purge", now=now)
                except KeyShredFailed:                                          # the account is gone; the orphan step below tries the key again
                    shred_failed += 1
                accounts += 1
        with Session(self.engine) as s:
            live = set(s.execute(select(AppUser.id)).scalars())
            deleted = set(s.execute(select(AccountEvent.user_id).where(AccountEvent.event == "deleted")).scalars())
        # a key without an account is an orphan only when a committed `deleted` event proves the deletion: a key whose account is still being created
        # (the key comes before the row) has no such event and is left alone
        orphans = [uid for uid in self.vault.user_ids() if uid not in live and uid in deleted]
        shredded = 0
        for uid in orphans:
            try:
                self.vault.delete_user_key(uid)
                shredded += 1
            except Exception:
                shred_failed += 1
        removed, unset = 0, 0
        years = config.ACCOUNTING_RETENTION_YEARS
        with Session(self.engine) as s, s.begin():
            for r in s.execute(select(AccountingRecord)).scalars().all():
                if r.retained_until is None and years:                         # R23-2c: the retention was set after the row was written: date it now
                    r.retained_until = _add_years(as_utc(r.created_at), years)
                if r.retained_until is None:
                    unset += 1
                elif as_utc(r.retained_until) <= now:
                    s.delete(r)
                    removed += 1
        logs = 0
        cutoff = (now - timedelta(days=LOG_PURGE_DAYS)).timestamp()
        for p in directory.iterdir():
            if p.is_symlink() or not p.is_file() or not LOG_NAME.search(p.name):
                continue
            if p.stat().st_mtime < cutoff:
                p.unlink()
                logs += 1
        return dict(accounts=accounts, orphan_keys=shredded, shred_failed=shred_failed, accounting=removed, accounting_unset=unset, logs=logs)


# ------------------------------------------------------------------------------------------------------------------ command line
def _open_vault() -> crypto.Vault:
    if not config.KEY_STORE_FILE:
        raise crypto.KeyCustodyError("no key store: set LYNX_KEY_STORE_FILE")
    key = crypto.load_master_key(file=config.MASTER_KEY_FILE, env=config.MASTER_KEY_ENV)
    return crypto.Vault.open(Path(config.KEY_STORE_FILE), key)


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="python -m api.privacy.userstore", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="command", required=True)
    s = sub.add_parser("create-tables", help="create the tables that are missing (never drops or alters)")
    s.add_argument("--url-from-config", action="store_true", required=True, help="the URL is config.DATABASE_URL (the only source)")
    s = sub.add_parser("purge", help="purge accounts 30 days after the deletion request, accounting records past their retention, logs older than 90 days")
    s.add_argument("--log-dir", required=True, help="the directory of log files to purge (there is no default)")
    return p


def main(argv=None, *, engine=None, vault=None, now=None) -> int:
    args = _parser().parse_args(argv)
    try:
        engine = engine if engine is not None else make_engine()
        if args.command == "create-tables":
            made = create_tables(engine)
            print("created: " + (", ".join(made) if made else "none (all tables present)"))
            return 0
        store = UserStore(engine, vault if vault is not None else _open_vault())
        result = store.purge(log_dir=args.log_dir, now=now)
        print("purged: " + " ".join(f"{k}={v}" for k, v in result.items()))
        return 0
    except RuntimeError as exc:                                                 # config's own errors name the variable only
        print(f"error: {exc}", file=sys.stderr)
        return 1
    except (RetentionNotConfigured, PurgeRefused) as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 2
    except (DatabaseUnavailable, crypto.KeyCustodyError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    except SQLAlchemyError:
        print("error: the database refused the request (details withheld)", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
