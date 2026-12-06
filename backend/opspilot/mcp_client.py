import asyncio
import os
import sys
from typing import Protocol

from mcp import Client, StdioServerParameters
from pydantic import ValidationError

from .database import database_url
from .execution import TicketResult
from .reservation_contract import ReservationLookup, ReservationSnapshot
from .telemetry import span


class ToolUnavailable(Exception):
    pass


DEFAULT_TIMEOUT_SECONDS = 10


class ReservationReader(Protocol):
    def __call__(self, actor_id: int, reference: str) -> ReservationSnapshot | None: ...


def reservation_process(actor_id: int, url: str) -> StdioServerParameters:
    return StdioServerParameters(
        command=sys.executable,
        args=["-m", "opspilot.mcp_server"],
        env={"DATABASE_URL": url, "OPSPILOT_MCP_ACTOR_ID": str(actor_id)},
    )


async def call_local_tool(
    process: StdioServerParameters, tool: str, arguments: dict, timeout: float,
) -> dict:
    try:
        with span("mcp.call", tool=tool):
            async with asyncio.timeout(timeout), Client(process) as client:
                response = await client.call_tool(tool, arguments)
                if response.is_error or response.structured_content is None:
                    raise ToolUnavailable
                return response.structured_content
    except Exception:
        # SDK transport errors may contain process or request data.
        raise ToolUnavailable("The local tool is temporarily unavailable.") from None


def read_reservation(actor_id: int, reference: str, *, timeout_seconds: float | None = None) -> ReservationSnapshot | None:
    timeout = float(os.getenv("OPSPILOT_MCP_TIMEOUT_SECONDS", DEFAULT_TIMEOUT_SECONDS)) if timeout_seconds is None else timeout_seconds
    response = asyncio.run(call_local_tool(
        reservation_process(actor_id, database_url()), "get_reservation_summary",
        {"reference": reference.upper()}, timeout,
    ))
    try:
        lookup = ReservationLookup.model_validate(response)
    except ValidationError:
        raise ToolUnavailable("The reservation tool returned an invalid response.") from None
    if lookup.status == "NOT_ACCESSIBLE" and lookup.reservation is None:
        return None
    if lookup.status == "FOUND" and lookup.reservation and lookup.reservation.reference == reference.upper():
        return lookup.reservation
    raise ToolUnavailable("The reservation tool returned an invalid response.")


def get_reservation_reader() -> ReservationReader:
    return read_reservation


def executor_process(url: str) -> StdioServerParameters:
    return StdioServerParameters(
        command=sys.executable,
        args=["-m", "opspilot.mcp_server"],
        env={"DATABASE_URL": url, "OPSPILOT_MCP_EXECUTOR": "worker"},
    )


def write_ticket(request_id: str, revision: int, execution_key: str) -> TicketResult:
    response = asyncio.run(call_local_tool(
        executor_process(database_url()), "create_exception_ticket",
        {"request_id": request_id, "revision": revision, "execution_key": execution_key},
        float(os.getenv("OPSPILOT_MCP_TIMEOUT_SECONDS", DEFAULT_TIMEOUT_SECONDS)),
    ))
    try:
        return TicketResult.model_validate(response)
    except ValidationError:
        raise ToolUnavailable("The execution tool returned an invalid response.") from None
