from sqlalchemy import func, select
from app.models import Resource

class ResourceRepository:
    def __init__(self, session):
        self.session = session

    async def get(self, resource_id):
        return await self.session.get(Resource, resource_id)

    async def create(self, data):
        resource = Resource(**data)
        self.session.add(resource)
        await self.session.flush()
        return resource

    async def list(self, is_active, limit, offset):
        rows = select(Resource)
        total_query = select(func.count()).select_from(Resource)
        if is_active is not None:
            rows = rows.where(Resource.is_active == is_active)
            total_query = total_query.where(Resource.is_active == is_active)
        result = await self.session.scalars(rows.order_by(Resource.id).limit(limit).offset(offset))
        return result.all(), await self.session.scalar(total_query)