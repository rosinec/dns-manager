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
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
  Small,
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
  Textarea,
} from "@e-infra/design-system";
import { Plus } from "lucide-react";
import { useState, type FormEvent } from "react";
import { useNavigate } from "react-router-dom";
import { toast } from "sonner";
import { api, errorMessage, type Project, type Zone } from "../api";
import { useSession } from "../App";
import { ErrorAlert, Field } from "./shared";

const ALGORITHMS = ["hmac-sha256", "hmac-sha512", "hmac-sha384", "hmac-sha224", "hmac-sha1", "hmac-md5"];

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
  const [name, setName] = useState(zone?.name ?? "");
  const [defaultTtl, setDefaultTtl] = useState(String(zone?.default_ttl ?? 3600));
  const [server, setServer] = useState(zone?.config?.server ?? "");
  const [port, setPort] = useState(String(zone?.config?.port ?? 53));
  const [keyName, setKeyName] = useState(zone?.config?.key_name ?? "");
  const [algorithm, setAlgorithm] = useState(zone?.config?.key_algorithm ?? "hmac-sha256");
  const [secret, setSecret] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    const body = {
      name,
      backend: "nsupdate",
      default_ttl: Number(defaultTtl),
      config: { server, port: Number(port), key_name: keyName, key_algorithm: algorithm },
      secrets: { key_secret: secret },
    };
    try {
      const saved = zone
        ? await api<Zone>("PUT", `/api/zones/${zone.id}`, body)
        : await api<Zone>("POST", `/api/projects/${project.id}/zones`, body);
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
            <DialogTitle>{zone ? `Edit ${zone.name}` : "Add zone"}</DialogTitle>
            <DialogDescription>
              Records are changed with DNS dynamic updates (nsupdate, RFC 2136) signed by a TSIG key. The key should also be allowed to transfer the
              zone so that existing records can be listed.
            </DialogDescription>
          </DialogHeader>
          <div className="grid grid-cols-3 gap-4">
            <div className="col-span-2">
              <Field label="Zone" htmlFor="zn-name">
                <Input id="zn-name" className="font-mono" value={name} onChange={(e) => setName(e.target.value)} placeholder="example.org" disabled={!!zone} required />
              </Field>
            </div>
            <Field label="Default TTL" htmlFor="zn-ttl">
              <Input id="zn-ttl" type="number" min={1} max={604800} value={defaultTtl} onChange={(e) => setDefaultTtl(e.target.value)} required />
            </Field>
            <div className="col-span-2">
              <Field label="Primary name server" htmlFor="zn-server">
                <Input id="zn-server" className="font-mono" value={server} onChange={(e) => setServer(e.target.value)} placeholder="ns1.example.org" required />
              </Field>
            </div>
            <Field label="Port" htmlFor="zn-port">
              <Input id="zn-port" type="number" min={1} max={65535} value={port} onChange={(e) => setPort(e.target.value)} required />
            </Field>
            <div className="col-span-2">
              <Field label="TSIG key name" htmlFor="zn-key">
                <Input id="zn-key" className="font-mono" value={keyName} onChange={(e) => setKeyName(e.target.value)} required />
              </Field>
            </div>
            <Field label="Algorithm" htmlFor="zn-alg">
              <Select value={algorithm} onValueChange={setAlgorithm}>
                <SelectTrigger id="zn-alg" className="w-full">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  {ALGORITHMS.map((a) => (
                    <SelectItem key={a} value={a}>
                      {a}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </Field>
          </div>
          <Field
            label="TSIG key secret"
            htmlFor="zn-secret"
            hint={zone ? "Leave empty to keep the stored secret. It is encrypted and never shown." : "Base64. Stored encrypted and never shown again."}
          >
            <Input id="zn-secret" type="password" autoComplete="off" className="font-mono" value={secret} onChange={(e) => setSecret(e.target.value)} required={!zone} />
          </Field>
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

function ZonesCard({ project, onChanged }: { project: Project; onChanged: () => Promise<void> }) {
  const [dialog, setDialog] = useState<{ zone: Zone | null } | null>(null);
  const [removing, setRemoving] = useState<Zone | null>(null);
  const [testing, setTesting] = useState(0);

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

  const remove = async (zone: Zone) => {
    try {
      await api("DELETE", `/api/zones/${zone.id}`);
      toast.success(`Zone ${zone.name} removed`);
      await onChanged();
    } catch (err) {
      toast.error(errorMessage(err));
    }
    setRemoving(null);
  };

  return (
    <Card>
      <CardHeader>
        <CardTitle>Zones</CardTitle>
        <CardAction>
          <Button size="sm" onClick={() => setDialog({ zone: null })}>
            <Plus className="h-4 w-4" /> Add zone
          </Button>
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
                <TableCell className="font-mono text-sm">{z.name}</TableCell>
                <TableCell className="font-mono text-sm">
                  {z.config?.server}:{z.config?.port}
                </TableCell>
                <TableCell>
                  <span className="font-mono text-sm">{z.config?.key_name}</span>
                  <Small>{z.config?.key_algorithm}</Small>
                </TableCell>
                <TableCell>{z.default_ttl}</TableCell>
                <TableCell>
                  <div className="flex justify-end gap-2">
                    <Button size="sm" variant="outline" disabled={testing === z.id} onClick={() => void test(z)}>
                      Test
                    </Button>
                    <Button size="sm" variant="outline" onClick={() => setDialog({ zone: z })}>
                      Edit
                    </Button>
                    <Button size="sm" variant="outline" onClick={() => setRemoving(z)}>
                      Remove
                    </Button>
                  </div>
                </TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </CardContent>

      {dialog && <ZoneDialog project={project} zone={dialog.zone} onDone={onChanged} onClose={() => setDialog(null)} />}
      {removing && (
        <AlertDialog open onOpenChange={(open) => !open && setRemoving(null)}>
          <AlertDialogContent>
            <AlertDialogHeader>
              <AlertDialogTitle>Remove {removing.name} from this project?</AlertDialogTitle>
              <AlertDialogDescription>
                The stored credentials, request history and DynDNS tokens of this zone are deleted. Records on the name server are not touched.
              </AlertDialogDescription>
            </AlertDialogHeader>
            <AlertDialogFooter>
              <AlertDialogCancel>Keep zone</AlertDialogCancel>
              <AlertDialogAction variant="error" onClick={() => void remove(removing)}>
                Remove zone
              </AlertDialogAction>
            </AlertDialogFooter>
          </AlertDialogContent>
        </AlertDialog>
      )}
    </Card>
  );
}

function DangerCard({ project }: { project: Project }) {
  const { reloadProjects } = useSession();
  const navigate = useNavigate();
  const [confirming, setConfirming] = useState(false);

  const remove = async () => {
    try {
      await api("DELETE", `/api/projects/${project.id}`);
      toast.success(`Project ${project.name} deleted`);
      await reloadProjects();
      navigate("/");
    } catch (err) {
      toast.error(errorMessage(err));
      setConfirming(false);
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
        <CardDescription>Removes the project with its zones, credentials, history and tokens. DNS records stay on the name servers.</CardDescription>
      </CardHeader>
      <AlertDialog open={confirming} onOpenChange={setConfirming}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>Delete {project.name}?</AlertDialogTitle>
            <AlertDialogDescription>This cannot be undone.</AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>Keep project</AlertDialogCancel>
            <AlertDialogAction variant="error" onClick={() => void remove()}>
              Delete project
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </Card>
  );
}

export function SettingsTab({ project, onChanged }: { project: Project; onChanged: () => Promise<void> }) {
  const { user } = useSession();
  return (
    <div className="flex flex-col gap-4 md:gap-6">
      <ZonesCard project={project} onChanged={onChanged} />
      <ProjectCard project={project} onChanged={onChanged} />
      {user.is_admin && <DangerCard project={project} />}
    </div>
  );
}
