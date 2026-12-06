import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from conftest import FIXED_TIME
from opspilot.api import app
from opspilot.models import PolicyChunk, PolicyVersion, Reservation
from opspilot.providers import Assessment, FakeProvider, ModelAssessment, ProviderFailure, get_provider
from test_enquiries import enquire


@pytest.mark.parametrize(("reference", "expected", "version"), [
    ("DEMO-FLEX", "STANDARD_ELIGIBLE", "2026-v1"),
    ("DEMO-NEW", "STANDARD_ELIGIBLE", "2026-v2"),
    ("DEMO-LEGACY", "UNDETERMINED", None),
    ("DEMO-RESTRICTED", "UNDETERMINED", None),
    ("DEMO-NONREF", "EXCEPTION_REVIEW", "2026-v1"),
])
def test_labelled_retrieval_cases(client, login, reference, expected, version):
    result = enquire(client, login(), reference).json()
    assert result["decision"] == expected
    assert [item["version"] for item in result["citations"]] == ([version] if version else [])


def test_restricted_chunks_do_not_enter_context_and_citation_rechecks_access(client, db, login):
    received = []

    class Observed(FakeProvider):
        def assess(self, question, decision, evidence, required_chunk_id):
            received.append([item.chunk_id for item in evidence])
            return super().assess(question, decision, evidence, required_chunk_id)

    app.dependency_overrides[get_provider] = Observed
    denied = enquire(client, login(), "DEMO-RESTRICTED").json()
    assert denied["decision"] == "UNDETERMINED"
    assert not denied["citations"] and not received
    supervisor = login("supervisor.york")
    allowed = enquire(client, supervisor, "DEMO-RESTRICTED").json()
    citation = allowed["citations"][0]
    assert citation["chunk_id"] in received[0]
    path = f"/api/v1/policies/{citation['version_id']}/sections/{citation['section_id']}"
    assert client.get(path, headers=supervisor).status_code == 200
    assert client.get(path, headers=login()).status_code == 404
    assert client.get(path, headers=login("staff.bath")).status_code == 404


def test_model_unknown_citation_causes_abstention(client, login):
    class Unverifiable(FakeProvider):
        def assess(self, question, decision, evidence, required_chunk_id):
            return ModelAssessment(Assessment(abstain=False, cited_chunk_ids=[required_chunk_id, -1]), 0.0)

    app.dependency_overrides[get_provider] = Unverifiable
    response = enquire(client, login(), "DEMO-EXCEPTION").json()
    assert response["decision"] == "UNDETERMINED"
    assert response["permitted_next_steps"] == ["manual_review"]
    assert not response["citations"]


def test_invalid_or_inapplicable_booked_version_routes_to_manual_review(client, db, login):
    old_booking = db.get(Reservation, "DEMO-FLEX")
    newer_booking = db.get(Reservation, "DEMO-NEW")
    old_booking.booked_policy_version = newer_booking.booked_policy_version
    db.commit()
    assert enquire(client, login(), "DEMO-FLEX").json()["decision"] == "UNDETERMINED"


def test_indexing_failure_leaves_draft_unavailable_and_publish_is_atomic(client, db, login):
    class IndexingUnavailable(FakeProvider):
        def embed(self, texts):
            raise ProviderFailure

    admin = login("policy.admin")
    draft = {
        "property_code": "BATH", "rate_plan": "non_refundable", "label": "2026-test", "title": "Bath test policy",
        "visibility": "property", "effective_from": FIXED_TIME.isoformat(),
        "markdown": "## Operational guidance [guidance]\n\nUse the reservation enquiry workspace.",
    }
    assert client.post("/api/v1/policy-versions", json=draft, headers=login()).status_code == 403
    created = client.post("/api/v1/policy-versions", json=draft, headers=admin)
    assert created.status_code == 201
    version_id = created.json()["id"]
    draft_path = f"/api/v1/policy-versions/{version_id}"
    updated = dict(draft, title="Reviewed Bath test policy")
    assert client.patch(draft_path, json=updated, headers=login()).status_code == 403
    assert client.patch(draft_path, json=updated, headers=admin).json()["title"] == updated["title"]
    publish = f"/api/v1/policy-versions/{version_id}/publish"
    app.dependency_overrides[get_provider] = IndexingUnavailable
    assert client.post(publish, headers=admin).status_code == 503
    assert db.get(PolicyVersion, version_id).status == "draft"
    query = select(PolicyChunk).where(PolicyChunk.version_id == version_id)
    assert db.scalar(query) is None
    app.dependency_overrides[get_provider] = FakeProvider
    assert client.post(publish, headers=admin).json()["status"] == "published"
    assert db.scalar(query).section_id == "guidance"
    assert client.post(publish, headers=admin).status_code == 409
    assert client.patch(draft_path, json=draft, headers=admin).json()["detail"]["code"] == "POLICY_IMMUTABLE"
    draft["label"] = "overlap"
    overlap = client.post("/api/v1/policy-versions", json=draft, headers=admin).json()["id"]
    assert client.post(f"/api/v1/policy-versions/{overlap}/publish", headers=admin).status_code == 409


def test_postgresql_prevents_writes_to_published_policy_and_chunks(db):
    if db.get_bind().dialect.name != "postgresql":
        pytest.skip("PostgreSQL trigger verification")
    version = db.get(PolicyVersion, db.get(Reservation, "DEMO-FLEX").booked_policy_version)
    chunk = db.scalar(select(PolicyChunk).where(PolicyChunk.version_id == version.id))
    for record, field in ((version, "title"), (chunk, "passage")):
        with pytest.raises(IntegrityError), db.begin_nested():
            setattr(record, field, "Attempted change")
            db.flush()
