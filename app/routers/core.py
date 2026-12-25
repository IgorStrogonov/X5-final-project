from datetime import date
from typing import Annotated
from uuid import UUID
from fastapi import APIRouter, Header, Query, Request, Response
from fastapi.responses import JSONResponse
from pydantic import AwareDatetime
from app.routers.dependencies import ActiveUser
from app.schemas import (
    AvailabilityResponse, BookingResponse, BookingStatus, CreateBookingRequest,
    CreateResourceRequest, Page, PositiveId, ResourceResponse, TokenRequest, TokenResponse, page,
)
from app.services.bookings import CreateBooking

router = APIRouter()

@router.get("/health", operation_id="healthCheck")
async def health():
    return {"status": "ok"}

@router.post("/auth/token", response_model=TokenResponse, operation_id="issueToken")
async def issue_token(data: TokenRequest, request: Request):
    token = await request.app.state.auth.issue(data.username, data.password)
    return TokenResponse(access_token=token)

@router.post("/resources", response_model=ResourceResponse, status_code=201, operation_id="createResource")
async def create_resource(data: CreateResourceRequest, request: Request, response: Response, user: ActiveUser):
    room = await request.app.state.resources.create(user, data.model_dump())
    response.headers["Location"] = f"/api/v1/resources/{room.id}"
    return room

@router.get("/resources", response_model=Page[ResourceResponse], operation_id="listResources")
async def list_resources(
    request: Request, _user: ActiveUser,
    limit: Annotated[int, Query(ge=1)] = 20,
    offset: Annotated[int, Query(ge=0, le=2**63 - 1)] = 0,
    is_active: bool | None = None,
):
    limit = min(limit, 100)
    items, total = await request.app.state.resources.list(is_active, limit, offset)
    return page(items, total, limit, offset)

@router.get("/resources/{resource_id}", response_model=ResourceResponse, operation_id="getResource")
async def get_resource(resource_id: PositiveId, request: Request, _user: ActiveUser):
    return await request.app.state.resources.get(resource_id)

@router.get(
    "/resources/{resource_id}/availability",
    response_model=AvailabilityResponse,
    operation_id="getResourceAvailability",
)
async def availability(resource_id: PositiveId, date: date, request: Request, _user: ActiveUser):
    return await request.app.state.resources.availability(resource_id, date)

@router.post("/bookings", response_model=BookingResponse, status_code=201, operation_id="createBooking")
async def create_booking(
    data: CreateBookingRequest, request: Request, user: ActiveUser,
    key: Annotated[UUID, Header(alias="Idempotency-Key")],
):
    result = await request.app.state.bookings.create(user.id, key, CreateBooking(**data.model_dump()))
    return JSONResponse(result.body, status_code=result.code, headers={"Location": result.location})

@router.get("/bookings", response_model=Page[BookingResponse], operation_id="listBookings")
async def list_bookings(
    request: Request, user: ActiveUser,
    limit: Annotated[int, Query(ge=1)] = 20,
    offset: Annotated[int, Query(ge=0, le=2**63 - 1)] = 0,
    resource_id: PositiveId | None = None,
    status: BookingStatus | None = None,
    lower: Annotated[AwareDatetime | None, Query(alias="from")] = None,
    upper: Annotated[AwareDatetime | None, Query(alias="to")] = None,
    sort: str = "starts_at",
):
    limit = min(limit, 100)
    items, total = await request.app.state.bookings.list(
        user.id, resource_id, status, lower, upper, sort, limit, offset
    )
    return page(items, total, limit, offset)

@router.get("/bookings/{booking_id}", response_model=BookingResponse, operation_id="getBooking")
async def get_booking(booking_id: PositiveId, request: Request, user: ActiveUser):
    return await request.app.state.bookings.get(user.id, booking_id)

@router.post("/bookings/{booking_id}/confirm", response_model=BookingResponse, operation_id="confirmBooking")
async def confirm(booking_id: PositiveId, request: Request, user: ActiveUser):
    return await request.app.state.bookings.change_status(user.id, booking_id, "confirmed")

@router.post("/bookings/{booking_id}/cancel", response_model=BookingResponse, operation_id="cancelBooking")
async def cancel(booking_id: PositiveId, request: Request, user: ActiveUser):
    return await request.app.state.bookings.change_status(user.id, booking_id, "cancelled")