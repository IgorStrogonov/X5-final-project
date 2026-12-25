from app.repositories.equipment import EquipmentRepository
from app.repositories.resources import ResourceRepository
from app.services.auth import require_admin
from app.services.bookings import BookingError

class EquipmentService:
    def __init__(self, sessions):
        self.sessions = sessions

    async def create(self, principal, name):
        require_admin(principal)
        async with self.sessions.begin() as session:
            item = await EquipmentRepository(session).create(name)
            if item is None:
                raise BookingError("EQUIPMENT_EXISTS", "Оборудование с этим названием уже существует")
            return item

    async def attach(self, principal, resource_id, equipment_id):
        require_admin(principal)
        async with self.sessions.begin() as session:
            repo = EquipmentRepository(session)
            resource = await ResourceRepository(session).get(resource_id)
            if resource is None:
                raise BookingError("NOT_FOUND", "Переговорка не найдена")
            if not resource.is_active:
                raise BookingError("RESOURCE_INACTIVE", "Переговорка неактивна")
            await self._require(repo, equipment_id)
            assignment = await repo.attach(resource_id, equipment_id)
            if assignment is None:
                raise BookingError("EQUIPMENT_ALREADY_ASSIGNED", "Оборудование уже закреплено")
            return assignment

    async def page(self, limit, offset):
        async with self.sessions() as session:
            return await EquipmentRepository(session).page(limit, offset)

    async def rooms(self, equipment_id, limit, offset):
        async with self.sessions() as session:
            repo = EquipmentRepository(session)
            await self._require(repo, equipment_id)
            return await repo.rooms(equipment_id, limit, offset)

    @staticmethod
    async def _require(repo, equipment_id):
        if await repo.get(equipment_id) is None:
            raise BookingError("NOT_FOUND", "Оборудование не найдено")