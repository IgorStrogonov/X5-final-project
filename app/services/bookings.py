import json
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from hashlib import sha256
from typing import Protocol
from uuid import UUID
from zoneinfo import ZoneInfo
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from app.models import Booking, BookingIdempotency
from app.repositories.bookings import BookingRepository

PENDING_TTL = timedelta(minutes=15)
BOOKING_LIMIT = 5
OFFICE_TIMEZONE = ZoneInfo("Europe/Moscow")

class BookingError(Exception):
    def __init__(self, code: str, message: str, field: str | None = None):
        super().__init__(message)
        self.code = code
        self.field = field

@dataclass(frozen=True)
class CalendarDay:
    is_working: bool
    is_stale: bool = False

class Calendar(Protocol):
    async def check_day(self, day: date) -> CalendarDay: ...

@dataclass(frozen=True)
class CreateBooking:
    resource_id: int
    starts_at: datetime
    ends_at: datetime
    comment: str | None = None

@dataclass(frozen=True)
class CreationResult:
    code: int
    body: dict
    location: str

def utc_now() -> datetime:
    return datetime.now(UTC)

def format_datetime(value: datetime) -> str:
    return value.astimezone(UTC).isoformat()

def fingerprint(command: CreateBooking) -> str:
    content = json.dumps(
        {
            "resource_id": command.resource_id,
            "starts_at": format_datetime(command.starts_at),
            "ends_at": format_datetime(command.ends_at),
            "comment": command.comment,
        },
        sort_keys=True,
        ensure_ascii=False,
    )
    return sha256(content.encode("utf-8")).hexdigest()

def validate_datetime_fields(command: CreateBooking) -> None:
    for field in ("starts_at", "ends_at"):
        if getattr(command, field).utcoffset() is None:
            raise BookingError("VALIDATION_ERROR", "Укажите смещение часового пояса", field)

def validate_request(command: CreateBooking, now: datetime) -> None:
    start = command.starts_at.astimezone(UTC)
    end = command.ends_at.astimezone(UTC)
    if start <= now:
        raise BookingError("VALIDATION_ERROR", "Начало должно быть в будущем", "starts_at")
    if not timedelta(minutes=15) <= end - start <= timedelta(hours=8):
        raise BookingError("VALIDATION_ERROR", "Длительность от 15 минут до 8 часов", "ends_at")
    local_start = start.astimezone(OFFICE_TIMEZONE)
    if local_start.minute % 15 or local_start.second or local_start.microsecond:
        raise BookingError("VALIDATION_ERROR", "Начало должно быть кратно 15 минутам", "starts_at")

def replay_result(record: BookingIdempotency, expected_fingerprint: str) -> CreationResult:
    if record.fingerprint != expected_fingerprint:
        raise BookingError("IDEMPOTENCY_MISMATCH", "Ключ уже использован для другого запроса")
    return CreationResult(record.response_code, record.response_body, record.location)

def slot_taken() -> BookingError:
    return BookingError("SLOT_TAKEN", "Это время уже занято")

class BookingService:
    def __init__(
        self,
        sessions: async_sessionmaker[AsyncSession],
        calendar: Calendar,
        clock: Callable[[], datetime] = utc_now,
    ):
        self.sessions = sessions
        self.calendar = calendar
        self.clock = clock

    async def create(self, user_id: int, key: UUID, command: CreateBooking) -> CreationResult:
        validate_datetime_fields(command)
        payload_fingerprint = fingerprint(command)

        async with self.sessions() as session:
            repo = BookingRepository(session)
            replay = await repo.replay(user_id, key)
            if replay is not None:
                return replay_result(replay, payload_fingerprint)
        # Keep calendar I/O outside the transaction. Recheck the key before
        # returning a preprocessing error in case another request created it.
        validation_error = None
        stale = False
        try:
            validate_request(command, self.clock())
            stale = await self._calendar_stale(command)
        except BookingError as error:
            validation_error = error
        try:
            async with self.sessions.begin() as session:
                repo = BookingRepository(session)
                if not await repo.lock_user(user_id):
                    raise BookingError("NOT_FOUND", "Пользователь не найден")
                replay = await repo.replay(user_id, key)
                if replay is not None:
                    return replay_result(replay, payload_fingerprint)
                if validation_error is not None:
                    raise validation_error
                return await self._insert(repo, user_id, key, command, stale, payload_fingerprint)
        except IntegrityError as error:
            if getattr(error.orig, "sqlstate", None) == "23P01":
                raise slot_taken() from error
            raise

    async def _calendar_stale(self, command: CreateBooking) -> bool:
        day = command.starts_at.astimezone(OFFICE_TIMEZONE).date()
        inclusive_end = command.ends_at.astimezone(UTC) - timedelta(microseconds=1)
        last_day = inclusive_end.astimezone(OFFICE_TIMEZONE).date()
        stale = False
        while day <= last_day:
            verdict = await self.calendar.check_day(day)
            if not verdict.is_working:
                raise BookingError("NON_WORKING_DAY", "Бронирование возможно в рабочий день", "starts_at")
            stale = stale or verdict.is_stale
            day += timedelta(days=1)
        return stale

    async def _insert(
        self,
        repo: BookingRepository,
        user_id: int,
        key: UUID,
        command: CreateBooking,
        stale: bool,
        payload_fingerprint: str,
    ) -> CreationResult:
        now = self.clock()
        validate_request(command, now)
        resource = await repo.resource(command.resource_id)
        if resource is None:
            raise BookingError("NOT_FOUND", "Переговорка не найдена")
        if not resource.is_active:
            raise BookingError("RESOURCE_INACTIVE", "Переговорка неактивна")
        await repo.expire_pending(user_id, resource.id, now - PENDING_TTL)
        if await repo.has_overlap(resource.id, command.starts_at, command.ends_at):
            raise slot_taken()
        if await repo.active_count(user_id, now) >= BOOKING_LIMIT:
            raise BookingError("BOOKING_LIMIT_REACHED", "Достигнут лимит активных броней")
        is_active = await repo.lock_resource_for_booking(resource.id)
        if is_active is None:
            raise BookingError("NOT_FOUND", "Переговорка не найдена")
        if not is_active:
            raise BookingError("RESOURCE_INACTIVE", "Переговорка неактивна")
        now = self.clock()
        validate_request(command, now)
        booking = await repo.insert(
            Booking(
                user_id=user_id,
                resource_id=resource.id,
                starts_at=command.starts_at,
                ends_at=command.ends_at,
                status="pending",
                comment=command.comment,
                created_at=now,
                calendar_data_stale=stale,
            )
        )
        body = {
            "id": booking.id,
            "user_id": booking.user_id,
            "resource_id": booking.resource_id,
            "starts_at": format_datetime(booking.starts_at),
            "ends_at": format_datetime(booking.ends_at),
            "status": booking.status,
            "comment": booking.comment,
            "created_at": format_datetime(booking.created_at),
            "calendar_data_stale": booking.calendar_data_stale,
        }
        result = CreationResult(201, body, f"/api/v1/bookings/{booking.id}")
        repo.save_replay(
            BookingIdempotency(
                user_id=user_id,
                key=key,
                fingerprint=payload_fingerprint,
                booking_id=booking.id,
                response_code=result.code,
                response_body=result.body,
                location=result.location,
            )
        )
        return result

    async def get(self, user_id: int, booking_id: int) -> Booking:
        async with self.sessions() as session:
            return self._owned(await BookingRepository(session).get(booking_id), user_id)

    async def list(self, user_id, resource_id, status, lower, upper, sort, limit, offset):
        if sort not in {"starts_at", "-starts_at", "created_at", "-created_at"}:
            raise BookingError("INVALID_REQUEST", "Недопустимое значение параметра sort")
        if lower is not None and upper is not None and lower >= upper:
            raise BookingError("VALIDATION_ERROR", "Параметр to должен быть позже from", "to")
        async with self.sessions() as session:
            return await BookingRepository(session).list_owned(
                user_id, resource_id, status, lower, upper, sort, limit, offset
            )

    async def change_status(self, user_id: int, booking_id: int, target: str) -> Booking:
        expired = False
        async with self.sessions.begin() as session:
            repo = BookingRepository(session)
            booking = self._owned(await repo.get(booking_id, lock=True), user_id)
            now = self.clock()
            if booking.status == "pending" and booking.created_at <= now - PENDING_TTL:
                booking.status = "cancelled"
                expired = True
            elif booking.starts_at <= now or booking.status == "cancelled":
                raise BookingError("INVALID_STATE", "Бронь нельзя изменить в текущем состоянии")
            elif target == "confirmed" and booking.status != "pending":
                raise BookingError("INVALID_STATE", "Подтвердить можно только ожидающую бронь")
            else:
                booking.status = target
        if expired:
            raise BookingError("INVALID_STATE", "Время подтверждения брони истекло")
        return booking

    async def expire(self) -> int:
        async with self.sessions.begin() as session:
            return await BookingRepository(session).expire_batch(self.clock() - PENDING_TTL)

    @staticmethod
    def _owned(booking: Booking | None, user_id: int) -> Booking:
        if booking is None:
            raise BookingError("NOT_FOUND", "Бронь не найдена")
        if booking.user_id != user_id:
            raise BookingError("FORBIDDEN", "Операция доступна только владельцу брони")
        return booking
