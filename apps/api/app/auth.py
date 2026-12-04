"""Who is calling: verifies the JWT apps/web attaches to protected requests.

apps/web signs in users with Better Auth and, per request, mints a JWT with
its `jwt` plugin. This module checks it on every protected endpoint:

- signature: EdDSA (Ed25519) only, with the public key named by the token's
  `kid`, from apps/web's JWKS endpoint (cached; refetched once for an unknown
  `kid`, so key rotation works). FastAPI never holds a signing secret.
- claims: `iss` and `aud` must match the settings; `exp`, `iat` and `sub` are
  required; `role` must be "scout" or "operator". 30 s of clock leeway.

Anything else is a 401 (an unsigned, tampered, expired or foreign token, or
none at all). A valid token without the operator role on an operator route
is a 403. Use `CurrentUser` or `Operator` on every protected route; the
public football routes stay public.
"""

from collections.abc import Callable
from dataclasses import dataclass
from functools import lru_cache
from typing import Annotated, Any, Literal

import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.config import settings

ALGORITHMS = ["EdDSA"]  # pinned: "none", HS256 and the rest are rejected
LEEWAY_SECONDS = 30
REQUIRED_CLAIMS = ["exp", "iat", "sub", "iss", "aud"]
ROLES = ("scout", "operator")

Role = Literal["scout", "operator"]
KeyResolver = Callable[[str], Any]

bearer = HTTPBearer(auto_error=False, description="A JWT minted by apps/web for the signed-in user")


@dataclass(frozen=True)
class Principal:
    """The verified caller: the Better Auth user id and their role."""

    sub: str
    role: Role


@lru_cache
def jwks_client() -> jwt.PyJWKClient:
    return jwt.PyJWKClient(settings.auth_jwks_url, cache_keys=True, lifespan=300, timeout=5)


def get_key_resolver() -> KeyResolver:
    """Dependency: token -> public key. Tests override it with a local key set."""
    return lambda token: jwks_client().get_signing_key_from_jwt(token).key


def unauthorized(detail: str) -> HTTPException:
    return HTTPException(
        status.HTTP_401_UNAUTHORIZED, detail=detail, headers={"WWW-Authenticate": "Bearer"}
    )


def require_user(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
    resolve_key: Annotated[KeyResolver, Depends(get_key_resolver)],
) -> Principal:
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise unauthorized("Not signed in.")
    token = credentials.credentials
    try:
        # Reject an unsigned or wrong-algorithm token before any key lookup, so
        # it's a 401 even when the JWKS endpoint is unreachable.
        header = jwt.get_unverified_header(token)
        if header.get("alg") not in ALGORITHMS or not header.get("kid"):
            raise jwt.InvalidAlgorithmError("Disallowed algorithm or missing key id.")
        key = resolve_key(token)
        claims = jwt.decode(
            token,
            key,
            algorithms=ALGORITHMS,
            audience=settings.auth_jwt_audience,
            issuer=settings.auth_jwt_issuer,
            leeway=LEEWAY_SECONDS,
            options={"require": REQUIRED_CLAIMS},
        )
    except jwt.PyJWKClientConnectionError as e:
        # The JWKS endpoint (apps/web) is down: we can't check, so say so.
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE, detail="Can't fetch signing keys."
        ) from e
    except jwt.ExpiredSignatureError as e:
        raise unauthorized("Token expired.") from e
    except (jwt.PyJWTError, ValueError) as e:  # PyJWKClientError is a PyJWTError
        raise unauthorized("Invalid token.") from e
    role = claims.get("role")
    if role not in ROLES or not isinstance(claims["sub"], str) or not claims["sub"]:
        raise unauthorized("Invalid token.")
    return Principal(sub=claims["sub"], role=role)


def require_operator(user: Annotated[Principal, Depends(require_user)]) -> Principal:
    if user.role != "operator":
        raise HTTPException(status.HTTP_403_FORBIDDEN, detail="Operators only.")
    return user


CurrentUser = Annotated[Principal, Depends(require_user)]
Operator = Annotated[Principal, Depends(require_operator)]
