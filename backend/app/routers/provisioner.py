"""Provisioner ("driver") of the my.e-infra.cz portal's DNS service type.

After an administrator approves an order, the portal POSTs a signed command here:
``provision`` turns the zone request named in the order into a zone of the project,
``terminate`` removes that zone again. The outcome is reported to the portal's
``/service-instances/{id}/driver-events/`` after the command has been answered, because the
portal waits only a few seconds for the answer and a name server can take longer. A command the
portal sends again (it does when no outcome arrives) is answered from the record, not redone.
"""

import json
import logging
import time

from fastapi import APIRouter, BackgroundTasks, HTTPException, Request
from pydantic import BaseModel, ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import portal
from ..config import get_settings
from ..db import SessionLocal
from ..dns import BackendError
from ..models import ProvisionerCommand, Zone, ZoneRequest, ZoneService, now
from ..services import purge_subzone
from ..zone_requests import expires_at

log = logging.getLogger(__name__)

router = APIRouter()

MAX_SKEW_SECONDS = 300
# The event that answers each command when it worked.
DONE = {
    "provision": "provision_succeeded",
    "suspend": "suspend_succeeded",
    "resume": "resume_succeeded",
    "terminate": "terminate_succeeded",
}


class Instance(BaseModel):
    id: int
    project: int
    spec: dict = {}


class Command(BaseModel):
    command_id: str
    command: str
    service_instance: Instance


class Refused(Exception):
    """The order cannot be provisioned; the message is shown to the people of the project."""


def _signed(request: Request, body: bytes) -> bool:
    secret = get_settings().provisioner_secret
    timestamp, _, signature = request.headers.get("X-Einfra-Signature", "").removeprefix("t=").partition(",v1=")
    if not (timestamp.isascii() and timestamp.isdigit() and len(timestamp) <= 12 and signature):
        return False
    if abs(time.time() - int(timestamp)) > MAX_SKEW_SECONDS:
        return False
    expected = portal.sign(timestamp, body.decode("utf-8", "replace"), secret)
    return portal.hmac.compare_digest(expected.encode(), signature.encode())


def _provision(db: Session, instance: Instance) -> str:
    """Create the zone the order asked for; returns its name."""
    linked = db.scalar(select(ZoneService).where(ZoneService.instance_id == instance.id))
    if linked is not None:  # carried out before, only the record of it was lost
        return linked.zone.name

    spec = instance.spec
    request = db.get(ZoneRequest, str(spec.get("request") or ""))
    if request is None or expires_at(request) <= now():
        raise Refused("The zone was not reserved for this order, or the reservation has expired. Order it again.")
    if request.project_id != instance.project or request.name != spec.get("zone"):
        raise Refused("The order does not match the zone that was reserved for it. Order it again.")
    if db.scalar(select(Zone).where(Zone.name == request.name)):
        raise Refused(f"{request.name} is already managed by a project.")

    zone = Zone(
        project_id=request.project_id,
        shared_zone=request.shared_zone,
        name=request.name,
        backend=request.backend,
        default_ttl=request.default_ttl,
        config=request.config,
        secrets_encrypted=request.secrets_encrypted,
        service=ZoneService(instance_id=instance.id),
    )
    db.add(zone)
    db.delete(request)
    return zone.name


def _terminate(db: Session, instance: Instance) -> None:
    """Remove the instance's zone. A sub-zone's records are deleted from the name server first, as
    far as it lets us: the service is over either way, so a failure there only gets logged."""
    linked = db.scalar(select(ZoneService).where(ZoneService.instance_id == instance.id))
    if linked is None:
        return
    zone = linked.zone
    if zone.shared_zone is not None:
        try:
            purge_subzone(db, zone)
        except BackendError as e:
            log.error("Records of %s could not be deleted from the name server on termination: %s", zone.name, e)
    db.delete(zone)


def _carry_out(db: Session, row: ProvisionerCommand, instance: Instance) -> None:
    try:
        if row.command == "provision":
            row.external_id = _provision(db, instance)
        elif row.command == "terminate":
            _terminate(db, instance)
        row.event = DONE[row.command]
    except Refused as e:
        row.event, row.reason = "provision_failed", str(e)[:255]
    db.commit()


def _report(db: Session, row: ProvisionerCommand) -> None:
    event = {"event": row.event, "command_id": row.command_id}
    if row.external_id:
        event["external_id"] = row.external_id
    if row.reason:
        event["reason"] = row.reason
    try:
        portal.report_driver_event(row.instance_id, event)
    except portal.PortalUnavailable as e:
        # The portal sends the command again when it hears nothing; the outcome is reported then.
        log.error("Outcome of command %s was not reported to the portal: %s", row.command_id, e)
        return
    row.reported_at = now()
    db.commit()


def run_command(command: Command) -> None:
    """Carry the command out (once) and report its outcome. Runs after the command was answered."""
    with SessionLocal() as db:
        row = db.get(ProvisionerCommand, command.command_id)
        if row is None:
            return
        if not row.event:
            try:
                _carry_out(db, row, command.service_instance)
            except Exception:
                # Left without an outcome: the portal's next delivery of the command tries again.
                log.exception("Command %s (%s) failed", command.command_id, command.command)
                return
            row = db.get(ProvisionerCommand, command.command_id)
        _report(db, row)


@router.post("/provisioner/commands", status_code=202, include_in_schema=False)
async def receive_command(request: Request, tasks: BackgroundTasks):
    if not get_settings().provisioner_secret:
        raise HTTPException(503, "The provisioner is not configured (PROVISIONER_SECRET)")
    body = await request.body()
    if not _signed(request, body):
        raise HTTPException(401, "Missing, stale or invalid signature")
    try:
        command = Command(**json.loads(body))
    except (ValueError, TypeError, ValidationError) as e:
        raise HTTPException(422, "Not a provisioning command") from e
    if command.command not in DONE:
        raise HTTPException(422, f"Unknown command '{command.command}'")

    with SessionLocal() as db:
        if db.get(ProvisionerCommand, command.command_id) is None:
            db.add(
                ProvisionerCommand(
                    command_id=command.command_id, instance_id=command.service_instance.id, command=command.command
                )
            )
            db.commit()
    tasks.add_task(run_command, command)
    return {}
