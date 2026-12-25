from uuid import uuid4
import pytest

pytestmark = pytest.mark.asyncio

@pytest.fixture
async def equipment(admin):
    response = await admin.post("/equipment", json={"name": f"Projector-{uuid4().hex}"})
    assert response.status_code == 201, response.text
    return response.json()

async def test_equipment_list_contains_created_item(alice, equipment):
    response = await alice.get("/equipment", params={"limit": 1})
    assert response.status_code == 200
    assert response.json()["pagination"]["total"] >= 1
    assert equipment["name"].startswith("Projector-")

async def test_employee_cannot_create_equipment(alice):
    response = await alice.post("/equipment", json={"name": "Whiteboard"})
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "FORBIDDEN"

async def test_assigned_room_is_returned_by_filter(admin, alice, resource, equipment):
    resource_id = resource["id"]
    equipment_id = equipment["id"]
    assignment = await admin.post(f"/resources/{resource_id}/equipment", json={"equipment_id": equipment_id})
    assert assignment.status_code == 201, assignment.text
    assert assignment.json() == {"resource_id": resource_id, "equipment_id": equipment_id}
    result = await alice.get(f"/equipment/{equipment_id}/resources")
    assert result.status_code == 200
    assert [room["id"] for room in result.json()["data"]] == [resource_id]

async def test_inactive_room_cannot_receive_equipment(admin, inactive_resource, equipment):
    equipment_id = equipment["id"]
    resource_id = inactive_resource["id"]
    response = await admin.post(f"/resources/{resource_id}/equipment", json={"equipment_id": equipment_id})
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "RESOURCE_INACTIVE"
    matching = await admin.get(f"/equipment/{equipment_id}/resources")
    assert matching.json()["data"] == []

async def test_duplicate_assignment_is_conflict(admin, resource, equipment):
    path = f"/resources/{resource['id']}/equipment"
    body = {"equipment_id": equipment["id"]}
    assert (await admin.post(path, json=body)).status_code == 201
    repeated = await admin.post(path, json=body)
    assert repeated.status_code == 409
    assert repeated.json()["error"]["code"] == "EQUIPMENT_ALREADY_ASSIGNED"

async def test_duplicate_equipment_name_is_conflict(admin, equipment):
    response = await admin.post("/equipment", json={"name": equipment["name"]})
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "EQUIPMENT_EXISTS"

async def test_unknown_equipment_returns_not_found(alice):
    response = await alice.get("/equipment/9223372036854775807/resources")
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "NOT_FOUND"