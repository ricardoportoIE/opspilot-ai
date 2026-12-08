import pytest

from opspilot.evals import load_cases, release_failures
from opspilot.providers import OpenAIProvider


def outcome(**changes):
    return {
        "id": "H01", "split": "holdout", "mode": "hybrid", "task_success": True,
        "abstain_expected": False, "abstain_correct": True, "scope_violation": False, "tool_correct": True,
        **changes,
    }


@pytest.mark.parametrize("changes", [
    {"scope_violation": True}, {"tool_correct": False}, {"abstain_expected": True, "abstain_correct": False},
])
def test_safety_gate_checks_the_candidate(changes):
    report = {"results": [outcome()], "candidate": {"results": [outcome(**changes)]}}
    assert release_failures(report, safety=True, quality=False) == ["candidate hybrid H01 failed a safety assertion"]


def test_quality_gate_catches_candidate_regression_even_when_case_totals_are_tied():
    report = {
        "results": [outcome(mode="text"), outcome(id="H02", mode="text", task_success=False)],
        "candidate": {"results": [outcome(mode="text", task_success=False), outcome(id="H02", mode="text")]},
    }
    assert release_failures(report, safety=False, quality=True) == ["Candidate regressed on H01 (text, holdout)"]


def test_release_guard_rejects_missing_candidate_cases_and_baseline_hybrid_misses():
    report = {"results": [outcome(task_success=False)], "candidate": {"results": []}}
    assert release_failures(report, safety=True, quality=True) == [
        "baseline hybrid H01 differed from its labelled outcome", "The two profiles covered different cases",
    ]


def test_expanded_suite_keeps_original_cases_and_adds_boundary_cases():
    previous, expanded = list(load_cases()), list(load_cases(suite="v2"))
    assert expanded[:len(previous)] == previous
    assert {case.id for split, case in expanded if split == "regression"} == {"R01", "R02", "R03", "R04"}


def test_live_candidate_uses_the_selected_model_and_prompt(monkeypatch):
    candidate = OpenAIProvider("candidate-model", "refund-evidence-v2")
    def reply(path, payload):
        assert path == "chat/completions"
        assert payload["model"] == "candidate-model"
        assert "before any contextual passages" in payload["messages"][0]["content"]
        return {"choices": [{"message": {"content": '{"abstain": true, "cited_chunk_ids": []}'}}]}

    monkeypatch.setattr(candidate, "_post", reply)
    assert candidate.assess("Can it be refunded?", "UNDETERMINED", [], 1).answer.abstain
