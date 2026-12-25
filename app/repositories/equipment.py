from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from app.models import Equipment, Resource, ResourceEquipment

class EquipmentRepository:
    def __init__(self, session):
        self.session = session

    async def get(self, equipment_id):
        return await self.session.get(Equipment, equipment_id)

    async def create(self, name):
        query = (
            insert(Equipment).values(name=name)
            .on_conflict_do_nothing(index_elements=[Equipment.name])
            .returning(Equipment)
        )
        return await self.session.scalar(query)

    async def attach(self, resource_id, equipment_id):
        query = (
            insert(ResourceEquipment).values(resource_id=resource_id, equipment_id=equipment_id)
            .on_conflict_do_nothing(index_elements=[ResourceEquipment.resource_id, ResourceEquipment.equipment_id])
            .returning(ResourceEquipment)
        )
        return await self.session.scalar(query)

    async def page(self, limit, offset):
        data = await self.session.scalars(select(Equipment).order_by(Equipment.id).limit(limit).offset(offset))
        total = await self.session.scalar(select(func.count()).select_from(Equipment))
        return data.all(), total

    async def rooms(self, equipment_id, limit, offset):
        filter_by_equipment = ResourceEquipment.equipment_id == equipment_id
        query = (
            select(Resource).join(ResourceEquipment).where(filter_by_equipment)
            .order_by(Resource.id).limit(limit).offset(offset)
        )
        rows = await self.session.scalars(query)
        total = await self.session.scalar(
            select(func.count()).select_from(ResourceEquipment).where(filter_by_equipment)
        )
        return rows.all(), total