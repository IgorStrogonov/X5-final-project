from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from app.models import User

class UserRepository:
    def __init__(self, session):
        self.session = session

    async def by_name(self, username):
        return await self.session.scalar(select(User).where(User.username == username))

    async def by_id(self, user_id):
        return await self.session.get(User, user_id)

    async def seed(self, users):
        statement = insert(User).values(users).on_conflict_do_nothing(index_elements=[User.username])
        await self.session.execute(statement)