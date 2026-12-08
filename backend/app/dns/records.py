"""Backend-independent validation and text <-> rdata conversion of records."""

import re
import unicodedata

import dns.exception
import dns.name
import dns.rdata
import dns.rdataclass
import dns.rdataset
import dns.rdatatype
from dns.rdtypes.ANY.TXT import TXT

SUPPORTED_TYPES = ["A", "AAAA", "CNAME", "TXT", "MX", "SRV", "NS", "PTR", "CAA", "TLSA", "SSHFP"]
MIN_TTL, MAX_TTL = 1, 604800
MAX_VALUES = 50

_LABEL = re.compile(r"^(?!-)[a-z0-9_-]{1,63}(?<!-)$")


class RecordError(ValueError):
    pass


def origin(zone: str) -> dns.name.Name:
    return dns.name.from_text(zone)


def normalize_zone(zone: str) -> str:
    zone = zone.strip().lower().rstrip(".")
    labels = zone.split(".")
    if len(labels) < 2 or not all(_LABEL.match(label) for label in labels):
        raise RecordError(f"'{zone}' is not a valid zone name")
    return zone


def normalize_name(zone: str, name: str) -> str:
    """Return the name relative to the zone ('@' for the apex). Accepts relative or absolute input."""
    name = name.strip().lower()
    if name in ("", "@") or name.rstrip(".") == zone:
        return "@"
    if name.endswith("."):
        if not name.endswith("." + zone + "."):
            raise RecordError(f"'{name}' is not inside zone {zone}")
        name = name[: -len(zone) - 2]
    elif name.endswith("." + zone):
        name = name[: -len(zone) - 1]
    labels = name.split(".")
    for i, label in enumerate(labels):
        if label == "*" and i == 0:
            continue
        if not _LABEL.match(label):
            raise RecordError(f"'{label}' is not a valid DNS label")
    if len(name) + len(zone) + 1 > 253:
        raise RecordError("Name is too long")
    return name


def absolute(zone: str, name: str) -> dns.name.Name:
    return origin(zone) if name == "@" else dns.name.from_text(name, origin(zone))


def relative(zone: str, name: dns.name.Name) -> str:
    rel = name.relativize(origin(zone))
    return "@" if rel == dns.name.empty else rel.to_text().lower()


def to_rdataset(zone: str, rtype: str, ttl: int, values: list[str]) -> dns.rdataset.Rdataset:
    rdtype = dns.rdatatype.from_text(rtype)
    rdatas = []
    for value in values:
        try:
            if rtype == "TXT":
                raw = value.encode()
                chunks = [raw[i : i + 255] for i in range(0, len(raw), 255)] or [b""]
                rdatas.append(TXT(dns.rdataclass.IN, rdtype, chunks))
            else:
                rdatas.append(
                    dns.rdata.from_text(dns.rdataclass.IN, rdtype, value, origin=origin(zone), relativize=False)
                )
        except (dns.exception.DNSException, ValueError) as e:
            raise RecordError(f"Invalid {rtype} value '{value}': {e}") from e
    return dns.rdataset.from_rdata_list(ttl, rdatas)


def from_rdataset(rdataset: dns.rdataset.Rdataset) -> list[str]:
    out = []
    for rdata in rdataset:
        if rdata.rdtype == dns.rdatatype.TXT:
            out.append(b"".join(rdata.strings).decode("utf-8", "replace"))
        else:
            out.append(rdata.to_text(origin=None, relativize=False))
    return sorted(out)


_SUBZONE = re.compile(r"^(?!-)[a-z0-9-]{1,63}(?<!-)$")


def slugify(text: str) -> str:
    """A DNS label made of the text ("CF Biodata" -> "cf-biodata"); empty when nothing is left."""
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "-", text).strip("-")[:63].strip("-")


def normalize_subzone(label: str) -> str:
    """A sub-zone of a shared zone is a single label."""
    label = label.strip().lower()
    if not _SUBZONE.match(label):
        raise RecordError("A sub-zone name is 1-63 lower-case letters, digits or hyphens, not starting or ending with a hyphen")
    return label


def validate(
    zone: str,
    action: str,
    name: str,
    rtype: str,
    ttl: int | None,
    values: list[str],
    default_ttl: int,
    subzone: bool = False,
):
    """Validate a change and return it normalised as (name, rtype, ttl, values).

    ``subzone``: the zone is a name inside a shared zone rather than a real zone, so its top
    is an ordinary name (CNAME allowed) and NS records, which would delegate it away, are not.
    """
    if action not in ("create", "update", "delete"):
        raise RecordError("Action must be create, update or delete")
    rtype = rtype.strip().upper()
    if rtype not in SUPPORTED_TYPES:
        raise RecordError(f"Record type {rtype} is not supported")
    name = normalize_name(zone, name)
    if subzone and rtype == "NS":
        raise RecordError("NS records cannot be managed in a sub-zone of a shared zone")
    if not subzone and name == "@" and rtype in ("NS", "CNAME"):
        raise RecordError(f"{rtype} records at the zone apex cannot be managed here")
    if action == "delete":
        return name, rtype, None, []

    ttl = default_ttl if ttl is None else ttl
    if not MIN_TTL <= ttl <= MAX_TTL:
        raise RecordError(f"TTL must be between {MIN_TTL} and {MAX_TTL} seconds")
    values = [v.strip() for v in values if v.strip()]
    if not values:
        raise RecordError("At least one value is required")
    if len(values) > MAX_VALUES:
        raise RecordError(f"At most {MAX_VALUES} values per record")
    if rtype == "CNAME" and len(values) > 1:
        raise RecordError("A CNAME record can have only one value")
    # Round-trip through rdata: validates the syntax and canonicalises (e.g. makes targets absolute).
    canonical = from_rdataset(to_rdataset(zone, rtype, ttl, values))
    return name, rtype, ttl, canonical
