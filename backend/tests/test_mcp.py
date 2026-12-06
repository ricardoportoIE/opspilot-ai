import asyncio

import pytest
from mcp import Client
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from opspilot.api import app
from opspilot.database import now
from opspilot.demo import seed
from opspilot.mcp_client import ToolUnavailable, call_local_tool, get_reservation_reader, reservation_process
from opspilot.models import Enquiry, User
from opspilot.reservation_contract import ReservationLookup
from test_enquiries import enquire


def test_official_sdk_discovers_and_invokes_reservation_tool(test_engine):
    if test_engine.dialect.name != "postgresql":
        pytest.skip("The MCP subprocess requires PostgreSQL.")
    with Session(test_engine) as db:
        seed(db, now())
        users = dict(db.execute(select(User.username, User.id)).all())
    url = test_engine.url.render_as_string(hide_password=False)

    async def verify():
        reference = {"reference": "DEMO-FLEX"}
        async with Client(reservation_process(users["staff.york"], url)) as client:
            tools = (await client.list_tools()).tools
            assert [tool.name for tool in tools] == ["get_reservation_summary"]
            assert set(tools[0].input_schema["properties"]) == {"reference"}
            answer = await client.call_tool("get_reservation_summary", reference)
            allowed = ReservationLookup.model_validate(answer.structured_content)
            assert allowed.reservation.property_code == "YORK"
        async with Client(reservation_process(users["staff.bath"], url)) as client:
            denied = await client.call_tool("get_reservation_summary", reference)
            missing = await client.call_tool("get_reservation_summary", {"reference": "DEMO-MISSING"})
            assert denied.structured_content == missing.structured_content == {
                "status": "NOT_ACCESSIBLE", "reservation": None,
            }

    asyncio.run(verify())
    with pytest.raises(ToolUnavailable):
        asyncio.run(call_local_tool(
            reservation_process(users["staff.york"], url), "get_reservation_summary", {"reference": "DEMO-FLEX"}, 0
        ))


def test_reservation_tool_failure_never_persists_actionable_enquiry(client, db, login):
    def unavailable(actor_id, reference):
        raise ToolUnavailable

    app.dependency_overrides[get_reservation_reader] = lambda: unavailable
    before = db.scalar(select(func.count()).select_from(Enquiry))
    result = enquire(client, login(), "DEMO-EXCEPTION").json()
    assert result["decision"] == "UNDETERMINED"
    assert result["enquiry_id"] is None
    assert result["citations"] == []
    assert result["details"] is None
    assert result["permitted_next_steps"] == ["manual_review"]
    assert db.scalar(select(func.count()).select_from(Enquiry)) == before
