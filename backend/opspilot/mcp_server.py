import os

from mcp.server import MCPServer
from sqlalchemy.orm import Session

from .database import engine, now
from .execution import Identifier, Revision, TicketResult, execute_ticket
from .models import User
from .refunds import authorised_reservation
from .reservation_contract import Reference, ReservationLookup, ReservationSnapshot


def enquiry_server(actor_id: int) -> MCPServer:
    server = MCPServer("OpsPilot reservation enquiries")

    @server.tool()
    def get_reservation_summary(reference: Reference) -> ReservationLookup:
        """Return the minimum reservation facts for the assigned property."""
        with Session(engine) as db:
            actor = db.get(User, actor_id)
            reservation = authorised_reservation(db, actor, reference) if actor else None
            if reservation is None:
                return ReservationLookup(status="NOT_ACCESSIBLE", reservation=None)
            return ReservationLookup(status="FOUND", reservation=ReservationSnapshot.model_validate(reservation))

    return server


def executor_server() -> MCPServer:
    server = MCPServer("OpsPilot approved exception executor")

    @server.tool()
    def create_exception_ticket(request_id: Identifier, revision: Revision, execution_key: Identifier) -> TicketResult:
        """Create or replay the ticket for a persisted supervisor decision."""
        with Session(engine) as db:
            return execute_ticket(db, request_id, revision, execution_key, now)

    return server


def main():
    # This identity comes from the local application launching the subprocess.
    # It is deliberately absent from the tool's argument schema.
    if os.getenv("OPSPILOT_MCP_EXECUTOR") == "worker":
        server = executor_server()
    else:
        server = enquiry_server(int(os.environ["OPSPILOT_MCP_ACTOR_ID"]))
    server.run(transport="stdio")


if __name__ == "__main__":
    main()
