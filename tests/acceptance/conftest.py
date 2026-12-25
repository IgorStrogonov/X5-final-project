"""Resolve the supplied relative imports and isolate per-test bookings."""
import pytest
import pytest_asyncio

from ..conftest import MSK, assert_error_shape, idem, next_working_day, slot

__all__ = ["MSK", "assert_error_shape", "idem", "next_working_day", "slot"]


@pytest_asyncio.fixture
async def alice(alice):
    created = set()

    async def record(response):
        if (
            response.status_code == 201
            and response.request.method == "POST"
            and response.request.url.path.endswith("/bookings")
        ):
            await response.aread()
            created.add(response.json()["id"])

    alice.event_hooks["response"].append(record)
    try:
        yield alice
    finally:
        alice.event_hooks["response"].remove(record)
        for booking_id in created:
            response = await alice.post(f"/bookings/{booking_id}/cancel")
            assert response.status_code in {200, 409}, response.text


@pytest.fixture
def booking_payload(request, resource):
    offsets = {
        "test_service_survives_calendar_outage": 18,
        "test_slow_calendar_does_not_hang_the_request": 25,
    }
    offset = offsets.get(request.node.name)
    day = next_working_day(offset) if offset is not None else next_working_day()
    return slot(resource["id"], day=day)
