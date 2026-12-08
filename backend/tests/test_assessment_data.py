import json

from opspilot.api import app
from opspilot.models import EMBEDDING_DIMENSIONS
from opspilot.providers import OpenAIProvider, get_provider


def test_assessment_restricts_outbound_content_and_scopes_the_audit(client, login, monkeypatch):
    class ObservedProvider(OpenAIProvider):
        embedding_model = "fake-word-hash-128-v1"

        def __init__(self):
            super().__init__("contract-test")
            self.embedding_model = "fake-word-hash-128-v1"

    provider = ObservedProvider()
    payloads = []

    def provider_reply(path, payload):
        payloads.append(json.dumps(payload))
        if path == "embeddings":
            return {"model": provider.embedding_model, "data": [
                {"index": 0, "embedding": [1.0] * EMBEDDING_DIMENSIONS},
            ]}
        facts = json.loads(payload["messages"][1]["content"])
        assert set(facts) == {"decision", "evidence"}
        assert len(facts["evidence"]) == 1
        assert "at least 48 hours" in facts["evidence"][0]["passage"]
        return {"choices": [{"message": {"content": json.dumps({
            "abstain": False, "cited_chunk_ids": [facts["evidence"][0]["chunk_id"]],
        })}}]}

    monkeypatch.setattr(provider, "_post", provider_reply)
    app.dependency_overrides[get_provider] = lambda: provider
    staff = login()
    marker = "Avery Example, avery@example.test, reservation DEMO-FLEX"
    response = client.post("/api/v1/enquiries", headers=staff,
                           json={"reservation_reference": "DEMO-FLEX", "question": marker})
    assert response.status_code == 200 and response.json()["decision"] == "STANDARD_ELIGIBLE"
    assert len(payloads) >= 1
    assert all("Avery" not in payload and "example.test" not in payload and "DEMO-FLEX" not in payload
               for payload in payloads)
    path = f"/api/v1/enquiries/{response.json()['enquiry_id']}/assessment-audit"
    assert client.get(path, headers=staff).status_code == 404
    assert client.get(path, headers=login("staff.bath")).status_code == 404
    result = client.get(path, headers=login("supervisor.york")).json()
    assert result["model"] == "contract-test" and result["model_attempted"]
    assert result["prompt_version"] == "refund-evidence-v1"
    assert result["correlation_id"] == response.headers["X-Correlation-ID"]
    assert set(result["cited_ids"]) <= set(result["retrieved_ids"])
    assert marker not in json.dumps(result)
