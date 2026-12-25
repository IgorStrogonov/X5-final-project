import os
from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import uuid4
import pytest
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from app.models import Booking, BookingIdempotency, Resource, User
from app.services.bookings import BookingService, CalendarDay

NOW = datetime(2030, 1, 7, 6, tzinfo=UTC)

class WeekdayCalendar:
    async def check_day(self, day):
        return CalendarDay(day.weekday() < 5)

@dataclass
class Fixtures:
    sessions: async_sessionmaker
    service: BookingService
    user_ids: list[int]
    room_ids: list[int]

@pytest.fixture
async def project():
    url = os.environ.get("TEST_DATABASE_URL")
    if url is None:
        pytest.fail("Set TEST_DATABASE_URL to a migrated PostgreSQL test database")
    engine = create_async_engine(url)
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    try:
        async with sessions.begin() as session:
            users = [
                User(username=f"test-{uuid4().hex}", password_hash="disabled-test-account", role="employee")
                for _ in range(5)
            ]
            rooms = [
                Resource(name=f"Test room {index}", capacity=6, is_active=index < 6)
                for index in range(7)
            ]
            session.add_all([*users, *rooms])
            await session.flush()
            user_ids = [user.id for user in users]
            room_ids = [room.id for room in rooms]
        service = BookingService(sessions, WeekdayCalendar(), clock=lambda: NOW)
        try:
            yield Fixtures(sessions, service, user_ids, room_ids)
        finally:
            async with sessions.begin() as session:
                await session.execute(delete(BookingIdempotency).where(BookingIdempotency.user_id.in_(user_ids)))
                await session.execute(delete(Booking).where(Booking.user_id.in_(user_ids)))
                await session.execute(delete(Resource).where(Resource.id.in_(room_ids)))
                await session.execute(delete(User).where(User.id.in_(user_ids)))
    finally:
        await engine.dispose()