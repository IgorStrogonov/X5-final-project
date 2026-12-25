import asyncio
from dataclasses import replace
from datetime import timedelta
from uuid import uuid4
import pytest
from sqlalchemy import func, select, update
from app.models import Booking, BookingIdempotency
from app.repositories.bookings import BookingRepository
from app.services.bookings import BookingError, CalendarDay, CreateBooking
from .conftest import NOW

START = NOW + timedelta(hours=1)
END = START + timedelta(hours=1)

def command(room_id: int) -> CreateBooking:
    return CreateBooking(room_id, START, END)

async def outcome(service, user_id, key, payload):
    try:
        return (await service.create(user_id, key, payload)).code
    except BookingError as error:
        return error.code

async def test_new_booking_and_snapshot_are_persisted(project):
    request = command(project.room_ids[0])
    user_id = project.user_ids[0]
    key = uuid4()
    result = await project.service.create(user_id, key, request)
    assert result.code == 201
    assert result.location == f"/api/v1/bookings/{result.body['id']}"
    assert result.body["status"] == "pending"
    async with project.sessions() as session:
        booking = await session.get(Booking, result.body["id"])
        replay = await session.get(BookingIdempotency, (user_id, key))
        assert (booking.user_id, booking.resource_id, booking.starts_at) == (
            user_id, request.resource_id, START,
        )
        assert replay.response_body == result.body

async def test_five_users_get_one_booking_even_if_all_checks_pass(project, monkeypatch):
    room_id = project.room_ids[0]
    barrier = asyncio.Barrier(5)
    normal_check = BookingRepository.has_overlap

    async def check_then_wait(repo, resource_id, start, end):
        overlaps = await normal_check(repo, resource_id, start, end)
        assert not overlaps
        await barrier.wait()
        return overlaps

    monkeypatch.setattr(BookingRepository, "has_overlap", check_then_wait)
    results = await asyncio.wait_for(
        asyncio.gather(
            *(
                outcome(project.service, user_id, uuid4(), command(room_id))
                for user_id in project.user_ids
            ),
            return_exceptions=True,
        ),
        timeout=10,
    )
    for result in results:
        if isinstance(result, BaseException):
            raise result
    assert results.count(201) == 1
    assert results.count("SLOT_TAKEN") == 4
    async with project.sessions() as session:
        count = await session.scalar(
            select(func.count()).select_from(Booking).where(Booking.resource_id == room_id)
        )
        assert count == 1

async def test_adjacent_bookings_can_share_the_boundary(project):
    service = project.service
    user_id = project.user_ids[0]
    first = command(project.room_ids[0])
    await service.create(user_id, uuid4(), first)
    adjacent = replace(first, starts_at=first.ends_at, ends_at=first.ends_at + timedelta(hours=1))
    assert (await service.create(user_id, uuid4(), adjacent)).code == 201

async def test_cancelled_booking_frees_slot(project):
    user_id = project.user_ids[0]
    request = command(project.room_ids[0])
    first = await project.service.create(user_id, uuid4(), request)
    async with project.sessions.begin() as session:
        await session.execute(
            update(Booking).where(Booking.id == first.body["id"]).values(status="cancelled")
        )
    second = await project.service.create(user_id, uuid4(), request)
    assert second.body["id"] != first.body["id"]

async def test_same_key_replays_original_status_after_booking_changes(project):
    user_id = project.user_ids[0]
    request = command(project.room_ids[0])
    key = uuid4()
    first = await project.service.create(user_id, key, request)
    async with project.sessions.begin() as session:
        await session.execute(
            update(Booking).where(Booking.id == first.body["id"]).values(status="confirmed")
        )
    assert await project.service.create(user_id, key, request) == first

async def test_same_key_with_changed_payload_is_conflict(project):
    request = command(project.room_ids[0])
    user_id = project.user_ids[0]
    key = uuid4()
    await project.service.create(user_id, key, request)
    with pytest.raises(BookingError) as failure:
        await project.service.create(user_id, key, replace(request, comment="Changed"))

    assert failure.value.code == "IDEMPOTENCY_MISMATCH"

async def test_two_simultaneous_retries_share_one_booking(project):
    request = command(project.room_ids[0])
    user_id = project.user_ids[0]
    key = uuid4()
    first, second = await asyncio.gather(
        project.service.create(user_id, key, request),
        project.service.create(user_id, key, request),
    )
    assert first == second

async def test_concurrent_requests_cannot_exceed_user_quota(project):
    user_id = project.user_ids[0]
    results = await asyncio.gather(*(
        outcome(project.service, user_id, uuid4(), command(room_id))
        for room_id in project.room_ids[:6]
    ))
    assert results.count(201) == 5
    assert results.count("BOOKING_LIMIT_REACHED") == 1

async def test_expired_pending_booking_frees_slot(project):
    request = command(project.room_ids[0])
    first = await project.service.create(project.user_ids[0], uuid4(), request)
    async with project.sessions.begin() as session:
        await session.execute(
            update(Booking).where(Booking.id == first.body["id"])
            .values(created_at=NOW - timedelta(minutes=15))
        )
    second = await project.service.create(project.user_ids[1], uuid4(), request)
    assert second.body["id"] != first.body["id"]
    async with project.sessions() as session:
        expired = await session.get(Booking, first.body["id"])
        assert expired.status == "cancelled"

async def test_inactive_room_is_conflict(project):
    request = command(project.room_ids[-1])
    with pytest.raises(BookingError) as failure:
        await project.service.create(project.user_ids[0], uuid4(), request)
    assert failure.value.code == "RESOURCE_INACTIVE"

async def test_midnight_end_does_not_require_next_day_to_be_working(project):
    room = command(project.room_ids[0])
    end = NOW + timedelta(days=4, hours=15)
    request = replace(room, starts_at=end - timedelta(hours=1), ends_at=end)
    result = await project.service.create(project.user_ids[0], uuid4(), request)
    assert result.code == 201
    with pytest.raises(BookingError) as failure:
        await project.service.create(
            project.user_ids[0], uuid4(), replace(request, ends_at=end + timedelta(minutes=15))
        )
    assert failure.value.code == "NON_WORKING_DAY"

async def test_stale_calendar_flag_is_persisted(project, monkeypatch):
    async def check_day(_day):
        return CalendarDay(is_working=True, is_stale=True)

    monkeypatch.setattr(project.service.calendar, "check_day", check_day)
    result = await project.service.create(project.user_ids[0], uuid4(), command(project.room_ids[0]))
    async with project.sessions() as session:
        booking = await session.get(Booking, result.body["id"])
        assert booking.calendar_data_stale is True
    assert result.body["calendar_data_stale"] is True

async def test_worker_expires_old_pending_but_not_current_or_confirmed(project):
    request = command(project.room_ids[0])
    user = project.user_ids[0]
    expired = await project.service.create(user, uuid4(), request)
    active = await project.service.create(user, uuid4(), command(project.room_ids[1]))
    confirmed = await project.service.create(user, uuid4(), command(project.room_ids[2]))
    async with project.sessions.begin() as session:
        await session.execute(
            update(Booking)
            .where(Booking.id.in_([expired.body["id"], confirmed.body["id"]]))
            .values(created_at=NOW - timedelta(minutes=16))
        )
        await session.execute(
            update(Booking).where(Booking.id == confirmed.body["id"]).values(status="confirmed")
        )
    assert await project.service.expire() >= 1
    assert (await project.service.get(user, expired.body["id"])).status == "cancelled"
    assert (await project.service.get(user, active.body["id"])).status == "pending"
    assert (await project.service.get(user, confirmed.body["id"])).status == "confirmed"

async def test_owner_cannot_confirm_at_expiry_before_worker_runs(project):
    request = command(project.room_ids[0])
    user = project.user_ids[0]
    result = await project.service.create(user, uuid4(), request)
    booking_id = result.body["id"]
    async with project.sessions.begin() as session:
        await session.execute(
            update(Booking).where(Booking.id == booking_id)
            .values(created_at=NOW - timedelta(minutes=15))
        )
    with pytest.raises(BookingError) as failure:
        await project.service.change_status(user, booking_id, "confirmed")
    assert failure.value.code == "INVALID_STATE"
    assert (await project.service.get(user, booking_id)).status == "cancelled"