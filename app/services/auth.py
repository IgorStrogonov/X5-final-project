import asyncio
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
import jwt
from argon2 import PasswordHasher
from argon2.exceptions import VerificationError
from app.repositories.users import UserRepository
from app.services.bookings import BookingError

@dataclass(frozen=True)
class Principal:
    id: int
    role: str

def unauthorized():
    return BookingError("UNAUTHORIZED", "Недействительные учётные данные")

def require_admin(principal: Principal):
    if principal.role != "admin":
        raise BookingError("FORBIDDEN", "Операция доступна только администратору")

class AuthService:
    def __init__(self, sessions, key: str, token_minutes: int):
        self.sessions = sessions
        self.key = key
        self.ttl = timedelta(minutes=token_minutes)
        self.hasher = PasswordHasher()
        self.dummy_hash: str | None = None

    async def initialize(self):
        self.dummy_hash = await asyncio.to_thread(self.hasher.hash, "unknown-user-verification")

    async def issue(self, username: str, password: str) -> str:
        async with self.sessions() as session:
            user = await UserRepository(session).by_name(username)
        try:
            await asyncio.to_thread(
                self.hasher.verify, user.password_hash if user else self.dummy_hash, password
            )
        except VerificationError:
            raise unauthorized() from None
        if user is None:
            raise unauthorized()
        now = datetime.now(UTC)
        return jwt.encode(
            {"sub": str(user.id), "iat": now, "exp": now + self.ttl},
            self.key,
            algorithm="HS256",
        )

    async def authenticate(self, token: str) -> Principal:
        try:
            claims = jwt.decode(token, self.key, algorithms=["HS256"], options={"require": ["sub", "exp"]})
            user_id = int(claims["sub"])
        except (jwt.InvalidTokenError, ValueError):
            raise unauthorized() from None
        if not 0 < user_id < 2**63:
            raise unauthorized()
        async with self.sessions() as session:
            user = await UserRepository(session).by_id(user_id)
        if user is None:
            raise unauthorized()
        return Principal(user.id, user.role)