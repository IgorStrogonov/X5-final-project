from __future__ import annotations

import asyncio
import time
from uuid import uuid4

import pytest

from .conftest import assert_error_shape, idem, slot

pytestmark = pytest.mark.asyncio


# --------------------------------------------------------------------------
# 1. Конкуренция
# --------------------------------------------------------------------------


async def test_concurrent_identical_bookings_only_one_wins(alice, booking_payload):
    responses = await asyncio.gather(
        *[
            alice.post("/bookings", json=booking_payload, headers=idem())
            for _ in range(5)
        ]
    )
    codes = [r.status_code for r in responses]

    assert codes.count(201) == 1
    assert codes.count(409) == 4, f"Остальные четыре должны быть 409. Коды: {codes}"

    for response in responses:
        if response.status_code == 409:
            assert_error_shape(response.json(), "SLOT_TAKEN")


async def test_cancelled_booking_frees_the_slot(alice, booking_payload):
    first = await alice.post("/bookings", json=booking_payload, headers=idem())
    assert first.status_code == 201
    booking_id = first.json()["id"]

    cancelled = await alice.post(f"/bookings/{booking_id}/cancel")
    assert cancelled.status_code == 200

    second = await alice.post("/bookings", json=booking_payload, headers=idem())
    assert second.status_code == 201


# --------------------------------------------------------------------------
# 2. Идемпотентность
# --------------------------------------------------------------------------


async def test_repeat_with_same_key_returns_original_result(alice, booking_payload):
    key = {"Idempotency-Key": str(uuid4())}

    first = await alice.post("/bookings", json=booking_payload, headers=key)
    assert first.status_code == 201, first.text

    second = await alice.post("/bookings", json=booking_payload, headers=key)

    assert second.status_code == first.status_code, (
        f"Повтор вернул {second.status_code} вместо {first.status_code}"
    )
    assert second.json()["id"] == first.json()["id"], (
        "Повтор с тем же ключом должен вернуть ту же бронь, а не создать новую"
    )

    listing = await alice.get(
        "/bookings", params={"resource_id": booking_payload["resource_id"]}
    )
    assert listing.json()["pagination"]["total"] == 1, (
        "После повтора в системе должна быть одна бронь"
    )


async def test_same_key_different_body_is_conflict(alice, resource):
    key = {"Idempotency-Key": str(uuid4())}

    first = await alice.post("/bookings", json=slot(resource["id"], hour=10), headers=key)
    assert first.status_code == 201

    second = await alice.post("/bookings", json=slot(resource["id"], hour=15), headers=key)

    assert second.status_code == 409
    assert_error_shape(second.json(), "IDEMPOTENCY_MISMATCH")


# --------------------------------------------------------------------------
# 3. Деградация внешнего сервиса
# --------------------------------------------------------------------------


async def test_service_survives_calendar_outage(alice, booking_payload, calendar):
    await calendar("fail")

    response = await alice.post("/bookings", json=booking_payload, headers=idem())

    assert response.status_code == 201
    assert response.json()["calendar_data_stale"] is True, (
        "Если день определялся без календаря, клиент должен об этом узнать: "
        "calendar_data_stale = true"
    )


async def test_slow_calendar_does_not_hang_the_request(alice, booking_payload, calendar):
    await calendar("slow")

    started = time.monotonic()
    response = await alice.post("/bookings", json=booking_payload, headers=idem())
    elapsed = time.monotonic() - started

    assert elapsed < 15
    assert response.status_code == 201, (
        f"После таймаута календаря ожидался 201 с запасным вариантом, "
        f"получен {response.status_code}"
    )
    assert response.json()["calendar_data_stale"] is True
