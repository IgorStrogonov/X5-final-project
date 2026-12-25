import asyncio
from argon2 import PasswordHasher
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from app.repositories.users import UserRepository
from app.settings import Settings

async def seed():
    settings = Settings()
    credentials = {
        "alice": (settings.alice_password, "employee"),
        "bob": (settings.bob_password, "employee"),
        "admin": (settings.admin_password, "admin"),
    }
    if any(password is None or not password.get_secret_value() for password, _ in credentials.values()):
        raise SystemExit("Set ALICE_PASSWORD, BOB_PASSWORD and ADMIN_PASSWORD")
    hasher = PasswordHasher()
    rows = [
        {"username": username, "role": role, "password_hash": hasher.hash(password.get_secret_value())}
        for username, (password, role) in credentials.items()
    ]
    engine = create_async_engine(settings.database_url)
    try:
        async with async_sessionmaker(engine).begin() as session:
            await UserRepository(session).seed(rows)
    finally:
        await engine.dispose()

if __name__ == "__main__":
    asyncio.run(seed())