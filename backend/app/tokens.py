"""Bearer access tokens, as sent by the my.e-infra.cz portal on behalf of its signed-in user.

A token is checked by OAuth 2.0 token introspection (RFC 7662) at the identity provider. The user's
profile and entitlements are then read from the userinfo endpoint, which is where the provider
releases them. Results are cached briefly under a hash of the token; the token itself is never
stored or logged.
"""

import hashlib
import logging
import time
from dataclasses import dataclass, field

import httpx

from .cache import TTLCache
from .config import get_settings

log = logging.getLogger(__name__)

# Replaced in tests.
http = httpx.Client(timeout=5)
_cache = TTLCache()
_METADATA_TTL = 3600


class TokenCheckUnavailable(Exception):
    """The identity provider could not be asked, so the token is neither accepted nor refused."""


@dataclass(frozen=True)
class VerifiedToken:
    claims: dict = field(default_factory=dict)
    scopes: tuple[str, ...] = ()


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def clear_cache() -> None:
    _cache.clear()


def _metadata() -> dict:
    issuer = get_settings().oidc_issuer.rstrip("/")
    key = "metadata:" + issuer
    metadata = _cache.get(key)
    if metadata is None:
        try:
            r = http.get(issuer + "/.well-known/openid-configuration")
            r.raise_for_status()
            metadata = r.json()
        except (httpx.HTTPError, ValueError) as e:
            raise TokenCheckUnavailable(f"OIDC metadata could not be read: {e}") from e
        _cache.set(key, metadata, _METADATA_TTL)
    return metadata


def _introspect(token: str) -> dict:
    s = get_settings()
    url = s.oidc_introspection_url or _metadata().get("introspection_endpoint")
    if not url:
        raise TokenCheckUnavailable("The identity provider has no introspection endpoint")
    try:
        r = http.post(
            url,
            data={"token": token, "token_type_hint": "access_token"},
            auth=(s.oidc_client_id, s.oidc_client_secret),
            headers={"Accept": "application/json"},
        )
    except httpx.HTTPError as e:
        raise TokenCheckUnavailable(f"Introspection failed: {e}") from e
    if r.status_code != 200:
        # Never the caller's fault: a bad token is answered with 200 {"active": false}.
        raise TokenCheckUnavailable(f"Introspection answered HTTP {r.status_code}")
    try:
        data = r.json()
    except ValueError as e:
        raise TokenCheckUnavailable("Introspection did not answer with JSON") from e
    return data if isinstance(data, dict) else {}


def _userinfo(token: str, sub: str) -> dict:
    """Profile and entitlements of the token's user; empty when the provider does not give them."""
    try:
        url = _metadata().get("userinfo_endpoint")
        if not url:
            return {}
        r = http.get(url, headers={"Authorization": f"Bearer {token}", "Accept": "application/json"})
        r.raise_for_status()
        data = r.json()
    except (TokenCheckUnavailable, httpx.HTTPError, ValueError) as e:
        log.warning("Userinfo could not be read, continuing with the introspection claims only: %s", e)
        return {}
    if not isinstance(data, dict) or str(data.get("sub")) != sub:
        log.warning("Userinfo answered for a different subject; ignoring it")
        return {}
    return data


def verify(token: str) -> VerifiedToken | None:
    """The claims of an active access token, or None when it must not be accepted.

    Raises TokenCheckUnavailable when the identity provider cannot be asked.
    """
    s = get_settings()
    if not token or not s.bearer_enabled:
        return None
    key = "token:" + token_hash(token)
    cached = _cache.get(key)
    if cached is not None:
        return cached

    data = _introspect(token)
    now = int(time.time())
    exp = data.get("exp")
    if not data.get("active") or not data.get("sub"):
        return None
    if isinstance(exp, int | float) and exp <= now:
        return None
    if data.get("iss") and str(data["iss"]).rstrip("/") != s.oidc_issuer.rstrip("/"):
        log.warning("Refused a token of another issuer")
        return None
    if s.allowed_client_id_set and data.get("client_id") not in s.allowed_client_id_set:
        log.warning("Refused a token issued to client %r", data.get("client_id"))
        return None

    scope = data.get("scope") or []
    scopes = tuple(scope.split()) if isinstance(scope, str) else tuple(str(x) for x in scope)
    sub = str(data["sub"])
    claims = {**data, **_userinfo(token, sub), "sub": sub}
    verified = VerifiedToken(claims=claims, scopes=scopes)

    ttl = s.token_cache_seconds
    if isinstance(exp, int | float):
        ttl = min(ttl, exp - now)
    _cache.set(key, verified, ttl)
    return verified
