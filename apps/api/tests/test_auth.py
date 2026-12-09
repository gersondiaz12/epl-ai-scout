"""The JWT check on protected routes (app.auth), with tokens signed by a local
Ed25519 key in place of apps/web's JWKS endpoint."""

import argparse
import base64
import hashlib
import hmac
import json
import re
import time
from pathlib import Path

import jwt
import pytest
from alembic import command
from alembic.config import Config
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from sqlalchemy import text

from app.auth import get_key_resolver
from app.config import settings
from app.main import app

API_ROOT = Path(__file__).resolve().parents[1]
KID = "test-key-1"
SIGNING_KEY = Ed25519PrivateKey.generate()
OTHER_KEY = Ed25519PrivateKey.generate()  # same kid, wrong key: a forged token
PUBLIC_KEYS = {KID: SIGNING_KEY.public_key()}


def resolve(token: str):
    kid = jwt.get_unverified_header(token).get("kid")
    if kid not in PUBLIC_KEYS:
        raise jwt.PyJWKClientError(f'Unable to find a signing key that matches: "{kid}"')
    return PUBLIC_KEYS[kid]


@pytest.fixture
def api(client):
    app.dependency_overrides[get_key_resolver] = lambda: resolve
    yield client
    app.dependency_overrides.pop(get_key_resolver, None)


def claims(**overrides) -> dict:
    now = int(time.time())
    base = {
        "sub": "user-1",
        "role": "scout",
        "iss": settings.auth_jwt_issuer,
        "aud": settings.auth_jwt_audience,
        "iat": now,
        "exp": now + 300,
    }
    base.update(overrides)
    return {k: v for k, v in base.items() if v is not None}


def token(key=SIGNING_KEY, kid=KID, **overrides) -> str:
    return jwt.encode(claims(**overrides), key, algorithm="EdDSA", headers={"kid": kid})


def b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def segment(obj: dict) -> str:
    return b64(json.dumps(obj).encode())


def bearer(t: str) -> dict:
    return {"Authorization": f"Bearer {t}"}


def test_valid_token_names_the_user(api):
    r = api.get("/me", headers=bearer(token()))
    assert r.status_code == 200
    assert r.json() == {"sub": "user-1", "role": "scout"}


def test_no_token_is_401(api):
    r = api.get("/me")
    assert r.status_code == 401
    assert r.headers["www-authenticate"] == "Bearer"


def test_other_scheme_is_401(api):
    assert api.get("/me", headers={"Authorization": "Basic dXNlcjpwYXNz"}).status_code == 401


def test_garbage_is_401(api):
    assert api.get("/me", headers=bearer("not.a.jwt")).status_code == 401


def test_expired_token_is_401(api):
    now = int(time.time())
    r = api.get("/me", headers=bearer(token(iat=now - 600, exp=now - 60)))
    assert r.status_code == 401
    assert r.json()["detail"] == "Token expired."


def test_clock_leeway_is_30_seconds(api):
    now = int(time.time())
    assert api.get("/me", headers=bearer(token(exp=now - 10))).status_code == 200


def test_unsigned_token_is_401(api):
    # alg "none" with an empty signature, even naming a known kid.
    t = f"{segment({'alg': 'none', 'typ': 'JWT', 'kid': KID})}.{segment(claims())}."
    assert api.get("/me", headers=bearer(t)).status_code == 401


def test_tampered_payload_is_401(api):
    header, _, signature = token().split(".")
    forged = f"{header}.{segment(claims(role='operator'))}.{signature}"
    assert api.get("/me", headers=bearer(forged)).status_code == 401
    assert api.get("/operator/status", headers=bearer(forged)).status_code == 401


def test_token_signed_by_another_key_is_401(api):
    assert api.get("/me", headers=bearer(token(key=OTHER_KEY))).status_code == 401


def test_unknown_key_id_is_401(api):
    assert api.get("/me", headers=bearer(token(kid="someone-else"))).status_code == 401


def test_hs256_signed_with_the_public_key_is_401(api):
    # Algorithm confusion: an HMAC "signature" keyed with the public key.
    public = SIGNING_KEY.public_key().public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
    )
    signing_input = f"{segment({'alg': 'HS256', 'typ': 'JWT', 'kid': KID})}.{segment(claims())}"
    mac = hmac.new(public, signing_input.encode(), hashlib.sha256).digest()
    assert api.get("/me", headers=bearer(f"{signing_input}.{b64(mac)}")).status_code == 401


@pytest.mark.parametrize(
    "overrides",
    [
        {"aud": "another-api"},
        {"iss": "https://elsewhere.example"},
        {"sub": None},
        {"exp": None},
        {"iat": None},
        {"role": None},
        {"role": "admin"},
        {"sub": ""},
    ],
)
def test_wrong_or_missing_claims_are_401(api, overrides):
    assert api.get("/me", headers=bearer(token(**overrides))).status_code == 401


def test_jwks_unreachable_is_503(client):
    def down(_token):
        raise jwt.PyJWKClientConnectionError("Fail to fetch data from the url")

    app.dependency_overrides[get_key_resolver] = lambda: down
    try:
        assert client.get("/me", headers=bearer(token())).status_code == 503
    finally:
        app.dependency_overrides.pop(get_key_resolver, None)


def test_unsigned_token_is_401_even_when_jwks_is_unreachable(client):
    def down(_token):
        raise jwt.PyJWKClientConnectionError("Fail to fetch data from the url")

    unsigned = f"{segment({'alg': 'none', 'typ': 'JWT'})}.{segment(claims(role='operator'))}."
    app.dependency_overrides[get_key_resolver] = lambda: down
    try:
        assert client.get("/operator/status", headers=bearer(unsigned)).status_code == 401
    finally:
        app.dependency_overrides.pop(get_key_resolver, None)


def test_operator_routes_need_the_operator_role(api):
    assert api.get("/operator/status").status_code == 401
    assert api.get("/operator/status", headers=bearer(token(role="scout"))).status_code == 403
    r = api.get("/operator/status", headers=bearer(token(role="operator")))
    assert r.status_code == 200
    assert r.json() == {
        "current_season": None,
        "snapshots": [],
        "valuation_models": [],
        "style_build": None,
    }


def test_public_routes_need_no_token(api):
    assert api.get("/health").status_code == 200


PROTECTED_PREFIXES = ("/me", "/operator", "/shortlists", "/reports")


def test_every_protected_route_checks_the_token(api):
    """Every route under a protected prefix declares the bearer check and
    answers 401 without a token. Read from the OpenAPI document, so a new
    route can't slip in unprotected."""
    paths = {
        p: ops for p, ops in app.openapi()["paths"].items() if p.startswith(PROTECTED_PREFIXES)
    }
    assert set(paths) >= {"/me", "/operator/status"}
    for path, ops in paths.items():
        for method, op in ops.items():
            assert {"HTTPBearer": []} in op.get("security", []), f"{method} {path} is unprotected"
            url = re.sub(r"\{[^}]+\}", "1", path)
            assert api.request(method, url).status_code == 401, f"{method} {path} let me in"


def _operator_routes():
    """Every /operator route of every router module in app.routers (read from
    the routers themselves: FastAPI 0.162 wraps included routers in app.routes)."""
    import importlib
    import pkgutil

    from fastapi.routing import APIRoute

    import app.routers as routers

    found = []
    for mod in pkgutil.iter_modules(routers.__path__):
        router = getattr(importlib.import_module(f"app.routers.{mod.name}"), "router", None)
        for r in getattr(router, "routes", []):
            if isinstance(r, APIRoute) and r.path.startswith("/operator"):
                found.append(r)
    return found


def _dependency_calls(dependant):
    for d in dependant.dependencies:
        yield d.call
        yield from _dependency_calls(d)


def test_every_operator_route_requires_the_operator_role():
    """Every route under /operator depends on require_operator. Read from the
    app's routes, so a new operator endpoint can't skip the role check."""
    from app.auth import require_operator

    routes = _operator_routes()
    assert routes, "no operator routes found"
    for r in routes:
        assert require_operator in set(_dependency_calls(r.dependant)), f"{r.path} skips the role"


def test_every_operator_route_refuses_a_scout(api):
    """A valid scout token gets 403 on every method of every /operator path,
    before any body or parameter is read."""
    paths = {p: ops for p, ops in app.openapi()["paths"].items() if p.startswith("/operator")}
    assert "/operator/status" in paths
    scout = bearer(token(role="scout"))
    for path, ops in paths.items():
        url = re.sub(r"\{[^}]+\}", "1", path)
        for method in ops:
            r = api.request(method, url, headers=scout)
            assert r.status_code == 403, f"{method} {path} answered {r.status_code} to a scout"


def test_alembic_ignores_the_auth_schema(engine):
    """apps/web's tables live in `auth` (Drizzle). Alembic must see no drift
    from them, so it never generates a migration that drops or alters them."""
    with engine.begin() as conn:
        conn.execute(text("CREATE SCHEMA IF NOT EXISTS auth"))
        conn.execute(text("CREATE TABLE IF NOT EXISTS auth.alembic_probe (id int primary key)"))
    try:
        config = Config(str(API_ROOT / "alembic.ini"))
        config.cmd_opts = argparse.Namespace(x=[f"db_url={settings.test_database_url}"])
        command.check(config)  # raises if autogenerate finds any difference
    finally:
        with engine.begin() as conn:
            conn.execute(text("DROP TABLE IF EXISTS auth.alembic_probe"))
