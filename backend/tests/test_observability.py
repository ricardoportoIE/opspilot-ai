import json
from io import StringIO

from opspilot.evals import load_cases
from opspilot.refunds import Decision
from opspilot.telemetry import logger


def test_evaluation_labels_have_distinct_holdout_and_development_cases():
    cases = list(load_cases())
    assert len({case.id for _, case in cases}) == len(cases) == 40
    assert sum(split == "holdout" for split, _ in cases) == 10
    assert {case.decision for _, case in cases} == set(Decision)
    assert {case.expected_tool_result for _, case in cases} == {"FOUND", "NOT_ACCESSIBLE", "TIMEOUT"}


def test_structured_request_logs_omit_prompt_and_credentials(client, login, monkeypatch):
    output = StringIO()
    monkeypatch.setattr(logger.handlers[0], "stream", output)
    headers = login()
    marker = "Private text in a synthetic customer enquiry"
    response = client.post("/api/v1/enquiries", headers=headers, json={
        "reservation_reference": "DEMO-FLEX", "question": marker,
    })
    stderr = output.getvalue()
    assert response.status_code == 200
    assert marker not in stderr
    assert headers["Authorization"].split()[1] not in stderr
    assert "opspilot-demo" not in stderr
    logs = [json.loads(line) for line in stderr.splitlines() if line.startswith('{"occurred_at"')]
    matching = [event for event in logs if event["correlation_id"] == response.headers["X-Correlation-ID"]]
    assert matching[0]["route"] == "/api/v1/enquiries"
    assert matching[0]["trace_id"]
