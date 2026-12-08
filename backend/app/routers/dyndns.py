import base64
import binascii
import hashlib
import ipaddress
import secrets

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import PlainTextResponse
from sqlalchemy import select

from ..auth import DB, CurrentUser, get_zone
from ..dns import BackendError
from ..dns.records import RecordError, normalize_name
from ..models import Change, DynDNSToken, now
from ..schemas import DynDNSTokenIn, DynDNSTokenOut
from ..services import apply_change, backend_for

router = APIRouter()
TOKEN_PREFIX = "ddns_"


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _out(t: DynDNSToken, token: str | None = None) -> DynDNSTokenOut:
    zone = t.zone.name
    return DynDNSTokenOut(
        id=t.id,
        zone_id=t.zone_id,
        name=t.name,
        fqdn=zone if t.name == "@" else f"{t.name}.{zone}",
        description=t.description,
        ttl=t.ttl,
        created_by=t.created_by,
        created_at=t.created_at,
        last_used_at=t.last_used_at,
        last_ip=t.last_ip,
        token=token,
    )


# -- token management (managers) ---------------------------------------------------------------


@router.get("/api/zones/{zone_id}/dyndns-tokens", response_model=list[DynDNSTokenOut])
def list_dyndns_tokens(zone_id: int, user: CurrentUser, db: DB):
    zone, _ = get_zone(db, user, zone_id, manager=True)
    return [_out(t) for t in sorted(zone.dyndns_tokens, key=lambda t: t.name)]


@router.post("/api/zones/{zone_id}/dyndns-tokens", response_model=DynDNSTokenOut, status_code=201)
def create_dyndns_token(zone_id: int, body: DynDNSTokenIn, user: CurrentUser, db: DB):
    zone, _ = get_zone(db, user, zone_id, manager=True, write=True)
    try:
        name = normalize_name(zone.name, body.name)
    except RecordError as e:
        raise HTTPException(422, str(e)) from e
    if name.startswith("*"):
        raise HTTPException(422, "A DynDNS host cannot be a wildcard")
    token = TOKEN_PREFIX + secrets.token_urlsafe(32)
    row = DynDNSToken(
        zone=zone, name=name, token_hash=_hash(token), description=body.description, ttl=body.ttl, created_by=user.name
    )
    db.add(row)
    db.commit()
    return _out(row, token)


@router.delete("/api/dyndns-tokens/{token_id}", status_code=204)
def revoke_dyndns_token(token_id: int, user: CurrentUser, db: DB):
    row = db.get(DynDNSToken, token_id)
    if row is None:
        raise HTTPException(404, "Token not found")
    get_zone(db, user, row.zone_id, manager=True)
    db.delete(row)
    db.commit()


# -- update endpoint (devices) -----------------------------------------------------------------


def _presented_token(request: Request) -> str | None:
    scheme, _, value = request.headers.get("authorization", "").partition(" ")
    if scheme.lower() == "bearer":
        return value.strip()
    if scheme.lower() == "basic":
        try:
            # dyndns2 clients send user:password; the token is the password, the user is ignored.
            return base64.b64decode(value).decode().partition(":")[2]
        except (binascii.Error, UnicodeDecodeError):
            return None
    return None


def _text(body: str, status: int = 200) -> PlainTextResponse:
    headers = {"WWW-Authenticate": 'Basic realm="dyndns"'} if status == 401 else None
    return PlainTextResponse(body + "\n", status_code=status, headers=headers)


@router.get("/nic/update", response_class=PlainTextResponse)
@router.get("/api/dyndns/update", response_class=PlainTextResponse, include_in_schema=False)
def dyndns_update(request: Request, db: DB, hostname: str = "", myip: str = ""):
    """dyndns2-compatible update. Authenticate with a DynDNS token as the Basic password or a Bearer token.

    `myip` may hold an IPv4 and/or IPv6 address (comma separated); it defaults to the client's address.
    Answers `good <ip>`, `nochg <ip>`, `badauth`, `nohost`, `notfqdn` or `dnserr`.
    """
    token = _presented_token(request)
    row = db.scalar(select(DynDNSToken).where(DynDNSToken.token_hash == _hash(token))) if token else None
    if row is None:
        return _text("badauth", 401)
    zone = row.zone
    fqdn = zone.name if row.name == "@" else f"{row.name}.{zone.name}"
    if hostname and hostname.strip().lower().rstrip(".") != fqdn:
        return _text("nohost")

    raw = [p.strip() for p in myip.split(",") if p.strip()] or [request.client.host if request.client else ""]
    try:
        addresses = [ipaddress.ip_address(p) for p in raw]
    except ValueError:
        return _text("notfqdn")
    by_type = {("A" if a.version == 4 else "AAAA"): str(a) for a in addresses}

    backend = backend_for(zone)
    changed = False
    try:
        for rtype, address in by_type.items():
            current = backend.get_rrset(row.name, rtype)
            if current and current.values == [address]:
                continue
            change = Change(
                zone=zone,
                action="update" if current else "create",
                name=row.name,
                rtype=rtype,
                ttl=row.ttl,
                values=[address],
                previous={"ttl": current.ttl, "values": current.values} if current else None,
                status="pending",
                source="dyndns",
                comment=row.description,
                requester_sub=f"dyndns-token:{row.id}",
                requester_name=f"DynDNS token #{row.id}",
            )
            db.add(change)
            apply_change(db, change, change.requester_sub, change.requester_name, upsert=True)
            changed = True
    except BackendError:
        db.rollback()
        return _text("dnserr")

    row.last_used_at, row.last_ip = now(), ",".join(by_type.values())
    db.commit()
    return _text(f"{'good' if changed else 'nochg'} {row.last_ip}")
