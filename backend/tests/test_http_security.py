from datetime import timedelta

from conftest import FIXED_TIME
from opspilot.api import app
from opspilot.database import now
from opspilot.http_security import MAX_API_BODY, MAX_DOCUMENT_BODY
from opspilot.mcp_client import get_reservation_reader
from opspilot.models import Reservation

ORIGIN = "http://127.0.0.1:5177"
CREDENTIALS = {"username": "staff.york", "password": "opspilot-demo"}
ENQUIRY = {"reservation_reference": "DEMO-FLEX", "question": "Is a refund available?"}


def test_browser_sessions_require_configured_origin_for_mutations_and_revoke_at_logout(client):
    sign_in = "/api/v1/sessions?browser=true"
    assert client.post(sign_in, json=CREDENTIALS).status_code == 403
    assert client.post(sign_in, headers={"Origin": "https://other.example.test"}, json=CREDENTIALS).status_code == 403
    response = client.post(sign_in, headers={"Origin": ORIGIN}, json=CREDENTIALS)
    assert response.status_code == 200 and "token" not in response.json()
    cookie = response.headers["Set-Cookie"]
    assert "HttpOnly" in cookie and "SameSite=strict" in cookie and "Path=/" in cookie
    assert client.get("/api/v1/me").json()["username"] == "staff.york"
    assert client.post("/api/v1/enquiries", json=ENQUIRY).status_code == 403
    assert client.get("/api/v1/me").status_code == 200
    assert client.post("/api/v1/enquiries", headers={"Origin": ORIGIN}, json=ENQUIRY).status_code == 200
    assert client.delete("/api/v1/sessions/current", headers={"Origin": ORIGIN}).status_code == 204
    assert client.get("/api/v1/me").status_code == 401


def test_https_browser_session_has_host_bound_secure_cookie_and_security_headers(client, monkeypatch):
    monkeypatch.setenv("OPSPILOT_PUBLIC_ORIGIN", "https://testserver")
    response = client.post("https://testserver/api/v1/sessions?browser=true",
                           headers={"Origin": "https://testserver"}, json=CREDENTIALS)
    cookie = response.headers["Set-Cookie"]
    assert response.status_code == 200
    assert cookie.startswith("__Host-opspilot_session=") and "Secure" in cookie and "Domain=" not in cookie
    assert response.headers["Cache-Control"] == "no-store"
    assert response.headers["X-Content-Type-Options"] == "nosniff"
    assert response.headers["X-Frame-Options"] == "DENY"
    assert client.get("https://testserver/api/v1/me").status_code == 200


def test_password_attempt_limit_is_case_insensitive_and_recovers_in_next_window(client):
    for attempt in range(10):
        response = client.post("/api/v1/sessions", json={
            "username": "staff.york" if attempt % 2 else "STAFF.YORK", "password": "incorrect-demo-password",
        })
        assert response.status_code == 401
    denied = client.post("/api/v1/sessions", json=CREDENTIALS)
    assert denied.status_code == 429 and 0 < int(denied.headers["Retry-After"]) <= 300
    app.dependency_overrides[now] = lambda: FIXED_TIME + timedelta(minutes=5)
    assert client.post("/api/v1/sessions", json=CREDENTIALS).status_code == 200


def test_body_limit_applies_to_declared_and_streamed_input(client, login):
    path = "/api/v1/enquiries"
    oversized = b" " * (MAX_API_BODY + 1)
    assert client.post(path, headers=login(), content=oversized).status_code == 413
    streamed = iter([b" " * (MAX_API_BODY // 2), b" " * (MAX_API_BODY // 2 + 1)])
    result = client.post(path, headers={**login(), "Content-Type": "application/json"}, content=streamed)
    assert result.status_code == 413 and result.json()["detail"]["code"] == "REQUEST_TOO_LARGE"
    upload = "/api/v1/policy-document-imports?property_code=YORK&rate_plan=flexible"
    assert client.post(upload, headers=login("policy.admin"), content=b" " * (MAX_DOCUMENT_BODY + 1)).status_code == 413


def test_enquiry_rechecks_property_access_after_reservation_lookup(client, db, login):
    records = {"DEMO-BATH": db.get(Reservation, "DEMO-BATH")}
    app.dependency_overrides[get_reservation_reader] = lambda: lambda actor_id, ref: records.get(ref)
    response = client.post("/api/v1/enquiries", headers=login(), json={
        **ENQUIRY, "reservation_reference": "DEMO-BATH",
    })
    assert response.status_code == 404
    assert "details" not in response.json()
