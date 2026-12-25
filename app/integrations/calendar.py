import asyncio
from datetime import date
from random import uniform
import httpx
from app.services.bookings import CalendarDay

class ProductionCalendar:
    def __init__(self, client: httpx.AsyncClient):
        self.client = client
        self.cache: dict[date, CalendarDay] = {}
        self.locks: dict[date, asyncio.Lock] = {}

    async def check_day(self, day: date) -> CalendarDay:
        cached = self.cache.get(day)
        if cached is not None:
            return cached
        lock = self.locks.setdefault(day, asyncio.Lock())
        async with lock:
            cached = self.cache.get(day)
            if cached is not None:
                return cached
            verdict = await self._fetch(day)
            if not verdict.is_stale:
                self.cache[day] = verdict
            return verdict

    async def _fetch(self, day: date) -> CalendarDay:
        for attempt in range(3):
            try:
                response = await self.client.get(day.strftime("%Y%m%d"))
            except (httpx.TimeoutException, httpx.NetworkError, httpx.RemoteProtocolError):
                if attempt < 2:
                    await asyncio.sleep(0.1 * (2 ** attempt) + uniform(0, 0.05))
                continue

            if response.status_code == 200 and response.text.strip() in {"0", "1"}:
                return CalendarDay(is_working=response.text.strip() == "0")
            if response.status_code < 500:
                break
            if attempt < 2:
                await asyncio.sleep(0.1 * (2 ** attempt) + uniform(0, 0.05))
        return CalendarDay(is_working=day.weekday() < 5, is_stale=True)