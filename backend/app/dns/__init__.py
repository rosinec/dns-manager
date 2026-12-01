from .base import BackendError, DNSBackend, ListingUnavailable, RRSet
from .nsupdate import NSUpdateBackend

# Registry of available backends, keyed by Zone.backend.
BACKENDS: dict[str, type[DNSBackend]] = {NSUpdateBackend.kind: NSUpdateBackend}

__all__ = ["BACKENDS", "BackendError", "DNSBackend", "ListingUnavailable", "RRSet"]
