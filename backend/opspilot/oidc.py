import base64
import hashlib
import hmac
import os
import secrets
from dataclasses import dataclass, field
from datetime import timedelta
from urllib.parse import urlencode, urlsplit

import httpx
import jwt
from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import RedirectResponse
from sqlalchemy import delete

from .database import as_utc
from .http_security import browser_origin, demo_password_enabled, require_browser_origin, set_browser_session
from .identity import Clock, Db, fail, issue_session, token_digest
from .models import OIDCAttempt, OIDCExchange, OIDCIdentity, User
from .sign_in_limits import admit

router = APIRouter(prefix="/api/v1/sso", tags=["Corporate sign-in"])
BROWSER_COOKIE = "opspilot_sso_browser"
EXCHANGE_COOKIE = "opspilot_sso_exchange"
CALLBACK_PATH = "/api/v1/sso/callback"
EXCHANGE_PATH = "/api/v1/sso/exchange"


@dataclass(frozen=True)
class OIDCConfig:
    issuer: str
    authorisation_url: str
    token_url: str
    jwks_url: str
    client_id: str
    redirect_uri: str
    client_secret: str = field(repr=False)

    @property
    def secure_cookie(self):
        return urlsplit(self.redirect_uri).scheme == "https"


def get_oidc() -> OIDCConfig | None:
    keys = ("ISSUER", "AUTHORISATION_URL", "TOKEN_URL", "JWKS_URL", "CLIENT_ID", "REDIRECT_URI", "CLIENT_SECRET")
    values = [os.getenv(f"OPSPILOT_OIDC_{key}", "") for key in keys]
    if not all(values):
        return None
    try:
        for value in values[:4] + [values[5]]:
            endpoint = urlsplit(value)
            local = value == values[5] and demo_password_enabled() and endpoint.hostname in {"localhost", "127.0.0.1"}
            if (endpoint.scheme != "https" and not (local and endpoint.scheme == "http")
                    or not endpoint.hostname or endpoint.username or endpoint.password or endpoint.query
                    or endpoint.fragment or any(ord(char) <= 32 for char in value)):
                return None
        origin = browser_origin()
        if origin is None or values[5] != origin + CALLBACK_PATH:
            return None
    except ValueError:
        return None
    return OIDCConfig(*values)


def oidc_http():
    return httpx.Client(timeout=5.0, follow_redirects=False, trust_env=False)


def rejected():
    return fail(401, "CORPORATE_SIGN_IN_FAILED", "Corporate sign-in could not be verified. Start a new sign-in.")


def verify_identity(client: httpx.Client, config: OIDCConfig, code: str, verifier: str, nonce: str) -> str:
    try:
        auth_method = httpx.BasicAuth(config.client_id, config.client_secret)
        reply = client.post(config.token_url, auth=auth_method, data={
            "grant_type": "authorization_code", "code": code, "redirect_uri": config.redirect_uri,
            "code_verifier": verifier,
        }).raise_for_status().json()
        token = reply["id_token"]
        if not isinstance(token, str) or len(token) > 16_384:
            raise ValueError
        header = jwt.get_unverified_header(token)
        if header.get("alg") != "RS256" or not isinstance(header.get("kid"), str):
            raise ValueError
        keys = client.get(config.jwks_url).raise_for_status().json()["keys"]
        candidates = [key for key in keys if key.get("kid") == header["kid"] and key.get("kty") == "RSA"
                      and key.get("use", "sig") == "sig" and key.get("alg", "RS256") == "RS256"]
        if len(candidates) != 1:
            raise ValueError
        key = jwt.PyJWK.from_dict(candidates[0], algorithm="RS256").key
        if key.key_size < 2048:
            raise ValueError
        claims = jwt.decode(token, key, algorithms=["RS256"], issuer=config.issuer, audience=config.client_id,
                            options={"require": ["iss", "aud", "exp", "iat", "sub", "nonce"]})
        subject, claim_nonce = claims["sub"], claims["nonce"]
        if not 0 < len(subject) <= 255 or not isinstance(claim_nonce, str) or not hmac.compare_digest(claim_nonce, nonce):
            raise ValueError
        if ("azp" in claims or isinstance(claims["aud"], list) and len(claims["aud"]) > 1) and claims.get("azp") != config.client_id:
            raise ValueError
        return subject
    except (httpx.HTTPError, jwt.PyJWTError, ValueError, TypeError, KeyError, AttributeError):
        raise rejected() from None


@router.get("/config")
def sign_in_options(config: OIDCConfig | None = Depends(get_oidc)):
    return {"corporate": config is not None, "demo_password": demo_password_enabled()}


@router.get("/start")
def start(request: Request, db: Db, current_time: Clock, config: OIDCConfig | None = Depends(get_oidc)):
    if config is None:
        raise fail(404, "CORPORATE_SIGN_IN_UNAVAILABLE", "Corporate sign-in is unavailable.")
    admit(db, request, current_time, "corporate")
    state, browser, nonce, verifier = (secrets.token_urlsafe(32) for _ in range(4))
    for model in (OIDCAttempt, OIDCExchange):
        db.execute(delete(model).where(model.expires_at <= current_time))
    db.add(OIDCAttempt(state_hash=token_digest(state), browser_hash=token_digest(browser), nonce=nonce,
                      verifier=verifier, expires_at=current_time + timedelta(minutes=5)))
    db.commit()
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    target = config.authorisation_url + "?" + urlencode({
        "response_type": "code", "client_id": config.client_id, "scope": "openid", "redirect_uri": config.redirect_uri,
        "state": state, "nonce": nonce, "code_challenge": challenge, "code_challenge_method": "S256",
    })
    response = RedirectResponse(target, status_code=303)
    response.set_cookie(BROWSER_COOKIE, browser, max_age=300, httponly=True, secure=config.secure_cookie,
                        samesite="lax", path=CALLBACK_PATH)
    return response


@router.get("/callback")
def callback(request: Request, db: Db, current_time: Clock, code: str = "", state: str = "",
             config: OIDCConfig | None = Depends(get_oidc), client: httpx.Client = Depends(oidc_http)):
    if config is None or not 1 <= len(code) <= 2048 or len(state) != 43:
        raise rejected()
    browser = request.cookies.get(BROWSER_COOKIE, "")
    attempt = db.get(OIDCAttempt, token_digest(state), with_for_update=True)
    if (attempt is None or as_utc(attempt.expires_at) <= current_time
            or not hmac.compare_digest(attempt.browser_hash, token_digest(browser))):
        raise rejected()
    verifier, nonce = attempt.verifier, attempt.nonce
    db.delete(attempt)
    db.commit()
    with client:
        subject = verify_identity(client, config, code, verifier, nonce)
    identity = db.get(OIDCIdentity, (config.issuer, subject))
    user = db.get(User, identity.user_id) if identity else None
    if user is None or not user.active:
        raise rejected()
    exchange = secrets.token_urlsafe(32)
    db.add(OIDCExchange(code_hash=token_digest(exchange), user_id=user.id,
                       expires_at=current_time + timedelta(minutes=1)))
    db.commit()
    response = RedirectResponse("/?sso=1", status_code=303)
    response.delete_cookie(BROWSER_COOKIE, path=CALLBACK_PATH)
    response.set_cookie(EXCHANGE_COOKIE, exchange, max_age=60, httponly=True, secure=config.secure_cookie,
                        samesite="strict", path=EXCHANGE_PATH)
    return response


@router.post("/exchange")
def exchange(request: Request, response: Response, db: Db, current_time: Clock):
    require_browser_origin(request)
    code = request.cookies.get(EXCHANGE_COOKIE, "")
    record = db.get(OIDCExchange, token_digest(code), with_for_update=True) if len(code) == 43 else None
    user = db.get(User, record.user_id) if record and as_utc(record.expires_at) > current_time else None
    if user is None or not user.active:
        raise rejected()
    db.delete(record)
    token = issue_session(db, user, current_time)
    response.delete_cookie(EXCHANGE_COOKIE, path=EXCHANGE_PATH)
    set_browser_session(response, token)
    return {"username": user.username, "role": user.role}
