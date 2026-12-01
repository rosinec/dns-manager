"""RFC 2136 dynamic update backend (what the `nsupdate` tool speaks), authenticated with TSIG."""

import base64
import binascii
import socket
from typing import Literal

import dns.exception
import dns.message
import dns.name
import dns.query
import dns.rcode
import dns.rdatatype
import dns.tsig
import dns.tsigkeyring
import dns.update
import dns.xfr
import dns.zone
from pydantic import BaseModel, Field, field_validator

from . import records
from .base import BackendError, DNSBackend, ListingUnavailable, RRSet

Algorithm = Literal["hmac-sha256", "hmac-sha512", "hmac-sha384", "hmac-sha224", "hmac-sha1", "hmac-md5"]


class NSUpdateConfig(BaseModel):
    server: str = Field(min_length=1, max_length=255, description="Primary name server (host name or IP)")
    port: int = Field(default=53, ge=1, le=65535)
    key_name: str = Field(min_length=1, max_length=255, description="TSIG key name")
    key_algorithm: Algorithm = "hmac-sha256"
    timeout: float = Field(default=10, gt=0, le=60)

    @field_validator("server", "key_name")
    @classmethod
    def _strip(cls, v: str) -> str:
        return v.strip()


class NSUpdateSecrets(BaseModel):
    key_secret: str = Field(min_length=1, description="TSIG key secret (base64)")

    @field_validator("key_secret")
    @classmethod
    def _base64(cls, v: str) -> str:
        v = v.strip()
        try:
            base64.b64decode(v, validate=True)
        except (binascii.Error, ValueError) as e:
            raise ValueError("TSIG secret must be base64") from e
        return v


_RCODE_MESSAGES = {
    dns.rcode.YXRRSET: "A record with this name and type already exists",
    dns.rcode.NXRRSET: "The record does not exist (it may have been changed or removed meanwhile)",
    dns.rcode.YXDOMAIN: "The name already exists",
    dns.rcode.NXDOMAIN: "The name does not exist",
    dns.rcode.REFUSED: "The name server refused the request (check the TSIG key and the zone's update policy)",
    dns.rcode.NOTAUTH: "The name server rejected the TSIG key or is not authoritative for the zone",
    dns.rcode.NOTZONE: "The name is outside the zone",
    dns.rcode.SERVFAIL: "The name server failed to process the request",
}


class NSUpdateBackend(DNSBackend):
    kind = "nsupdate"
    Config = NSUpdateConfig
    Secrets = NSUpdateSecrets
    config: NSUpdateConfig
    secrets: NSUpdateSecrets

    # -- helpers ---------------------------------------------------------------------------

    def _address(self) -> str:
        try:
            infos = socket.getaddrinfo(self.config.server, self.config.port, type=socket.SOCK_STREAM)
        except OSError as e:
            raise BackendError(f"Cannot resolve name server '{self.config.server}': {e}") from e
        return infos[0][4][0]

    def _tsig(self) -> dict:
        return {
            "keyring": dns.tsigkeyring.from_text({self.config.key_name: self.secrets.key_secret}),
            "keyname": dns.name.from_text(self.config.key_name),
            "keyalgorithm": self.config.key_algorithm,
        }

    def _send(self, message: dns.message.Message) -> dns.message.Message:
        try:
            return dns.query.tcp(message, self._address(), port=self.config.port, timeout=self.config.timeout)
        except dns.tsig.PeerError as e:
            raise BackendError(f"The name server rejected the TSIG key ({e})") from e
        except dns.exception.Timeout as e:
            raise BackendError("Timed out talking to the name server") from e
        except (dns.exception.DNSException, OSError) as e:
            raise BackendError(f"Communication with the name server failed: {e or type(e).__name__}") from e

    def _update(self, update: dns.update.UpdateMessage) -> None:
        rcode = self._send(update).rcode()
        if rcode != dns.rcode.NOERROR:
            raise BackendError(_RCODE_MESSAGES.get(rcode, f"Name server answered {dns.rcode.to_text(rcode)}"))

    # -- DNSBackend ------------------------------------------------------------------------

    def _transfer(self) -> dns.zone.Zone:
        zone = dns.zone.Zone(records.origin(self.zone), relativize=False)
        try:
            query, _ = dns.xfr.make_query(zone, serial=None, **self._tsig())
            dns.query.inbound_xfr(
                self._address(),
                zone,
                query=query,
                port=self.config.port,
                timeout=self.config.timeout,
                lifetime=self.config.timeout * 3,
            )
        except BackendError as e:
            raise ListingUnavailable(str(e)) from e
        except (dns.exception.DNSException, OSError) as e:
            raise ListingUnavailable(f"Zone transfer failed: {e or type(e).__name__}") from e
        return zone

    def list_records(self) -> list[RRSet]:
        out = []
        for name, rdataset in self._transfer().iterate_rdatasets():
            rtype = dns.rdatatype.to_text(rdataset.rdtype)
            if rtype not in records.SUPPORTED_TYPES:
                continue
            out.append(RRSet(records.relative(self.zone, name), rtype, rdataset.ttl, records.from_rdataset(rdataset)))
        return out

    def list_names(self) -> list[str]:
        return sorted(records.relative(self.zone, name) for name in self._transfer().nodes)

    def delete_names(self, names: list[str]) -> None:
        # Chunked so that a large sub-zone does not exceed the message size limit.
        for start in range(0, len(names), 100):
            update = dns.update.UpdateMessage(records.origin(self.zone), **self._tsig())
            for name in names[start : start + 100]:
                update.delete(records.absolute(self.zone, name))
            self._update(update)

    def get_rrset(self, name: str, rtype: str) -> RRSet | None:
        fqdn = records.absolute(self.zone, name)
        rdtype = dns.rdatatype.from_text(rtype)
        response = self._send(dns.message.make_query(fqdn, rdtype))
        for rrset in response.answer:
            if rrset.name == fqdn and rrset.rdtype == rdtype:
                return RRSet(name, rtype, rrset.ttl, records.from_rdataset(rrset))
        return None

    def apply(self, action: str, rrset: RRSet) -> None:
        fqdn = records.absolute(self.zone, rrset.name)
        update = dns.update.UpdateMessage(records.origin(self.zone), **self._tsig())
        if action == "create":
            update.absent(fqdn, rrset.rtype)
        elif action in ("update", "delete"):
            update.present(fqdn, rrset.rtype)
        elif action != "upsert":
            raise BackendError(f"Unknown action {action}")

        if action == "delete":
            update.delete(fqdn, rrset.rtype)
        else:
            update.replace(fqdn, records.to_rdataset(self.zone, rrset.rtype, rrset.ttl, rrset.values))
        self._update(update)

    def check(self) -> None:
        # An update whose prerequisite can never hold: a server that accepts the key answers
        # NXRRSET without changing anything; a bad key or policy gives NOTAUTH/REFUSED.
        probe = dns.name.from_text("_dns-manager-check", records.origin(self.zone))
        update = dns.update.UpdateMessage(records.origin(self.zone), **self._tsig())
        update.present(probe, "TXT")
        rcode = self._send(update).rcode()
        if rcode not in (dns.rcode.NXRRSET, dns.rcode.NOERROR):
            raise BackendError(_RCODE_MESSAGES.get(rcode, f"Name server answered {dns.rcode.to_text(rcode)}"))
