from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")
    database_url: str
    jwt_secret: SecretStr | None = None
    token_minutes: int = Field(default=60, ge=1)
    calendar_base_url: str = "http://localhost:9000"
    expiry_interval_seconds: float = Field(default=5, gt=0)
    alice_password: SecretStr | None = None
    bob_password: SecretStr | None = None
    admin_password: SecretStr | None = None

    def signing_key(self) -> str:
        if self.jwt_secret is None or len(self.jwt_secret.get_secret_value().encode()) < 32:
            raise ValueError("JWT_SECRET must contain at least 32 bytes")
        return self.jwt_secret.get_secret_value()
