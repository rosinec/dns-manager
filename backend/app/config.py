from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "sqlite:///./dns-manager.db"

    # Signs the session cookie. Must be set to a long random value.
    secret_key: str
    # Fernet key (urlsafe base64, 32 bytes) used to encrypt backend secrets (TSIG keys) at rest.
    encryption_key: str

    # Public URL of the service, used to build the OIDC redirect URI.
    base_url: str = "http://localhost:8000"
    session_hours: int = 8
    cookie_secure: bool = True

    oidc_issuer: str = ""
    oidc_client_id: str = ""
    oidc_client_secret: str = ""
    oidc_scopes: str = "openid profile email eduperson_entitlement"
    oidc_entitlement_claim: str = "eduperson_entitlement"

    # Users holding this entitlement (or listed by subject) may create projects and manage all of them.
    admin_entitlement: str = ""
    admin_subs: str = ""  # comma-separated OIDC subjects

    # Local development only: enables POST /auth/dev-login, which signs in without OIDC.
    dev_auth_enabled: bool = False

    # Directory with the built UI (index.html + assets). Empty = API only.
    static_dir: str = ""

    @property
    def admin_sub_set(self) -> set[str]:
        return {s.strip() for s in self.admin_subs.split(",") if s.strip()}

    @property
    def oidc_enabled(self) -> bool:
        return bool(self.oidc_issuer and self.oidc_client_id)


@lru_cache
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]
