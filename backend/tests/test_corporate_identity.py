import json
from datetime import timedelta
from urllib.parse import parse_qs, urlsplit

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from conftest import FIXED_TIME
from opspilot.api import app
from opspilot.identity import password_hash
from opspilot.models import Membership, OIDCIdentity, Organisation, Property, User
from opspilot.oidc import OIDCConfig, get_oidc, oidc_http

ISSUER = "https://id.example.test"
CONFIG = OIDCConfig(ISSUER, ISSUER + "/authorise", ISSUER + "/token", ISSUER + "/keys",
                    "opspilot", "http://127.0.0.1:5177/api/v1/sso/callback", "example-client-secret")


@pytest.mark.parametrize("valid", [True, False])
def test_corporate_flow_checks_id_token_and_uses_a_one_time_browser_exchange(client, db, monkeypatch, valid):
    user = db.scalar(select(User).where(User.username == "supervisor.york"))
    db.add(OIDCIdentity(issuer=ISSUER, subject="subject-42", user_id=user.id))
    db.commit()
    monkeypatch.setenv("OPSPILOT_DEMO", "false")
    monkeypatch.setenv("OPSPILOT_PUBLIC_ORIGIN", "https://testserver")
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    public = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(key.public_key()))
    public["kid"] = "test-key"
    app.dependency_overrides[get_oidc] = lambda: CONFIG
    response = client.get("/api/v1/sso/start", follow_redirects=False)
    assert response.status_code == 303
    parameters = parse_qs(urlsplit(response.headers["location"]).query)
    assert parameters["code_challenge_method"] == ["S256"]
    assert client.post("/api/v1/sessions", json={"username": "supervisor.york", "password": "opspilot-demo"}).status_code == 403

    def identity_provider(request):
        if request.url.path == "/token":
            assert parse_qs(request.content.decode())["code_verifier"]
            return httpx.Response(200, json={"id_token": jwt.encode({
                "iss": ISSUER, "sub": "subject-42", "aud": CONFIG.client_id, "iat": FIXED_TIME,
                "exp": FIXED_TIME + timedelta(minutes=5),
                "nonce": parameters["nonce"][0] if valid else "different-browser",
            }, key, algorithm="RS256", headers={"kid": "test-key"})})
        assert request.url.path == "/keys"
        return httpx.Response(200, json={"keys": [public]})

    app.dependency_overrides[oidc_http] = lambda: httpx.Client(transport=httpx.MockTransport(identity_provider))
    callback = "/api/v1/sso/callback"
    params = {"state": parameters["state"][0], "code": "example-code"}
    browser_cookie = client.cookies.get("opspilot_sso_browser")
    client.cookies.clear()
    assert client.get(callback, params=params).status_code == 401
    client.cookies.set("opspilot_sso_browser", browser_cookie, path=callback)
    result = client.get(callback, params=params, follow_redirects=False)
    if not valid:
        assert result.status_code == 401
        assert client.post("/api/v1/sso/exchange", headers={"Origin": "https://testserver"}).status_code == 401
        return
    assert result.status_code == 303
    assert result.headers["location"] == "/?sso=1"
    assert client.get(callback, params=params).status_code == 401
    exchange = client.post("/api/v1/sso/exchange", headers={"Origin": "https://testserver"})
    assert exchange.status_code == 200 and exchange.json() == {"username": "supervisor.york", "role": "supervisor"}
    assert "__Host-opspilot_session=" in exchange.headers["set-cookie"]
    assert client.post("/api/v1/sso/exchange", headers={"Origin": "https://testserver"}).status_code == 401
    me = client.get("https://testserver/api/v1/me").json()
    assert me["organisation"] == "DEMO" and me["properties"] == ["YORK"]


def test_organisation_limits_policy_admins_and_rejects_cross_organisation_membership(client, db, login):
    db.add(Organisation(code="OTHER", name="Other Hotels"))
    db.flush()
    admin = User(username="admin.other", role="policy_admin", organisation_code="OTHER",
                 password_hash=password_hash("opspilot-demo"))
    db.add_all([Property(code="OTHER-HOTEL", name="Other Hotel", organisation_code="OTHER"), admin])
    db.commit()
    with pytest.raises(IntegrityError), db.begin_nested():
        db.add(Membership(user_id=admin.id, property_code="YORK", organisation_code="OTHER"))
        db.flush()
    demo, other = login("policy.admin"), login("admin.other")
    [demo_version, *_] = client.get("/api/v1/policy-versions", headers=demo).json()
    path = f"/api/v1/policy-versions/{demo_version['id']}"
    assert client.get("/api/v1/policy-versions", headers=other).json() == []
    assert client.get(path, headers=other).status_code == 404
    assert client.post(f"{path}/publish", headers=other).status_code == 404
    assert client.post(f"{path}/simulate", headers=other, json={"minutes_before_check_in": 720}).status_code == 404
    assert client.get("/api/v1/me", headers=other).json()["properties"] == ["OTHER-HOTEL"]
