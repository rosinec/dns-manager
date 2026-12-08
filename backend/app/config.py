from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "sqlite:///./dns-manager.db"

    # Fernet key (urlsafe base64, 32 bytes) used to encrypt backend secrets (TSIG keys) at rest.
    encryption_key: str

    # Identity provider. Callers sign in with an access token it issued (see below); the client is
    # this service's own and is only used to check those tokens.
    oidc_issuer: str = ""
    oidc_client_id: str = ""
    oidc_client_secret: str = ""
    # Claim of the userinfo answer that carries the user's entitlements.
    oidc_entitlement_claim: str = "eduperson_entitlement"

    # Bearer access tokens (sent by the my.e-infra.cz portal for its signed-in user) are checked
    # by token introspection with the client above, which therefore needs its secret.
    # Empty = the introspection endpoint from the provider's metadata.
    oidc_introspection_url: str = ""
    # Comma-separated client ids whose tokens are accepted (the portal's). Empty = any client of
    # the provider; set it in production so tokens issued for other services cannot be replayed.
    oidc_allowed_client_ids: str = ""
    token_cache_seconds: int = 60

    # API of the my.e-infra.cz portal, e.g. https://my.e-infra.cz/api. It owns projects and teams.
    portal_api_url: str = ""
    portal_cache_seconds: int = 30
    # Projects administrators look at without being on their team; shared by all administrators.
    portal_admin_cache_seconds: int = 300
    # Tokens carrying this scope belong to administrators (the portal's PORTAL_ADMIN_SCOPE).
    portal_admin_scope: str = ""

    # Shared with the portal's Provisioner entry of this service: it signs the commands the portal
    # sends after an order is approved (POST /provisioner/commands) and the outcomes reported
    # back. Empty = the endpoint is off and zones can only be attached by administrators.
    provisioner_secret: str = ""
    # A zone asked for in the order wizard is held this long for the order to be approved.
    zone_request_days: int = 30

    # Address this service is reached at from outside, e.g. https://dns.example.org. Only used to
    # tell users where their devices send DynDNS updates (<public_url>/nic/update).
    public_url: str = ""

    # Users holding this entitlement (or listed by subject) are administrators too.
    admin_entitlement: str = ""
    admin_subs: str = ""  # comma-separated OIDC subjects

    @property
    def admin_sub_set(self) -> set[str]:
        return {s.strip() for s in self.admin_subs.split(",") if s.strip()}

    @property
    def allowed_client_id_set(self) -> set[str]:
        return {s.strip() for s in self.oidc_allowed_client_ids.split(",") if s.strip()}

    @property
    def oidc_enabled(self) -> bool:
        return bool(self.oidc_issuer and self.oidc_client_id)

    @property
    def bearer_enabled(self) -> bool:
        return bool(self.oidc_enabled and self.oidc_client_secret)


@lru_cache
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]
