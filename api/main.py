"""LYNX read-only API (APP-1): serves the latest validated signal snapshot. GET only; computes nothing.

    uvicorn api.main:app            # paths from config.SIGNAL_SNAPSHOT_PATH and API_TOKEN_HASHES_PATH (.env)

Tiers on the server (Lite < Pro < Max) from `Authorization: Bearer <token>`: missing, malformed or unknown -> 401 with an empty body; a
valid token whose tier is too low -> 403 with an empty body (v6 13.2). Token-hash file unset or invalid -> 503 "auth not configured",
never open access. Snapshot absent or invalid -> 503 "no valid snapshot", never an empty list. A snapshot whose decision date is more than
STALE_AFTER_DAYS calendar days old is still served with "stale": true. Every signal object and the summary carry the disclaimer; a response
model makes it impossible to serialise one without it. Every response is Cache-Control: no-store. CORS only for listed origins.
PROVISIONAL (OWNER.md item 01): the Lite contents (fixed at Stage 26 in v6), the watchlist shape, the disclaimer wording, token hashes
instead of passkeys/Argon2id.
"""
from __future__ import annotations

from typing import Literal

import json
import time
from datetime import date, datetime, timedelta, timezone

from fastapi import Depends, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response
from loguru import logger
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

import config
from api.auth import load_token_hashes, lookup_tier, parse_bearer, tier_allows
from api import ratelimit
from api.auth_types import AuthRefused, Principal, TokenPair
from api.disclaimer import DISCLAIMER
from api.guards import Guards, security_headers
from api.privacy import scrubber
from api.snapshot import Gate, Snapshot, load_snapshot, load_trusted_keys

STALE_AFTER_DAYS = 10
IST = timezone(timedelta(hours=5, minutes=30))
_FROM_CONFIG = object()


def _today() -> date:
    return datetime.now(IST).date()


# ------------------------------------------------------------------------------------------------ response models
class _Out(BaseModel):
    model_config = ConfigDict(extra="forbid")


class _Disclaimed(_Out):
    disclaimer: str                                   # required: no default, so a signal cannot be built without it

    @field_validator("disclaimer")
    @classmethod
    def _is_the_disclaimer(cls, v: str) -> str:
        if v != DISCLAIMER:
            raise ValueError("disclaimer must be api.disclaimer.DISCLAIMER")
        return v


class SignalOut(_Disclaimed):
    symbol: str
    horizon: int
    entry_rule: str
    exit_rule: str
    percentile: float
    rank: int
    published: bool


class WatchRow(_Disclaimed):
    symbol: str
    horizon: int
    percentile: float
    rank: int
    published: bool
    entry_rule: str | None = None
    exit_rule: str | None = None

    @model_validator(mode="after")
    def _rules_only_when_published(self):
        if not self.published and (self.entry_rule is not None or self.exit_rule is not None):
            raise ValueError("an unpublished row carries no entry or exit rule")
        if self.published and (self.entry_rule is None or self.exit_rule is None):
            raise ValueError("a published row carries its entry and exit rule")
        return self


class _Meta(_Out):
    decision_date: date
    generated_at_utc: datetime
    stale: bool


class Summary(_Meta):
    published_counts: dict[str, int]
    disclaimer: str

    @field_validator("disclaimer")
    @classmethod
    def _is_the_disclaimer(cls, v: str) -> str:
        if v != DISCLAIMER:
            raise ValueError("disclaimer must be api.disclaimer.DISCLAIMER")
        return v


class _Full(_Meta):
    model_version: str
    gate: Gate
    source: str
    horizons: list[int]


class Signals(_Full):
    signals: list[SignalOut]


class Watchlist(_Full):
    watchlist: list[WatchRow]


# ------------------------------------------------------------------------------------------------ errors
class _Deny(Exception):
    """401/403: answered with an EMPTY body."""

    def __init__(self, status: int):
        self.status = status


class _NotFound(Exception):
    """404 with an empty body."""


class CredentialBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    credential: dict


class RegisterBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    credential: dict
    device_label: str = Field(min_length=1, max_length=200)


class EnrolBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    code: str = Field(min_length=1, max_length=128)


class RefreshBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    refresh_token: str = Field(min_length=1, max_length=512)


class ConsentBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    what: Literal["privacy_policy", "terms", "risk_disclosure"]                        # a closed list: consent records are kept for years, so no free text goes in
    version: str = Field(pattern=r"^[0-9A-Za-z.-]{1,32}$")


class WithdrawBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    what: Literal["privacy_policy", "terms", "risk_disclosure"]


class _Unavailable(Exception):
    def __init__(self, detail: str):
        self.detail = detail


def create_app(snapshot_path=_FROM_CONFIG, token_hashes_path=_FROM_CONFIG, allowed_origins=_FROM_CONFIG, limiter=_FROM_CONFIG, auth_service=_FROM_CONFIG,
               trusted_keys_path=_FROM_CONFIG, allow_test_keys=None) -> FastAPI:
    """R23-2a: the log scrubber is installed here (idempotent), so every loguru sink of the API process receives scrubbed text, exception text included.
    Paths default to config (read per request, so a replaced snapshot file is picked up). Tests inject tmp files. Passing None means
    "not configured". R23-2c: `auth_service` (api.privacy.auth_service.AuthService; default: built on first use only when WEBAUTHN_RP_ID, WEBAUTHN_ORIGIN and WEBAUTHN_RP_NAME are configured, else None; a failed build is retried after 5 s) enables the passkey routes under /v1/auth/ and /v1/me; without it they answer
    503 and only the static token file works. R23-2b: `limiter` is the rate limiter (default: Redis through config.REDIS_URL, built on first use); the body-size and timeout
    guards wrap the whole application."""
    scrubber.install()
    static_tokens = config.LYNX_ENV != "production"          # an unknown value of LYNX_ENV raises here, at start
    production = config.LYNX_ENV == "production"          # an unknown LYNX_ENV raises here, at start
    limit = ratelimit.Limiter(ratelimit.LazyStore()) if limiter is _FROM_CONFIG else limiter
    app = FastAPI(title="LYNX read-only signals", docs_url=None, redoc_url=None, openapi_url=None)

    auth_cache = {"svc": None if auth_service is _FROM_CONFIG else auth_service, "at": None}

    def auth_svc():
        if auth_service is not _FROM_CONFIG:
            return auth_service
        now = time.monotonic()
        if auth_cache["svc"] is None and (auth_cache["at"] is None or now - auth_cache["at"] >= 5.0):
            auth_cache["at"] = now
            from api.privacy.auth_service import build_default_service            # lazy: importing api.main loads no user store
            auth_cache["svc"] = build_default_service()
        return auth_cache["svc"]

    def snap_path():
        return config.SIGNAL_SNAPSHOT_PATH if snapshot_path is _FROM_CONFIG else snapshot_path

    def load_snap():
        """P-EXPORT: verify the signature against the trusted keys (re-read per request, so a rotation is picked up), then validate. None -> 503."""
        keys_path = config.SNAPSHOT_TRUSTED_KEYS_PATH if trusted_keys_path is _FROM_CONFIG else trusted_keys_path
        return load_snapshot(snap_path(), load_trusted_keys(keys_path), allow_test_keys)

    def tok_path():
        return config.API_TOKEN_HASHES_PATH if token_hashes_path is _FROM_CONFIG else token_hashes_path

    origins = config.API_ALLOWED_ORIGINS if allowed_origins is _FROM_CONFIG else list(allowed_origins or [])
    if "*" in origins:
        raise RuntimeError("a wildcard CORS origin is not allowed")
    if origins:
        app.add_middleware(CORSMiddleware, allow_origins=origins, allow_methods=["GET"], allow_headers=["Authorization"],
                           allow_credentials=False)

    @app.middleware("http")
    async def _rate_limit(request: Request, call_next):
        if limit is None:
            return await call_next(request)
        bearer = parse_bearer(request.headers.get("authorization"))
        peer = request.client.host if request.client else "unknown"
        verdict = limit.check(request.url.path, ratelimit.client_key(peer, request.headers.getlist("x-forwarded-for")), bearer)
        if verdict.allowed:
            return await call_next(request)
        headers = {"Retry-After": str(verdict.retry_after)}
        detail = "rate limit exceeded" if verdict.status == 429 else "rate limiter unavailable"
        return JSONResponse(status_code=verdict.status, content={"detail": detail}, headers=headers)

    @app.middleware("http")
    async def _no_store_and_log(request: Request, call_next):
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        logger.info("api {} {} -> {}", request.method, request.url.path, response.status_code)   # never headers or the query
        return response

    @app.exception_handler(_Deny)
    async def _deny(request: Request, exc: _Deny):
        headers = {"WWW-Authenticate": "Bearer"} if exc.status == 401 else {}
        return Response(status_code=exc.status, content=b"", headers=headers)

    @app.exception_handler(_NotFound)
    async def _not_found(request: Request, exc: _NotFound):
        return Response(status_code=404, content=b"")

    @app.exception_handler(_Unavailable)
    async def _unavailable(request: Request, exc: _Unavailable):
        return JSONResponse(status_code=503, content={"detail": exc.detail})

    @app.exception_handler(RequestValidationError)
    async def _invalid(request: Request, exc: RequestValidationError):
        """Nothing of the request is echoed back: it may hold a secret, and a lone surrogate in it cannot be encoded."""
        return JSONResponse(status_code=422, content={"detail": "invalid request"})

    @app.exception_handler(Exception)
    async def _server_error(request: Request, exc: Exception):
        """DATA-8: a generic 500 body, with no stack trace and no personal value. The detail goes to the log through the scrubber (installed by create_app)."""
        logger.opt(exception=exc).error("api {} {} -> 500 unhandled error", request.method, request.url.path)
        response = JSONResponse(status_code=500, content={"detail": "internal error"}, headers={"Cache-Control": "no-store"})
        response.raw_headers.extend(security_headers(request.scope, production))   # this handler answers outside every middleware
        return response

    def require(tier: str):
        def dep(request: Request) -> Snapshot:
            table = load_token_hashes(tok_path()) if static_tokens else None        # WEB-3: the token file is for test systems only
            if table is None and auth_svc() is None:
                raise _Unavailable("auth not configured")
            table = table or {}
            token = parse_bearer(request.headers.get("authorization"))
            got = lookup_tier(token, table) if token is not None else None
            svc = auth_svc() if (got is None and token is not None) else None
            if svc is not None:
                principal = svc.authenticate(token)                       # a user's access token: the tier comes from the user store
                got = principal.tier if principal is not None else None
            if got is None:
                raise _Deny(401)
            if not tier_allows(got, tier):
                raise _Deny(403)
            snap = load_snap()
            if snap is None:
                raise _Unavailable("no valid snapshot")
            return snap
        return dep

    def meta(s: Snapshot) -> dict:
        return {"decision_date": s.decision_date, "generated_at_utc": s.generated_at_utc,
                "stale": (_today() - s.decision_date).days > STALE_AFTER_DAYS}

    def full(s: Snapshot) -> dict:
        return {**meta(s), "model_version": s.model_version, "gate": s.gate, "source": s.source, "horizons": list(s.horizons)}

    def ordered(s: Snapshot):
        return sorted(s.signals, key=lambda r: (r.horizon, r.rank))

    @app.get("/health")
    def health():
        return {"status": "ok", "snapshot": "present" if load_snap() is not None else "absent"}

    @app.get("/v1/lite/summary", response_model=Summary)
    def lite_summary(s: Snapshot = Depends(require("lite"))):
        counts = {str(h): sum(1 for r in s.signals if r.horizon == h and r.published) for h in s.horizons}
        return Summary(**meta(s), published_counts=counts, disclaimer=DISCLAIMER)

    @app.get("/v1/pro/signals", response_model=Signals)
    def pro_signals(s: Snapshot = Depends(require("pro"))):
        rows = [SignalOut(symbol=r.symbol, horizon=r.horizon, entry_rule=r.entry_rule, exit_rule=r.exit_rule, percentile=r.percentile,
                          rank=r.rank, published=r.published, disclaimer=DISCLAIMER) for r in ordered(s) if r.published]
        return Signals(**full(s), signals=rows)

    @app.get("/v1/max/watchlist", response_model=Watchlist, response_model_exclude_none=True)
    def max_watchlist(s: Snapshot = Depends(require("max"))):
        rows = [WatchRow(symbol=r.symbol, horizon=r.horizon, percentile=r.percentile, rank=r.rank, published=r.published,
                         entry_rule=r.entry_rule if r.published else None, exit_rule=r.exit_rule if r.published else None,
                         disclaimer=DISCLAIMER) for r in ordered(s)]
        return Watchlist(**full(s), watchlist=rows)


    # ---- R23-2c: passkey sign-in, tokens, sessions. Every /v1/auth/ path is a sign-in-class route of the rate limiter (stricter, fails closed).
    def need_auth():
        svc = auth_svc()
        if svc is None:
            raise _Unavailable("sign-in not configured")
        return svc

    def principal_of(request: Request) -> Principal:
        token = parse_bearer(request.headers.get("authorization"))
        got = need_auth().authenticate(token) if token is not None else None
        if got is None:
            raise _Deny(401)
        return got

    def refused(exc: AuthRefused):
        logger.info("auth refused: {}", exc)                                       # the reason goes to the log; the client gets one generic answer
        raise _Deny(401)

    def pair_out(t: TokenPair) -> dict:
        return {"access_token": t.access_token, "refresh_token": t.refresh_token, "token_type": "Bearer", "access_expires_at": t.access_expires_at,
                "refresh_expires_at": t.refresh_expires_at}

    @app.post("/v1/auth/login/options")
    def login_options():
        return JSONResponse(content=json.loads(need_auth().begin_login()))

    @app.post("/v1/auth/login/verify")
    def login_verify(body: CredentialBody):
        try:
            return pair_out(need_auth().finish_login(body.credential))
        except AuthRefused as exc:
            refused(exc)

    @app.post("/v1/auth/refresh")
    def refresh(body: RefreshBody):
        try:
            return pair_out(need_auth().refresh(body.refresh_token))
        except AuthRefused as exc:
            refused(exc)

    @app.post("/v1/auth/logout")
    def logout(request: Request):
        principal_of(request)
        need_auth().logout(parse_bearer(request.headers.get("authorization")))
        return {"status": "signed out"}

    @app.post("/v1/auth/register/options")
    def register_options(request: Request):
        p = principal_of(request)
        try:
            return JSONResponse(content=json.loads(need_auth().begin_registration(p.user_id)))
        except AuthRefused as exc:
            refused(exc)

    @app.post("/v1/auth/register/verify")
    def register_verify(request: Request, body: RegisterBody):
        p = principal_of(request)
        try:
            return {"credential_id": need_auth().finish_registration(p.user_id, body.credential, body.device_label)}
        except AuthRefused as exc:
            refused(exc)

    # ---- P-ENROL: the first passkey, without a session. Under /v1/auth/, so sign-in class for the limiter.
    @app.post("/v1/auth/enrol/begin")
    def enrol_begin(body: EnrolBody):
        try:
            return JSONResponse(content=json.loads(need_auth().begin_enrolment(body.code)))
        except AuthRefused as exc:
            refused(exc)

    @app.post("/v1/auth/enrol/finish")
    def enrol_finish(body: RegisterBody):
        try:
            return pair_out(need_auth().finish_enrolment(body.credential, body.device_label))
        except AuthRefused as exc:
            refused(exc)

    @app.get("/v1/me")
    def me(request: Request):
        p = principal_of(request)
        return {"user_id": p.user_id, "tier": p.tier}

    @app.get("/v1/users/{user_id}/credentials")
    def user_credentials(user_id: str, request: Request):
        """AUTH-7 (IDOR): a user reaches only their own record. Someone else's id answers 404, exactly like an id that does not exist."""
        p = principal_of(request)
        if user_id != p.user_id:
            raise _NotFound()
        return {"credentials": need_auth().list_credentials(p.user_id)}

    # ---- ACCOUNT-1: the caller's own consent, data and deletion. The user comes from the access token only (a static token has none: 401);
    # no route takes a user id.
    def own(request: Request, action):
        """action(service, the caller's user id); an account that has just gone is a 401 like any other dead token."""
        p = principal_of(request)
        try:
            return action(need_auth(), p.user_id)
        except AuthRefused as exc:
            refused(exc)

    @app.get("/v1/me/consent")
    def consent_list(request: Request):
        return {"consent": own(request, lambda svc, uid: svc.export_account(uid))["consent"]}

    @app.post("/v1/me/consent")
    def consent_give(request: Request, body: ConsentBody):
        own(request, lambda svc, uid: svc.give_consent(uid, body.what, body.version))
        return {"status": "recorded"}

    @app.post("/v1/me/consent/withdraw")
    def consent_withdraw(request: Request, body: WithdrawBody):
        own(request, lambda svc, uid: svc.withdraw_consent(uid, body.what))
        return {"status": "withdrawn"}

    @app.get("/v1/me/export")
    def export(request: Request):
        return own(request, lambda svc, uid: svc.export_account(uid))

    # BINDING REQUIREMENT (owner, 2026-12-23), for every screen that will ever call the two deletion routes: before the passkey check the user
    # sees a clear "this cannot be undone" warning and is offered a data export (GET /v1/me/export). No screen exists yet.
    @app.post("/v1/me/delete/options")
    def delete_options(request: Request):
        return JSONResponse(content=json.loads(own(request, lambda svc, uid: svc.begin_deletion(uid))))

    @app.post("/v1/me/delete")
    def delete_account(request: Request, body: CredentialBody):
        own(request, lambda svc, uid: svc.confirm_deletion(uid, body.credential))
        return {"status": "deleted"}

    app.add_middleware(Guards, production=production)   # added last = outermost: body size and timeouts come first; APP-2 headers on every answer
    return app


app = create_app()
