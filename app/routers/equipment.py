from typing import Annotated
from fastapi import APIRouter, Query, Request
from app.routers.dependencies import ActiveUser
from app.schemas import (
    AssignEquipmentRequest, AssignmentResponse, CreateEquipmentRequest, EquipmentResponse,
    Page, PositiveId, ResourceResponse, page,
)

router = APIRouter(tags=["equipment"])

@router.post("/equipment", response_model=EquipmentResponse, status_code=201, operation_id="createEquipment")
async def create_equipment(data: CreateEquipmentRequest, request: Request, user: ActiveUser):
    return await request.app.state.equipment.create(user, data.name.strip())

@router.get("/equipment", response_model=Page[EquipmentResponse], operation_id="listEquipment")
async def list_equipment(
    request: Request, _user: ActiveUser,
    limit: Annotated[int, Query(ge=1)] = 20,
    offset: Annotated[int, Query(ge=0, le=2**63 - 1)] = 0,
):
    limit = min(limit, 100)
    items, total = await request.app.state.equipment.page(limit, offset)
    return page(items, total, limit, offset)

@router.post(
    "/resources/{resource_id}/equipment",
    response_model=AssignmentResponse, status_code=201, operation_id="assignEquipment",
)
async def assign_equipment(
    resource_id: PositiveId, data: AssignEquipmentRequest, request: Request, user: ActiveUser,
):
    return await request.app.state.equipment.attach(user, resource_id, data.equipment_id)

@router.get(
    "/equipment/{equipment_id}/resources",
    response_model=Page[ResourceResponse], operation_id="listResourcesByEquipment",
)
async def rooms_by_equipment(
    equipment_id: PositiveId, request: Request, _user: ActiveUser,
    limit: Annotated[int, Query(ge=1)] = 20,
    offset: Annotated[int, Query(ge=0, le=2**63 - 1)] = 0,
):
    limit = min(limit, 100)
    items, total = await request.app.state.equipment.rooms(equipment_id, limit, offset)
    return page(items, total, limit, offset)