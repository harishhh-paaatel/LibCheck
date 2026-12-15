from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.models.reservation import Reservation


class ReservationCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    book_id: int


class ReservationBookRef(BaseModel):
    id: int
    title: str


class ReservationUserRef(BaseModel):
    id: int
    name: str
    email: str


class ReservationOut(BaseModel):
    id: int
    book: ReservationBookRef
    user: ReservationUserRef
    status: Literal["queued", "ready", "fulfilled", "cancelled", "expired"]
    created_at: datetime
    queue_position: int | None = Field(description="1 = first in line; only while active")
    hold_expires_at: datetime | None = Field(description="When a held copy goes to the next person")
    hold_expired: bool = Field(description="Ready, but the hold time has passed")
    held_copy_barcode: str | None

    @classmethod
    def from_reservation(cls, r: Reservation, now: datetime) -> "ReservationOut":
        active = r.status in ("queued", "ready")
        return cls(
            id=r.id,
            book=ReservationBookRef(id=r.book.id, title=r.book.title),
            user=ReservationUserRef(id=r.user.id, name=r.user.name, email=r.user.email),
            status=r.status,
            created_at=r.created_at,
            queue_position=r.queue_position if active else None,
            hold_expires_at=r.hold_expires_at if r.status == "ready" else None,
            hold_expired=r.status == "ready"
            and r.hold_expires_at is not None
            and r.hold_expires_at <= now,
            held_copy_barcode=r.held_copy.barcode if r.status == "ready" and r.held_copy else None,
        )
