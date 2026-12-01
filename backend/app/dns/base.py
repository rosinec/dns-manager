from abc import ABC, abstractmethod
from dataclasses import dataclass, field

from pydantic import BaseModel


@dataclass
class RRSet:
    name: str  # relative to the zone, "@" for the apex
    rtype: str
    ttl: int
    values: list[str] = field(default_factory=list)


class BackendError(Exception):
    """The DNS backend refused or failed the operation. The message is safe to show to users."""


class ListingUnavailable(BackendError):
    """The backend cannot enumerate the zone (e.g. zone transfer refused)."""


class DNSBackend(ABC):
    """A way of reading and writing RRsets of one zone.

    To add a backend: subclass, define ``Config`` (non-secret settings, shown to managers)
    and ``Secrets`` (stored encrypted, write-only), and register it in ``app.dns.BACKENDS``.
    """

    kind: str
    Config: type[BaseModel]
    Secrets: type[BaseModel]

    def __init__(self, zone: str, config: dict, secrets: dict):
        self.zone = zone
        self.config = self.Config(**config)
        self.secrets = self.Secrets(**secrets)

    @abstractmethod
    def list_records(self) -> list[RRSet]:
        """All RRsets in the zone. Raises ListingUnavailable if it cannot be enumerated."""

    @abstractmethod
    def get_rrset(self, name: str, rtype: str) -> RRSet | None: ...

    @abstractmethod
    def apply(self, action: str, rrset: RRSet) -> None:
        """action: create (must not exist) | update (must exist) | upsert | delete (must exist)."""

    def list_names(self) -> list[str]:
        """Every owner name in the zone (relative), including names holding only unsupported types."""
        return sorted({r.name for r in self.list_records()})

    @abstractmethod
    def delete_names(self, names: list[str]) -> None:
        """Remove every record at each of the given names."""

    @abstractmethod
    def check(self) -> None:
        """Verify the configuration works (credentials accepted). Raises BackendError."""
