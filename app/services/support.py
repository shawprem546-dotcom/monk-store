from typing import cast

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import SupportTicket, TicketMessage, User


async def add_ticket_message(
    session: AsyncSession,
    ticket_id: int,
    message: str,
    *,
    user: User | None = None,
    admin_id: int | None = None,
    attachment_file_id: str | None = None,
    attachment_type: str | None = None,
) -> TicketMessage:
    ticket = await session.get(SupportTicket, ticket_id, with_for_update=True)
    if not ticket:
        raise LookupError("Ticket not found")
    if user and ticket.user_id != user.id:
        raise PermissionError("Ticket does not belong to this user")
    if (user is None) == (admin_id is None):
        raise ValueError("Exactly one sender must be supplied")
    row = TicketMessage(
        ticket_id=ticket.id,
        sender_user_id=user.id if user else None,
        sender_admin_id=admin_id,
        message=message[:4000],
        attachment_file_id=attachment_file_id,
        attachment_type=attachment_type,
    )
    session.add(row)
    ticket.status = "answered" if admin_id else "open"
    return row


async def user_ticket(session: AsyncSession, ticket_id: int, user: User) -> SupportTicket | None:
    return cast(
        SupportTicket | None,
        await session.scalar(
            select(SupportTicket).where(
                SupportTicket.id == ticket_id, SupportTicket.user_id == user.id
            )
        ),
    )
