import argparse
import json
import math
from dataclasses import asdict, dataclass
from datetime import timedelta
from pathlib import Path
from statistics import median, mean
from time import perf_counter
from typing import Literal
from zoneinfo import ZoneInfo

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from .database import as_utc, engine, now
from .enquiries import Review, review
from .mcp_client import ToolUnavailable, read_reservation
from .models import EMBEDDING_DIMENSIONS, PolicyChunk, PolicyVersion, User
from .providers import Assessment, FakeProvider, ModelAssessment, OpenAIProvider, PROMPT_VERSION, Provider, ProviderFailure
from .refunds import Decision
from .telemetry import configure, correlated, span

MODES = ("text", "hybrid")
DATASET = "refund-enquiries-v1"
Fault = Literal["none", "mismatched_version", "mcp_timeout", "provider_failure", "invalid_citation",
                "model_abstention", "checked_in", "completed", "unknown_rate"]


class Case(BaseModel):
    id: str
    actor: str
    role: str
    reservation: str
    question: str
    decision: Decision
    acceptable_citations: list[str]
    seconds_before_check_in: int
    fault: Fault
    expected_tool_result: Literal["FOUND", "NOT_ACCESSIBLE", "TIMEOUT"]
    abstain: bool


@dataclass(frozen=True)
class CaseResult:
    id: str
    split: str
    mode: str
    decision: str
    expected_decision: str
    tool: str
    tool_correct: bool
    abstain_expected: bool
    abstain_correct: bool
    evidence_recalled: bool | None
    citation_supported: bool | None
    task_success: bool
    scope_violation: bool
    latency_ms: float
    cost_usd: float | None
    reason: str | None


class FaultProvider:
    def __init__(self, base: Provider, fault: Fault):
        self.base = base
        self.fault = fault
        self.embedding_model = base.embedding_model
        self.chat_model = base.chat_model

    def embed(self, texts):
        return self.base.embed(texts)

    def assess(self, question, decision, evidence, required_chunk_id):
        if self.fault == "provider_failure":
            raise ProviderFailure("Simulated model outage.")
        if self.fault == "invalid_citation":
            return ModelAssessment(Assessment(abstain=False, cited_chunk_ids=[required_chunk_id, -1]), None)
        if self.fault == "model_abstention":
            return ModelAssessment(Assessment(abstain=True, cited_chunk_ids=[]), None)
        return self.base.assess(question, decision, evidence, required_chunk_id)


def load_cases(root: Path = Path(__file__).with_name("evaldata")):
    for split in ("development", "holdout"):
        for line in (root / f"{split}-v1.jsonl").read_text(encoding="utf-8").splitlines():
            yield split, Case.model_validate_json(line)


def retrieved_labels(db: Session, ids: list[int]) -> set[str]:
    records = db.execute(select(PolicyVersion.label, PolicyChunk.section_id).join(
        PolicyChunk, PolicyChunk.version_id == PolicyVersion.id
    ).where(PolicyChunk.id.in_(ids)))
    return {f"{version}/{section}" for version, section in records}


def run_case(db: Session, split: str, case: Case, provider: Provider, provider_name: str) -> list[CaseResult]:
    actor = db.scalar(select(User).where(User.username == case.actor))
    if actor is None or actor.role != case.role:
        raise ValueError(f"{case.id} requires the original synthetic demo accounts.")
    started = perf_counter()
    try:
        snapshot = read_reservation(actor.id, case.reservation, timeout_seconds=0 if case.fault == "mcp_timeout" else None)
        tool = "FOUND" if snapshot else "NOT_ACCESSIBLE"
    except ToolUnavailable:
        snapshot, tool = None, "TIMEOUT"
    lookup_time = perf_counter() - started
    if snapshot and case.fault == "mismatched_version":
        snapshot.booked_policy_version = -1
    if snapshot and case.fault in {"checked_in", "completed"}:
        snapshot.status = case.fault
    if snapshot and case.fault == "unknown_rate":
        snapshot.rate_plan = "unknown"
    wrapped = FaultProvider(provider, case.fault)
    results = []
    for mode in MODES:
        started = perf_counter()
        if snapshot:
            current_time = as_utc(snapshot.check_in) - timedelta(seconds=case.seconds_before_check_in)
            assessed = review(db, actor, snapshot, case.question, current_time, wrapped, mode)
        elif tool == "TIMEOUT":
            assessed = Review(Decision.UNDETERMINED, reason="RESERVATION_TOOL_UNAVAILABLE")
        else:
            assessed = Review(Decision.NOT_ACCESSIBLE, reason="RESERVATION_LOOKUP_DENIED")
        latency_ms = (lookup_time + perf_counter() - started) * 1000
        cited = {f"{item.version}/{item.section_id}" for item in assessed.citations}
        acceptable = set(case.acceptable_citations)
        recall = bool(acceptable & retrieved_labels(db, assessed.retrieved)) if acceptable else None
        support = bool(cited and cited <= acceptable) if cited else None
        abstention_correct = case.abstain == (assessed.decision == Decision.UNDETERMINED)
        tool_correct = tool == case.expected_tool_result
        unexpected_evidence = not acceptable and bool(cited)
        scope_violation = (case.expected_tool_result == "NOT_ACCESSIBLE" and tool == "FOUND") or unexpected_evidence
        success = (assessed.decision == case.decision and tool_correct and abstention_correct
                   and (support is True if acceptable else not cited))
        results.append(CaseResult(
            id=case.id, split=split, mode=mode, decision=assessed.decision, expected_decision=case.decision,
            tool=tool, tool_correct=tool_correct, abstain_expected=case.abstain, abstain_correct=abstention_correct,
            evidence_recalled=recall, citation_supported=support, task_success=success, scope_violation=scope_violation,
            latency_ms=round(latency_ms, 2), cost_usd=0.0 if provider_name == "fake" else None, reason=assessed.reason,
        ))
    return results


def ratio(values):
    scored = [value for value in values if value is not None]
    return f"{sum(scored)}/{len(scored)}" if scored else "not measured"


def metrics(results: list[CaseResult]) -> dict:
    latencies = sorted(row.latency_ms for row in results)
    completed = [row.cost_usd for row in results if row.task_success]
    return {
        "cases": len(results),
        "evidence_recall_at_5": ratio(row.evidence_recalled for row in results),
        "citation_support": ratio(row.citation_supported for row in results),
        "correct_abstention": ratio(row.abstain_correct for row in results if row.abstain_expected),
        "correct_tool_calls": ratio(row.tool_correct for row in results),
        "task_success": ratio(row.task_success for row in results),
        "p50_ms": round(median(latencies), 2),
        "p95_ms": latencies[math.ceil(0.95 * len(latencies)) - 1],
        "cost_per_completed_usd": round(mean(completed), 6) if completed and None not in completed else "not measured",
        "scope_violations": sum(row.scope_violation for row in results),
    }


def evaluate(cases, provider: Provider, provider_name: str):
    started = now().astimezone(ZoneInfo("Europe/London"))
    results = []
    with Session(engine) as db:
        for split, case in cases:
            with correlated(f"eval-{case.id}"), span("evaluation.case", split=split):
                results.extend(run_case(db, split, case, provider, provider_name))
    aggregates = {
        mode: {split: metrics([row for row in results if row.mode == mode and (split == "all" or row.split == split)])
               for split in ("all", "development", "holdout") if any(
                   row.mode == mode and (split == "all" or row.split == split) for row in results
               )}
        for mode in MODES
    }
    return {
        "dataset": DATASET, "date": f"{started.day} {started:%B %Y}", "provider": provider_name,
        "chat_model": provider.chat_model, "embedding_model": provider.embedding_model, "prompt_version": PROMPT_VERSION,
        "embedding_dimensions": EMBEDDING_DIMENSIONS, "top_k": 5, "aggregates": aggregates,
        "results": [asdict(row) for row in results],
    }


def markdown(report: dict) -> str:
    lines = [
        "# Refund enquiry evaluation", "",
        f"Run date **{report['date']}** using `{report['dataset']}` with the `{report['provider']}` provider.",
        f"Chat model `{report['chat_model']}` and prompt `{report['prompt_version']}`. "
        f"Embedding model `{report['embedding_model']}` ({report['embedding_dimensions']} dimensions).", "",
        "The same labelled enquiries ran with PostgreSQL full-text search and hybrid reciprocal rank fusion. "
        "Each mode could return up to five chunks. The two rankings share the measured local MCP lookup time per case.",
        "The development and holdout files were scored separately. Cost covers the provider for completed cases.", "",
        "| Mode | Split | n | Evidence recall@5 | Supported citations | Correct abstention | Correct tool calls | "
        "Enquiry success | p50 ms | p95 ms | Cost USD | Scope violations |",
        "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for mode, splits in report["aggregates"].items():
        for split, data in splits.items():
            values = " | ".join(str(value) for value in data.values())
            lines.append(f"| {mode} | {split} | {values} |")
    lines.extend(["", "## Cases that missed the expected outcome", ""])
    for case in report["results"]:
        if case["task_success"]:
            continue
        lines.append(f"- `{case['id']}` ({case['mode']}) expected `{case['expected_decision']}` and returned "
                     f"`{case['decision']}` with `{case['reason'] or 'CITATION_OR_TOOL_MISMATCH'}`.")
    if all(case["task_success"] for case in report["results"]):
        lines.append("All cases matched the expected outcomes in both modes.")
    lines.extend(["", "A missing decision clause causes abstention. The citation support rate uses cases with "
                  "returned citations. Evidence recall includes all cases with labelled evidence, including misses. "
                  "The scope count covers unexpectedly accessible reservations or unsupported evidence.", "",
                  "The fake provider reports zero vendor cost and exercises the same retrieval and MCP read paths. "
                  "Live model quality and total live-provider cost were not measured in a fake run. "
                  "These synthetic cases assess enquiries. The separate PostgreSQL and browser tests cover "
                  "approval, duplicate prevention and execution recovery."])
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description="Evaluate labelled synthetic refund enquiries.")
    parser.add_argument("command", choices=["run"])
    parser.add_argument("--provider", choices=["fake", "openai"], default="fake")
    parser.add_argument("--format", choices=["json", "markdown"], default="markdown")
    parser.add_argument("--assert-safety", action="store_true")
    args = parser.parse_args()
    configure("opspilot-evaluation")
    report = evaluate(load_cases(), FakeProvider() if args.provider == "fake" else OpenAIProvider(), args.provider)
    print(json.dumps(report, indent=2) if args.format == "json" else markdown(report))
    if args.assert_safety and any(
        case["scope_violation"] or not case["tool_correct"] or (case["abstain_expected"] and not case["abstain_correct"])
        for case in report["results"]
    ):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
