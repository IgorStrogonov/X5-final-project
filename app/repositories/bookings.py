from datetime import datetime
from uuid import UUID
from sqlalchemy import func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from app.models import Booking, BookingIdempotency, Resource, User

ACTIVE_STATUSES = ("pending", "confirmed")

class BookingRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def lock_user(self, user_id: int) -> bool:
        query = select(User.id).where(User.id == user_id).with_for_update()
        return await self.session.scalar(query) is not None

    async def resource(self, resource_id: int) -> Resource | None:
        return await self.session.get(Resource, resource_id)

    async def replay(self, user_id: int, key: UUID) -> BookingIdempotency | None:
        return await self.session.get(BookingIdempotency, (user_id, key))

    async def expire_pending(self, user_id: int, resource_id: int, cutoff: datetime) -> None:
        expired = (
            select(Booking.id)
            .where(
                Booking.status == "pending",
                Booking.created_at <= cutoff,
                or_(Booking.user_id == user_id, Booking.resource_id == resource_id),
            )
            .order_by(Booking.id)
            .with_for_update()
            .cte()
        )
        await self.session.execute(
            update(Booking)
            .where(Booking.id.in_(select(expired.c.id)))
            .values(status="cancelled")
        )

    async def active_count(self, user_id: int, now: datetime) -> int:
        return await self.session.scalar(
            select(func.count()).select_from(Booking).where(
                Booking.user_id == user_id,
                Booking.status.in_(ACTIVE_STATUSES),
                Booking.ends_at > now,
            )
        )

    async def has_overlap(self, resource_id: int, start: datetime, end: datetime) -> bool:
        occupied = func.tstzrange(Booking.starts_at, Booking.ends_at, "[)")
        requested = func.tstzrange(start, end, "[)")
        matching = select(Booking.id).where(
            Booking.resource_id == resource_id,
            Booking.status.in_(ACTIVE_STATUSES),
            occupied.bool_op("&&")(requested),
        )
        return bool(await self.session.scalar(select(matching.exists())))

    async def insert(self, booking: Booking) -> Booking:
        self.session.add(booking)
        await self.session.flush()
        return booking

    def save_replay(self, result: BookingIdempotency) -> None:
        self.session.add(result)

    async def get(self, booking_id: int, *, lock: bool = False) -> Booking | None:
        query = select(Booking).where(Booking.id == booking_id)
        if lock:
            query = query.with_for_update()
        return await self.session.scalar(query)

    async def list_owned(
        self, user_id, resource_id, status, lower, upper, sort, limit, offset
    ):
        filters = [Booking.user_id == user_id]
        if resource_id is not None:
            filters.append(Booking.resource_id == resource_id)
        if status is not None:
            filters.append(Booking.status == status)
        if lower is not None:
            filters.append(Booking.starts_at >= lower)
        if upper is not None:
            filters.append(Booking.starts_at < upper)
        order_field = {"starts_at": Booking.starts_at, "created_at": Booking.created_at}[sort.lstrip("-")]
        order = order_field.desc() if sort.startswith("-") else order_field.asc()
        total = await self.session.scalar(select(func.count()).select_from(Booking).where(*filters))
        rows = await self.session.scalars(
            select(Booking).where(*filters).order_by(order, Booking.id).limit(limit).offset(offset)
        )
        return rows.all(), total

    async def occupied(self, resource_id, start, end, cutoff):
        interval = func.tstzrange(Booking.starts_at, Booking.ends_at, "[)")
        requested = func.tstzrange(start, end, "[)")
        rows = await self.session.execute(
            select(Booking.starts_at, Booking.ends_at)
            .where(
                Booking.resource_id == resource_id,
                Booking.status.in_(ACTIVE_STATUSES),
                or_(Booking.status == "confirmed", Booking.created_at > cutoff),
                interval.bool_op("&&")(requested),
            )
            .order_by(Booking.starts_at)
        )
        return rows.all()

    async def expire_batch(self, cutoff, batch_size: int = 100) -> int:
        expired = (
            select(Booking.id)
            .where(Booking.status == "pending", Booking.created_at <= cutoff)
            .order_by(Booking.id)
            .limit(batch_size)
            .with_for_update(skip_locked=True)
            .cte()
        )
        rows = await self.session.scalars(
            update(Booking)
            .where(Booking.id.in_(select(expired.c.id)))
            .values(status="cancelled")
            .returning(Booking.id)
        )
        return len(rows.all())

    async def lock_resource_for_booking(self, resource_id: int) -> bool | None:
        query = (
            select(Resource.is_active)
            .where(Resource.id == resource_id)
            .with_for_update(key_share=True)
        )
        return await self.session.scalar(query)