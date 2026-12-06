import os

from mcp.server import MCPServer
from sqlalchemy.orm import Session

from .database import engine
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


def main():
    # This identity comes from the local application launching the subprocess.
    # It is deliberately absent from the tool's argument schema.
    server = enquiry_server(int(os.environ["OPSPILOT_MCP_ACTOR_ID"]))
    server.run(transport="stdio")


if __name__ == "__main__":
    main()
