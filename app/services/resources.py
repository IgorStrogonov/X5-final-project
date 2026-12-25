from datetime import UTC, date, datetime, time, timedelta
from app.repositories.bookings import BookingRepository
from app.repositories.resources import ResourceRepository
from app.services.auth import require_admin
from app.services.bookings import BookingError, OFFICE_TIMEZONE, PENDING_TTL, utc_now

class ResourceService:
    def __init__(self, sessions):
        self.sessions = sessions

    async def create(self, principal, data):
        require_admin(principal)
        async with self.sessions.begin() as session:
            return await ResourceRepository(session).create(data)

    async def get(self, resource_id):
        async with self.sessions() as session:
            return await self._require(session, resource_id)

    async def list(self, is_active, limit, offset):
        async with self.sessions() as session:
            return await ResourceRepository(session).list(is_active, limit, offset)

    async def availability(self, resource_id, day):
        if day in {date.min, date.max}:
            raise BookingError("VALIDATION_ERROR", "Дата выходит за поддерживаемый диапазон", "date")
        start = datetime.combine(day, time.min, tzinfo=OFFICE_TIMEZONE).astimezone(UTC)
        end = datetime.combine(day + timedelta(days=1), time.min, tzinfo=OFFICE_TIMEZONE).astimezone(UTC)
        async with self.sessions() as session:
            await self._require(session, resource_id)
            intervals = await BookingRepository(session).occupied(
                resource_id, start, end, utc_now() - PENDING_TTL
            )
        slots = []
        cursor = start
        for booked_start, booked_end in intervals:
            if booked_start > cursor:
                slots.append({"starts_at": cursor, "ends_at": booked_start})
            cursor = max(cursor, booked_end)
        if cursor < end:
            slots.append({"starts_at": cursor, "ends_at": end})
        return {"resource_id": resource_id, "date": day, "slots": slots}

    @staticmethod
    async def _require(session, resource_id):
        resource = await ResourceRepository(session).get(resource_id)
        if resource is None:
            raise BookingError("NOT_FOUND", "Переговорка не найдена")
        return resource