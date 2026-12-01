import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
  Button,
  Card,
  CardAction,
  CardContent,
  CardDescription,
  CardFooter,
  CardHeader,
  CardTitle,
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  Input,
  Small,
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
  Textarea,
} from "@e-infra/design-system";
import { Lock, Plus } from "lucide-react";
import { useState, type FormEvent } from "react";
import { useNavigate } from "react-router-dom";
import { toast } from "sonner";
import { api, ApiError, errorMessage, type Project, type Zone, type ZoneRemoved } from "../api";
import { useSession } from "../App";
import { NsupdateFields, nsupdateBody, nsupdateForm } from "./NsupdateFields";
import { ErrorAlert, Field } from "./shared";
import { SubzoneField } from "./SubzoneField";

function ProjectCard({ project, onChanged }: { project: Project; onChanged: () => Promise<void> }) {
  const { user } = useSession();
  const [form, setForm] = useState({
    name: project.name,
    description: project.description,
    manager_entitlement: project.manager_entitlement ?? "",
    member_entitlement: project.member_entitlement ?? "",
  });
  const [error, setError] = useState("");
  const set = (key: keyof typeof form) => (e: { target: { value: string } }) => setForm({ ...form, [key]: e.target.value });

  const save = async (e: FormEvent) => {
    e.preventDefault();
    try {
      const basics = { name: form.name, description: form.description };
      await api("PATCH", `/api/projects/${project.id}`, user.is_admin ? form : basics);
      setError("");
      toast.success("Project saved");
      await onChanged();
    } catch (err) {
      setError(errorMessage(err));
    }
  };

  return (
    <Card>
      <form onSubmit={save} className="flex flex-col gap-6">
        <CardHeader>
          <CardTitle>Project</CardTitle>
          <CardDescription>
            Team membership comes from the identity provider: whoever holds the entitlement below gets the role.
            {!user.is_admin && " Only administrators can change the entitlements."}
          </CardDescription>
        </CardHeader>
        <CardContent className="grid grid-cols-1 gap-4 md:grid-cols-2">
          <Field label="Name" htmlFor="pr-name">
            <Input id="pr-name" value={form.name} onChange={set("name")} required />
          </Field>
          <Field label="Identifier">
            <Input value={project.slug} disabled />
          </Field>
          <div className="md:col-span-2">
            <Field label="Description" htmlFor="pr-desc">
              <Textarea id="pr-desc" rows={2} value={form.description} onChange={set("description")} />
            </Field>
          </div>
          <Field label="Manager entitlement" htmlFor="pr-mgr" hint="Manage zones and credentials, change records directly, approve requests.">
            <Input id="pr-mgr" className="font-mono" value={form.manager_entitlement} onChange={set("manager_entitlement")} disabled={!user.is_admin} />
          </Field>
          <Field label="Member entitlement" htmlFor="pr-mem" hint="View records and request changes.">
            <Input id="pr-mem" className="font-mono" value={form.member_entitlement} onChange={set("member_entitlement")} disabled={!user.is_admin} />
          </Field>
          {error && (
            <div className="md:col-span-2">
              <ErrorAlert>{error}</ErrorAlert>
            </div>
          )}
        </CardContent>
        <CardFooter>
          <Button type="submit">Save project</Button>
        </CardFooter>
      </form>
    </Card>
  );
}

function ZoneDialog({
  project,
  zone,
  onClose,
  onDone,
}: {
  project: Project;
  zone: Zone | null;
  onClose: () => void;
  onDone: () => Promise<void>;
}) {
  const [form, setForm] = useState(() => nsupdateForm(zone));
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    try {
      const saved = zone
        ? await api<Zone>("PUT", `/api/zones/${zone.id}`, nsupdateBody(form))
        : await api<Zone>("POST", `/api/projects/${project.id}/zones`, nsupdateBody(form));
      await onDone();
      onClose();
      const check = await api<{ ok: boolean; detail: string }>("POST", `/api/zones/${saved.id}/check`);
      if (check.ok) toast.success(`Zone ${saved.name} saved`, { description: check.detail });
      else toast.warning(`Zone ${saved.name} saved, but the connection test failed`, { description: check.detail });
    } catch (err) {
      setError(errorMessage(err));
      setBusy(false);
    }
  };

  return (
    <Dialog open onOpenChange={(open) => !open && onClose()}>
      <DialogContent>
        <form onSubmit={submit} className="flex flex-col gap-4">
          <DialogHeader>
            <DialogTitle>{zone ? `Edit ${zone.name}` : "Add custom zone"}</DialogTitle>
            <DialogDescription>
              Records are changed with DNS dynamic updates (nsupdate, RFC 2136) signed by a TSIG key. The key should also be allowed to transfer the
              zone so that existing records can be listed.
            </DialogDescription>
          </DialogHeader>
          <NsupdateFields form={form} onChange={setForm} existing={!!zone} />
          {error && <ErrorAlert title="The zone was not saved">{error}</ErrorAlert>}
          <DialogFooter>
            <Button type="button" variant="outline" onClick={onClose}>
              Cancel
            </Button>
            <Button type="submit" disabled={busy}>
              {zone ? "Save zone" : "Add zone"}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}

function SubzoneDialog({ project, onClose, onDone }: { project: Project; onClose: () => void; onDone: () => Promise<void> }) {
  const { sharedZones } = useSession();
  const [zoneId, setZoneId] = useState(sharedZones[0]?.id ?? 0);
  const [name, setName] = useState("");
  const [available, setAvailable] = useState(false);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    try {
      const zone = await api<Zone>("POST", `/api/projects/${project.id}/subzones`, { shared_zone_id: zoneId, name });
      toast.success(`${zone.name} added`);
      await onDone();
      onClose();
    } catch (err) {
      setError(errorMessage(err));
      setBusy(false);
    }
  };

  return (
    <Dialog open onOpenChange={(open) => !open && onClose()}>
      <DialogContent>
        <form onSubmit={submit} className="flex flex-col gap-4">
          <DialogHeader>
            <DialogTitle>Add sub-zone</DialogTitle>
            <DialogDescription>Another name in a shared zone for this project. No credentials needed.</DialogDescription>
          </DialogHeader>
          <SubzoneField zones={sharedZones} zoneId={zoneId} name={name} onZone={setZoneId} onName={setName} onAvailable={setAvailable} />
          {error && <ErrorAlert title="The sub-zone was not added">{error}</ErrorAlert>}
          <DialogFooter>
            <Button type="button" variant="outline" onClick={onClose}>
              Cancel
            </Button>
            <Button type="submit" disabled={busy || !available}>
              Add sub-zone
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}

function purgeSummary(result: ZoneRemoved): string {
  const names = `${result.purged_names} name${result.purged_names === 1 ? "" : "s"} deleted from the name server`;
  return result.purge_complete ? names : `${names}. The server could not be asked for the full list, so records made outside this service may remain.`;
}

/** Remove a custom zone (records stay) or release a sub-zone (records are deleted from the name server). */
function RemoveZoneDialog({ zone, onClose, onDone }: { zone: Zone; onClose: () => void; onDone: () => Promise<void> }) {
  const shared = zone.shared_zone !== null;
  // Set when deleting the records failed: the user may then release the name anyway.
  const [failure, setFailure] = useState("");
  const [busy, setBusy] = useState(false);

  const remove = async (force: boolean) => {
    setBusy(true);
    try {
      const result = await api<ZoneRemoved>("DELETE", `/api/zones/${zone.id}${force ? "?force=true" : ""}`);
      if (!shared) toast.success(`Zone ${zone.name} removed`);
      else if (force) toast.warning(`${zone.name} released`, { description: "Its records were left on the name server." });
      else toast.success(`${zone.name} released`, { description: purgeSummary(result) });
      await onDone();
      onClose();
    } catch (err) {
      if (shared && err instanceof ApiError && err.status === 502) setFailure(err.message);
      else toast.error(errorMessage(err));
      setBusy(false);
    }
  };

  return (
    <AlertDialog open onOpenChange={(open) => !open && onClose()}>
      <AlertDialogContent>
        <AlertDialogHeader>
          <AlertDialogTitle>{shared ? `Release ${zone.name}?` : `Remove ${zone.name} from this project?`}</AlertDialogTitle>
          <AlertDialogDescription>
            {shared
              ? `All DNS records of ${zone.name} and of every name under it are deleted from the name server, and the name becomes available to others. Request history and DynDNS tokens are deleted too. This cannot be undone.`
              : "The stored credentials, request history and DynDNS tokens of this zone are deleted. Records on the name server are not touched."}
          </AlertDialogDescription>
        </AlertDialogHeader>
        {failure && <ErrorAlert title="Nothing was released">{failure}</ErrorAlert>}
        <AlertDialogFooter>
          <AlertDialogCancel>Keep zone</AlertDialogCancel>
          {failure && (
            <Button variant="outline" disabled={busy} onClick={() => void remove(true)}>
              Release without deleting records
            </Button>
          )}
          <AlertDialogAction
            variant="error"
            disabled={busy}
            onClick={(e) => {
              e.preventDefault();
              void remove(false);
            }}
          >
            {shared ? (failure ? "Try again" : "Delete records and release") : "Remove zone"}
          </AlertDialogAction>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  );
}

function ZonesCard({ project, onChanged }: { project: Project; onChanged: () => Promise<void> }) {
  const { user, sharedZones } = useSession();
  const [dialog, setDialog] = useState<{ zone: Zone | null } | null>(null);
  const [addingSubzone, setAddingSubzone] = useState(false);
  const [removing, setRemoving] = useState<Zone | null>(null);
  const [testing, setTesting] = useState(0);
  const canAddCustom = user.is_admin || project.custom_zones;

  const test = async (zone: Zone) => {
    setTesting(zone.id);
    try {
      const check = await api<{ ok: boolean; detail: string }>("POST", `/api/zones/${zone.id}/check`);
      if (check.ok) toast.success(`${zone.name}: connection works`, { description: check.detail });
      else toast.error(`${zone.name}: connection failed`, { description: check.detail });
    } catch (err) {
      toast.error(errorMessage(err));
    }
    setTesting(0);
  };

  return (
    <Card>
      <CardHeader>
        <CardTitle>Zones</CardTitle>
        <CardAction className="flex gap-2">
          {sharedZones.length > 0 && (
            <Button size="sm" onClick={() => setAddingSubzone(true)}>
              <Plus className="h-4 w-4" /> Add sub-zone
            </Button>
          )}
          {canAddCustom && (
            <Button size="sm" variant={sharedZones.length > 0 ? "outline" : "default"} onClick={() => setDialog({ zone: null })}>
              <Plus className="h-4 w-4" /> Add custom zone
            </Button>
          )}
        </CardAction>
        <CardDescription>Zones this project manages and how the service reaches their name server. Visible to managers only.</CardDescription>
      </CardHeader>
      <CardContent>
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead>Zone</TableHead>
              <TableHead>Name server</TableHead>
              <TableHead>TSIG key</TableHead>
              <TableHead>Default TTL</TableHead>
              <TableHead className="text-right">Actions</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {project.zones.length === 0 && (
              <TableRow>
                <TableCell colSpan={5} className="py-8 text-center text-text-muted">
                  No zones yet. Add one to start managing records.
                </TableCell>
              </TableRow>
            )}
            {project.zones.map((z) => (
              <TableRow key={z.id}>
                <TableCell>
                  <span className="font-mono text-sm">{z.name}</span>
                  {z.shared_zone && <Small>Sub-zone of shared zone {z.shared_zone}</Small>}
                </TableCell>
                {z.shared_zone ? (
                  <TableCell colSpan={2} className="text-text-muted">
                    <Lock className="mr-2 inline h-4 w-4" />
                    Credentials managed by administrators
                  </TableCell>
                ) : (
                  <>
                    <TableCell className="font-mono text-sm">
                      {z.config?.server}:{z.config?.port}
                    </TableCell>
                    <TableCell>
                      <span className="font-mono text-sm">{z.config?.key_name}</span>
                      <Small>{z.config?.key_algorithm}</Small>
                    </TableCell>
                  </>
                )}
                <TableCell>{z.default_ttl}</TableCell>
                <TableCell>
                  <div className="flex justify-end gap-2">
                    <Button size="sm" variant="outline" disabled={testing === z.id} onClick={() => void test(z)}>
                      Test
                    </Button>
                    {!z.shared_zone && (
                      <Button size="sm" variant="outline" onClick={() => setDialog({ zone: z })}>
                        Edit
                      </Button>
                    )}
                    <Button size="sm" variant="outline" onClick={() => setRemoving(z)}>
                      {z.shared_zone ? "Release" : "Remove"}
                    </Button>
                  </div>
                </TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </CardContent>

      {dialog && <ZoneDialog project={project} zone={dialog.zone} onDone={onChanged} onClose={() => setDialog(null)} />}
      {addingSubzone && <SubzoneDialog project={project} onDone={onChanged} onClose={() => setAddingSubzone(false)} />}
      {removing && <RemoveZoneDialog zone={removing} onDone={onChanged} onClose={() => setRemoving(null)} />}
    </Card>
  );
}

function DangerCard({ project }: { project: Project }) {
  const { reloadProjects } = useSession();
  const navigate = useNavigate();
  const [confirming, setConfirming] = useState(false);
  const [failure, setFailure] = useState("");
  const subzones = project.zones.filter((z) => z.shared_zone);

  const remove = async (force: boolean) => {
    try {
      await api<ZoneRemoved>("DELETE", `/api/projects/${project.id}${force ? "?force=true" : ""}`);
      toast.success(`Project ${project.name} deleted`);
      await reloadProjects();
      navigate("/");
    } catch (err) {
      if (err instanceof ApiError && err.status === 502) setFailure(err.message);
      else {
        toast.error(errorMessage(err));
        setConfirming(false);
      }
    }
  };

  return (
    <Card>
      <CardHeader>
        <CardTitle>Delete project</CardTitle>
        <CardAction>
          <Button size="sm" variant="error" onClick={() => setConfirming(true)}>
            Delete project
          </Button>
        </CardAction>
        <CardDescription>
          Removes the project with its zones, history and tokens. Sub-zones of shared zones are released and their DNS records deleted; records of
          custom zones stay on their name servers.
        </CardDescription>
      </CardHeader>
      <AlertDialog open={confirming} onOpenChange={setConfirming}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>Delete {project.name}?</AlertDialogTitle>
            <AlertDialogDescription>
              {subzones.length > 0 && `All DNS records of ${subzones.map((z) => z.name).join(", ")} are deleted from the name server. `}
              This cannot be undone.
            </AlertDialogDescription>
          </AlertDialogHeader>
          {failure && <ErrorAlert title="Nothing was deleted">{failure}</ErrorAlert>}
          <AlertDialogFooter>
            <AlertDialogCancel>Keep project</AlertDialogCancel>
            {failure && (
              <Button variant="outline" onClick={() => void remove(true)}>
                Delete without removing records
              </Button>
            )}
            <AlertDialogAction
              variant="error"
              onClick={(e) => {
                e.preventDefault();
                void remove(false);
              }}
            >
              {failure ? "Try again" : "Delete project"}
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </Card>
  );
}

export function SettingsTab({ project, onChanged }: { project: Project; onChanged: () => Promise<void> }) {
  const { user } = useSession();
  // Projects with custom zones are deleted by administrators; a sub-zone-only project by its managers.
  const canDelete = user.is_admin || (!project.custom_zones && project.zones.every((z) => z.shared_zone));
  return (
    <div className="flex flex-col gap-4 md:gap-6">
      <ZonesCard project={project} onChanged={onChanged} />
      <ProjectCard project={project} onChanged={onChanged} />
      {canDelete && <DangerCard project={project} />}
    </div>
  );
}
