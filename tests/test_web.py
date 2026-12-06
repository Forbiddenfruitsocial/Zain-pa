"""End-to-end test of the hosted connector: Claude-style OAuth + MCP call.

Google is faked: the token exchange and the Classroom client are patched.
"""

import asyncio
import base64
import hashlib
import json
import os
import secrets
import socket
import threading
import time
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
import uvicorn

ALLOWED = "zain@school.example"
CLAUDE_CB = "https://claude.ai/api/mcp/auth_callback"


def _free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def _id_token(email):
    body = base64.urlsafe_b64encode(json.dumps({"email": email, "email_verified": True}).encode()).decode().rstrip("=")
    return f"x.{body}.y"


@pytest.fixture(scope="module")
def server():
    port = _free_port()
    os.environ.update(
        PUBLIC_URL=f"http://127.0.0.1:{port}",
        GOOGLE_CLIENT_ID="gid",
        GOOGLE_CLIENT_SECRET="gsecret",
        SECRET_KEY="x" * 40,
        ALLOWED_EMAILS=ALLOWED,
    )
    from zain_pa import web
    from tests.test_classroom import svc as fake_classroom

    state = {"email": ALLOWED}

    async def fake_exchange(cfg, code):
        return {
            "access_token": "g-access",
            "refresh_token": "g-refresh",
            "expires_in": 3600,
            "scope": " ".join(web.GOOGLE_SCOPES),
            "id_token": _id_token(state["email"]),
        }

    seen_tokens = []

    def fake_build(api, version, credentials, cache_discovery):
        seen_tokens.append(credentials.token)
        return fake_classroom

    web.exchange_google_code = fake_exchange
    web.build = fake_build
    app = web.build_app()
    srv = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    t = threading.Thread(target=srv.run, daemon=True)
    t.start()
    for _ in range(100):
        if srv.started:
            break
        time.sleep(0.05)
    yield {"base": f"http://127.0.0.1:{port}", "state": state, "seen": seen_tokens}
    srv.should_exit = True
    t.join(5)


def _connect(base):
    """Do what Claude does: discover, register, authorize, callback, token."""
    c = httpx.Client(base_url=base, follow_redirects=False)
    meta = c.get("/.well-known/oauth-authorization-server").json()
    assert meta["registration_endpoint"].endswith("/register")
    reg = c.post("/register", json={"redirect_uris": [CLAUDE_CB], "client_name": "Claude", "token_endpoint_auth_method": "client_secret_post"}).json()
    verifier = secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    r = c.get("/authorize", params={"response_type": "code", "client_id": reg["client_id"], "redirect_uri": CLAUDE_CB,
                                     "code_challenge": challenge, "code_challenge_method": "S256", "state": "s123"})
    assert r.status_code == 302 and r.headers["location"].startswith("https://accounts.google.com/")
    gq = parse_qs(urlparse(r.headers["location"]).query)
    assert "classroom.coursework.me.readonly" in gq["scope"][0] and gq["access_type"] == ["offline"]
    cb = c.get("/oauth/google/callback", params={"code": "google-code", "state": gq["state"][0]})
    return c, reg, verifier, cb


def test_full_flow_and_tool_call(server):
    c, reg, verifier, cb = _connect(server["base"])
    assert cb.status_code == 302
    back = urlparse(cb.headers["location"])
    assert f"{back.scheme}://{back.netloc}{back.path}" == CLAUDE_CB
    q = parse_qs(back.query)
    assert q["state"] == ["s123"]
    form = {"grant_type": "authorization_code", "code": q["code"][0], "redirect_uri": CLAUDE_CB,
            "client_id": reg["client_id"], "client_secret": reg["client_secret"], "code_verifier": verifier}
    tok = c.post("/token", data=form)
    assert tok.status_code == 200, tok.text
    tokens = tok.json()
    assert tokens["refresh_token"] and tokens["token_type"].lower() == "bearer"

    # Code can't be reused.
    assert c.post("/token", data=form).status_code == 400
    # Wrong PKCE verifier fails.

    # MCP without token -> 401.
    assert c.post("/mcp", json={}).status_code == 401

    from mcp.client.session import ClientSession
    from mcp.client.streamable_http import streamable_http_client
    import httpx2

    async def call():
        async with httpx2.AsyncClient(headers={"Authorization": f"Bearer {tokens['access_token']}"}, timeout=30) as hc:
            async with streamable_http_client(server["base"] + "/mcp", http_client=hc) as (r, w, *_):
                async with ClientSession(r, w) as s:
                    await s.initialize()
                    names = [t.name for t in (await s.list_tools()).tools]
                    res = await s.call_tool("list_classes", {})
                    return names, res.content[0].text

    names, text = asyncio.run(call())
    assert "whats_due" in names and "classroom_how_to" in names
    assert "Math 7" in text
    assert server["seen"][-1] == "g-access"  # tools use the signed-in user's Google token


def test_wrong_pkce_rejected(server):
    c, reg, verifier, cb = _connect(server["base"])
    code = parse_qs(urlparse(cb.headers["location"]).query)["code"][0]
    r = c.post("/token", data={"grant_type": "authorization_code", "code": code, "redirect_uri": CLAUDE_CB,
                               "client_id": reg["client_id"], "client_secret": reg["client_secret"], "code_verifier": "wrong" * 10})
    assert r.status_code == 400


def test_other_email_blocked(server):
    server["state"]["email"] = "stranger@gmail.com"
    try:
        _, _, _, cb = _connect(server["base"])
        assert cb.status_code == 403 and "allowed" in cb.text
    finally:
        server["state"]["email"] = ALLOWED


def test_bad_redirect_rejected(server):
    c = httpx.Client(base_url=server["base"])
    r = c.post("/register", json={"redirect_uris": ["https://evil.example/cb"], "client_name": "x"})
    assert r.status_code == 400


def test_discovery_metadata(server):
    c = httpx.Client(base_url=server["base"])
    r = c.post("/mcp", json={})
    assert r.status_code == 401 and "resource_metadata" in r.headers.get("www-authenticate", "")
    prm = c.get("/.well-known/oauth-protected-resource/mcp")
    assert prm.status_code == 200 and prm.json()["resource"].endswith("/mcp")


def test_refresh(server, monkeypatch):
    from zain_pa import web

    c, reg, verifier, cb = _connect(server["base"])
    code = parse_qs(urlparse(cb.headers["location"]).query)["code"][0]
    tokens = c.post("/token", data={"grant_type": "authorization_code", "code": code, "redirect_uri": CLAUDE_CB,
                                    "client_id": reg["client_id"], "client_secret": reg["client_secret"], "code_verifier": verifier}).json()

    class FakeResp:
        status_code = 200

        def json(self):
            return {"access_token": "g-access-2", "expires_in": 3600}

    class FakeClient:
        def __init__(self, *a, **k):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def post(self, url, data):
            assert data["refresh_token"] == "g-refresh"
            return FakeResp()

    monkeypatch.setattr(web.httpx, "AsyncClient", FakeClient)
    r = c.post("/token", data={"grant_type": "refresh_token", "refresh_token": tokens["refresh_token"],
                               "client_id": reg["client_id"], "client_secret": reg["client_secret"]})
    assert r.status_code == 200, r.text
    new = r.json()
    cfg = web.Config()
    assert web.unseal(cfg, "access", new["access_token"])["gat"] == "g-access-2"
    assert web.unseal(cfg, "refresh", new["refresh_token"])["grt"] == "g-refresh"


def test_chatgpt_redirect_allowed(server):
    c = httpx.Client(base_url=server["base"])
    r = c.post("/register", json={"redirect_uris": ["https://chatgpt.com/connector_platform_oauth_redirect"],
                                  "client_name": "ChatGPT", "token_endpoint_auth_method": "none"})
    assert r.status_code == 201, r.text


def test_scope_aliases_and_partial_grants():
    from zain_pa.web import scope_granted, REQUIRED_SCOPES
    C = "https://www.googleapis.com/auth/classroom."
    legacy = {C + "courses.readonly", C + "student-submissions.me.readonly"}
    assert all(scope_granted(s, legacy) for s in REQUIRED_SCOPES)
    assert not scope_granted(C + "coursework.me.readonly", {C + "courses.readonly"})


def test_partial_grant_still_connects(server, monkeypatch):
    from zain_pa import web
    C = "https://www.googleapis.com/auth/classroom."

    async def partial(cfg, code):
        return {"access_token": "g", "refresh_token": "r", "expires_in": 3600,
                "scope": f"openid {C}courses.readonly {C}student-submissions.me.readonly",
                "id_token": _id_token(ALLOWED)}

    monkeypatch.setattr(web, "exchange_google_code", partial)
    _, _, _, cb = _connect(server["base"])
    assert cb.status_code == 302 and cb.headers["location"].startswith(CLAUDE_CB)


def test_missing_required_scope_explains(server, monkeypatch):
    from zain_pa import web

    async def none(cfg, code):
        return {"access_token": "g", "refresh_token": "r", "expires_in": 3600, "scope": "openid email",
                "id_token": _id_token(ALLOWED)}

    monkeypatch.setattr(web, "exchange_google_code", none)
    _, _, _, cb = _connect(server["base"])
    assert cb.status_code == 400 and "your classes" in cb.text
