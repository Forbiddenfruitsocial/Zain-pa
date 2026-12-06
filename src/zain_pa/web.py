"""Hosted (web) mode: Zain's PA as a remote MCP connector for Claude.

Claude <-> this server: standard MCP OAuth (dynamic client registration + PKCE).
This server <-> Google: OAuth "Web application" client, read-only Classroom scopes.

Stateless: every code/token this server hands out is an encrypted blob
(Fernet, key from SECRET_KEY) holding the Google tokens. No database, so it
survives Render restarts and spin-downs.

Environment variables:
  GOOGLE_CLIENT_ID, GOOGLE_CLIENT_SECRET   Google OAuth client (type: Web application)
  SECRET_KEY                               long random string (Render can generate it)
  ALLOWED_EMAILS                           comma-separated Google emails allowed to connect
  PUBLIC_URL                               e.g. https://zain-pa.onrender.com (defaults to RENDER_EXTERNAL_URL)
  PORT                                     set by Render
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import secrets
import time
from typing import Any
from urllib.parse import urlencode, urlparse

import logging

import httpx
from cryptography.fernet import Fernet, InvalidToken
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from mcp.server.auth.middleware.auth_context import get_access_token
from mcp.server.auth.provider import (
    AccessToken,
    AuthorizationCode,
    AuthorizationParams,
    AuthorizeError,
    RefreshToken,
    RegistrationError,
    TokenError,
    construct_redirect_uri,
)
from mcp.server.auth.settings import AuthSettings, ClientRegistrationOptions, RevocationOptions
from mcp.shared.auth import InvalidRedirectUriError, OAuthClientInformationFull, OAuthToken
from pydantic import AnyUrl
from starlette.requests import Request
from starlette.responses import HTMLResponse, PlainTextResponse, RedirectResponse, Response

from .auth import SCOPES as CLASSROOM_SCOPES
from .server import build_server

log = logging.getLogger("zain_pa")
logging.basicConfig(level=logging.INFO)

GOOGLE_AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"
GOOGLE_SCOPES = ["openid", "email"] + CLASSROOM_SCOPES
CALLBACK_PATH = "/oauth/google/callback"

_C = "https://www.googleapis.com/auth/classroom."
# Sign-in fails only without these two; the other scopes are optional.
REQUIRED_SCOPES = [_C + "courses.readonly", _C + "coursework.me.readonly"]
# Google sometimes reports a scope under an older or broader name.
SCOPE_ALIASES = {
    _C + "coursework.me.readonly": {
        _C + "student-submissions.me.readonly",
        _C + "coursework.me",
        _C + "coursework.students.readonly",
        _C + "coursework.students",
    },
    _C + "courses.readonly": {_C + "courses"},
}
SCOPE_NAMES = {
    _C + "courses.readonly": "your classes",
    _C + "coursework.me.readonly": "your classwork and grades",
}


def scope_granted(scope: str, granted: set[str]) -> bool:
    if scope in granted or scope.removesuffix(".readonly") in granted:
        return True
    return bool(SCOPE_ALIASES.get(scope, set()) & granted)

# Where the AI apps send users back after connecting: Claude and ChatGPT.
ALLOWED_REDIRECT_HOSTS = {"claude.ai", "claude.com", "chatgpt.com", "chat.openai.com", "platform.openai.com"}
CODE_TTL = 300
REFRESH_TTL = 60 * 60 * 24 * 90


class Config:
    def __init__(self) -> None:
        self.public_url = (os.environ.get("PUBLIC_URL") or os.environ.get("RENDER_EXTERNAL_URL") or "http://localhost:8000").rstrip("/")
        self.google_client_id = os.environ.get("GOOGLE_CLIENT_ID", "")
        self.google_client_secret = os.environ.get("GOOGLE_CLIENT_SECRET", "")
        self.allowed_emails = {e.strip().lower() for e in os.environ.get("ALLOWED_EMAILS", "").split(",") if e.strip()}
        secret = os.environ.get("SECRET_KEY", "")
        if len(secret) < 32:
            raise SystemExit("SECRET_KEY must be set to a random string of at least 32 characters.")
        if not (self.google_client_id and self.google_client_secret):
            raise SystemExit("GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET must be set.")
        if not self.allowed_emails:
            raise SystemExit("ALLOWED_EMAILS must list at least one Google email (Zain's school email).")
        self.fernet = Fernet(base64.urlsafe_b64encode(hashlib.sha256(secret.encode()).digest()))

    @property
    def google_redirect_uri(self) -> str:
        return self.public_url + CALLBACK_PATH


# ---------- sealing helpers ----------

def seal(cfg: Config, kind: str, data: dict[str, Any]) -> str:
    return cfg.fernet.encrypt(json.dumps({"k": kind, **data}).encode()).decode()


def unseal(cfg: Config, kind: str, token: str) -> dict[str, Any] | None:
    try:
        data = json.loads(cfg.fernet.decrypt(token.encode()))
    except (InvalidToken, ValueError):
        return None
    if data.get("k") != kind:
        return None
    if "exp" in data and data["exp"] < time.time():
        return None
    return data


# ---------- client handling ----------

class PAClient(OAuthClientInformationFull):
    """Any registered client is accepted, but it may only redirect back to Claude or
    ChatGPT (or to localhost, for Claude Code / MCP Inspector). PKCE is always required."""

    def validate_redirect_uri(self, redirect_uri: AnyUrl | None) -> AnyUrl:
        if redirect_uri is None:
            raise InvalidRedirectUriError("redirect_uri is required")
        u = urlparse(str(redirect_uri))
        ok = (u.scheme == "https" and u.hostname in ALLOWED_REDIRECT_HOSTS) or (
            u.scheme == "http" and u.hostname in {"localhost", "127.0.0.1"}
        )
        if not ok:
            raise InvalidRedirectUriError(f"Redirect URI '{redirect_uri}' is not allowed")
        return redirect_uri

    def validate_scope(self, requested_scope: str | None) -> list[str] | None:
        return []


class PACode(AuthorizationCode):
    google: dict[str, Any]
    jti: str


class PARefresh(RefreshToken):
    google_refresh: str


class PAProvider:
    def __init__(self, cfg: Config) -> None:
        self.cfg = cfg
        self.used_codes: dict[str, float] = {}

    # Dynamic client registration: stateless, see PAClient.
    async def get_client(self, client_id: str) -> OAuthClientInformationFull | None:
        return PAClient(
            client_id=client_id,
            redirect_uris=[AnyUrl("https://claude.ai/api/mcp/auth_callback")],
            token_endpoint_auth_method="none",
            grant_types=["authorization_code", "refresh_token"],
            response_types=["code"],
        )

    async def register_client(self, client_info: OAuthClientInformationFull) -> None:
        for uri in client_info.redirect_uris or [None]:
            try:
                PAClient.validate_redirect_uri(client_info, uri)
            except InvalidRedirectUriError as e:
                raise RegistrationError("invalid_redirect_uri", str(e)) from e

    async def authorize(self, client: OAuthClientInformationFull, params: AuthorizationParams) -> str:
        state = seal(
            self.cfg,
            "state",
            {
                "client_id": client.client_id,
                "redirect_uri": str(params.redirect_uri),
                "explicit": params.redirect_uri_provided_explicitly,
                "challenge": params.code_challenge,
                "state": params.state,
                "resource": params.resource,
                "exp": time.time() + 900,
            },
        )
        return GOOGLE_AUTH_URL + "?" + urlencode(
            {
                "client_id": self.cfg.google_client_id,
                "redirect_uri": self.cfg.google_redirect_uri,
                "response_type": "code",
                "scope": " ".join(GOOGLE_SCOPES),
                "access_type": "offline",
                "prompt": "consent",
                "include_granted_scopes": "true",
                "state": state,
            }
        )

    async def load_authorization_code(self, client: OAuthClientInformationFull, authorization_code: str) -> PACode | None:
        d = unseal(self.cfg, "code", authorization_code)
        if not d or d["client_id"] != client.client_id or d["jti"] in self.used_codes:
            return None
        return PACode(
            code=authorization_code,
            scopes=[],
            expires_at=d["exp"],
            client_id=d["client_id"],
            code_challenge=d["challenge"],
            redirect_uri=AnyUrl(d["redirect_uri"]),
            redirect_uri_provided_explicitly=d["explicit"],
            resource=d.get("resource"),
            subject=d["google"]["email"],
            google=d["google"],
            jti=d["jti"],
        )

    async def exchange_authorization_code(self, client: OAuthClientInformationFull, authorization_code: PACode) -> OAuthToken:
        now = time.time()
        self.used_codes = {j: t for j, t in self.used_codes.items() if t > now}
        self.used_codes[authorization_code.jti] = now + CODE_TTL
        return self._issue(client.client_id, authorization_code.google, authorization_code.resource)

    async def load_refresh_token(self, client: OAuthClientInformationFull, refresh_token: str) -> PARefresh | None:
        d = unseal(self.cfg, "refresh", refresh_token)
        if not d or d["client_id"] != client.client_id:
            return None
        return PARefresh(
            token=refresh_token,
            client_id=d["client_id"],
            scopes=[],
            expires_at=int(d["exp"]),
            resource=d.get("resource"),
            subject=d["email"],
            google_refresh=d["grt"],
        )

    async def exchange_refresh_token(self, client: OAuthClientInformationFull, refresh_token: PARefresh, scopes: list[str]) -> OAuthToken:
        async with httpx.AsyncClient(timeout=20) as http:
            r = await http.post(
                GOOGLE_TOKEN_URL,
                data={
                    "client_id": self.cfg.google_client_id,
                    "client_secret": self.cfg.google_client_secret,
                    "refresh_token": refresh_token.google_refresh,
                    "grant_type": "refresh_token",
                },
            )
        if r.status_code != 200:
            raise TokenError("invalid_grant", "Google sign-in expired. Please reconnect.")
        g = r.json()
        google = {
            "access": g["access_token"],
            "refresh": g.get("refresh_token") or refresh_token.google_refresh,
            "expires_in": g.get("expires_in", 3600),
            "email": refresh_token.subject,
        }
        return self._issue(client.client_id, google, refresh_token.resource)

    async def load_access_token(self, token: str) -> AccessToken | None:
        d = unseal(self.cfg, "access", token)
        if not d:
            return None
        return AccessToken(
            token=token,
            client_id=d["client_id"],
            scopes=[],
            expires_at=int(d["exp"]),
            resource=d.get("resource"),
            subject=d["email"],
        )

    async def revoke_token(self, token: AccessToken | RefreshToken) -> None:
        # Stateless tokens can't be revoked server-side; they expire on their own.
        # Rotating SECRET_KEY invalidates all of them at once.
        return None

    def _issue(self, client_id: str, google: dict[str, Any], resource: str | None) -> OAuthToken:
        now = time.time()
        ttl = max(60, int(google.get("expires_in", 3600)) - 120)
        access = seal(
            self.cfg,
            "access",
            {"client_id": client_id, "gat": google["access"], "email": google["email"], "resource": resource, "exp": now + ttl},
        )
        refresh = seal(
            self.cfg,
            "refresh",
            {"client_id": client_id, "grt": google["refresh"], "email": google["email"], "resource": resource, "exp": now + REFRESH_TTL},
        )
        return OAuthToken(access_token=access, token_type="Bearer", expires_in=ttl, refresh_token=refresh, scope="")


# ---------- Google callback ----------

def _email_from_id_token(id_token: str) -> str:
    # The ID token came straight from Google's token endpoint over TLS, so the
    # payload can be read without re-verifying the signature.
    payload = id_token.split(".")[1]
    payload += "=" * (-len(payload) % 4)
    claims = json.loads(base64.urlsafe_b64decode(payload))
    if not claims.get("email_verified", False):
        return ""
    return claims.get("email", "").lower()


async def exchange_google_code(cfg: Config, code: str) -> dict[str, Any]:
    async with httpx.AsyncClient(timeout=20) as http:
        r = await http.post(
            GOOGLE_TOKEN_URL,
            data={
                "client_id": cfg.google_client_id,
                "client_secret": cfg.google_client_secret,
                "code": code,
                "grant_type": "authorization_code",
                "redirect_uri": cfg.google_redirect_uri,
            },
        )
    r.raise_for_status()
    return r.json()


def _page(title: str, body: str, status: int = 400) -> HTMLResponse:
    return HTMLResponse(
        f"<!doctype html><meta name=viewport content='width=device-width'><title>{title}</title>"
        f"<body style='font-family:system-ui;max-width:32rem;margin:4rem auto;padding:0 1rem;line-height:1.5'>"
        f"<h2>{title}</h2><p>{body}</p></body>",
        status_code=status,
    )


def build_app():
    cfg = Config()
    provider = PAProvider(cfg)

    def google_service():
        tok = get_access_token()
        d = unseal(cfg, "access", tok.token) if tok else None
        if not d:
            raise RuntimeError("Not signed in")
        return build("classroom", "v1", credentials=Credentials(token=d["gat"]), cache_discovery=False)

    mcp = build_server(
        service_factory=google_service,
        auth_server_provider=provider,
        auth=AuthSettings(
            issuer_url=cfg.public_url,
            resource_server_url=cfg.public_url + "/mcp",
            validate_token_resource=False,
            client_registration_options=ClientRegistrationOptions(enabled=True),
            revocation_options=RevocationOptions(enabled=False),
        ),
    )

    @mcp.custom_route(CALLBACK_PATH, methods=["GET"])
    async def google_callback(request: Request) -> Response:
        q = request.query_params
        st = unseal(cfg, "state", q.get("state", ""))
        if not st:
            return _page("Link expired", "Please go back to Claude and click Connect again.")
        if q.get("error"):
            return RedirectResponse(
                construct_redirect_uri(st["redirect_uri"], error="access_denied", error_description=q.get("error"), state=st["state"]),
                status_code=302,
            )
        try:
            g = await exchange_google_code(cfg, q.get("code", ""))
        except httpx.HTTPError:
            return _page("Google sign-in failed", "Please go back to Claude and try connecting again.", 502)
        email = _email_from_id_token(g.get("id_token", ""))
        if email not in cfg.allowed_emails:
            return _page(
                "This account isn't allowed",
                f"<b>{email or 'Unknown account'}</b> isn't on this PA's allowed list. Sign in with Zain's school account.",
                403,
            )
        if not g.get("refresh_token"):
            return _page("Sign-in incomplete", "Google didn't return a long-term sign-in. Go back to Claude and connect again.")
        granted = set(g.get("scope", "").split())
        log.info("Google sign-in for %s granted scopes: %s", email, sorted(granted))
        missing_required = [s for s in REQUIRED_SCOPES if not scope_granted(s, granted)]
        if missing_required:
            names = ", ".join(SCOPE_NAMES.get(s, s) for s in missing_required)
            return _page(
                "Classroom access not granted",
                f"Google didn't give access to: <b>{names}</b>.<br>Connect again and tick every Google Classroom box "
                "on the Google screen (the parent approval screen also has checkboxes after you click Continue).",
            )
        # Optional scopes (announcements, materials, topics, teacher names) only
        # affect the matching tools, which report a clear error if access is missing.
        code = seal(
            cfg,
            "code",
            {
                "client_id": st["client_id"],
                "redirect_uri": st["redirect_uri"],
                "explicit": st["explicit"],
                "challenge": st["challenge"],
                "resource": st.get("resource"),
                "jti": secrets.token_urlsafe(16),
                "exp": time.time() + CODE_TTL,
                "google": {"access": g["access_token"], "refresh": g["refresh_token"], "expires_in": g.get("expires_in", 3600), "email": email},
            },
        )
        return RedirectResponse(construct_redirect_uri(st["redirect_uri"], code=code, state=st["state"]), status_code=302)

    @mcp.custom_route("/", methods=["GET"])
    async def home(request: Request) -> Response:
        return _page(
            "Zain's PA",
            f"This is a Claude connector. In Claude, go to Settings &rarr; Connectors &rarr; Add custom connector and paste:<br><code>{cfg.public_url}/mcp</code>",
            200,
        )

    @mcp.custom_route("/healthz", methods=["GET"])
    async def health(request: Request) -> Response:
        return PlainTextResponse("ok 0.2.1")

    return mcp.streamable_http_app(stateless_http=True, host="0.0.0.0")


def serve() -> None:
    import uvicorn

    uvicorn.run(build_app(), host="0.0.0.0", port=int(os.environ.get("PORT", "8000")), proxy_headers=True, forwarded_allow_ips="*")
