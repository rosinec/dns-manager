import {
  Alert,
  AlertDescription,
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
  AlertTitle,
  Button,
  Card,
  CardDescription,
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
} from "@e-infra/design-system";
import { Copy, Plus } from "lucide-react";
import { useState, type FormEvent } from "react";
import { toast } from "sonner";
import { api, errorMessage, formatTime, useLoad, type DynToken, type Project, type Zone } from "../api";
import { ErrorAlert, Field, LoadingRows, ZoneSelect } from "./shared";

function CopyBlock({ label, text }: { label: string; text: string }) {
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(text);
      toast.success("Copied");
    } catch {
      toast.error("Copying is not available; select the text instead");
    }
  };
  return (
    <Field label={label}>
      <div className="flex items-start gap-2">
        <pre className="min-w-0 flex-1 rounded-md border border-border bg-surface p-3 font-mono text-sm break-all whitespace-pre-wrap">{text}</pre>
        <Button variant="outline" size="icon" onClick={() => void copy()} aria-label={`Copy ${label.toLowerCase()}`}>
          <Copy className="h-4 w-4" />
        </Button>
      </div>
    </Field>
  );
}

function NewTokenDialog({ zone, onClose, onDone }: { zone: Zone; onClose: () => void; onDone: () => Promise<void> }) {
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [ttl, setTtl] = useState("60");
  const [created, setCreated] = useState<DynToken | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    try {
      setCreated(await api<DynToken>("POST", `/api/zones/${zone.id}/dyndns-tokens`, { name: name || "@", description, ttl: Number(ttl) }));
      await onDone();
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  };

  if (created?.token) {
    const url = `${window.location.origin}/nic/update?hostname=${created.fqdn}`;
    return (
      <Dialog open onOpenChange={(open) => !open && onClose()}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Token for {created.fqdn}</DialogTitle>
            <DialogDescription>Copy the token now. It is not stored in readable form and cannot be shown again.</DialogDescription>
          </DialogHeader>
          <CopyBlock label="Token" text={created.token} />
          <CopyBlock label="Update command" text={`curl -u "token:${created.token}" "${url}"`} />
          <Small>
            The address of the caller is used unless you add <span className="font-mono">&amp;myip=…</span>. Works with dyndns2 clients such as ddclient
            (any user name, the token as the password).
          </Small>
          <DialogFooter>
            <Button onClick={onClose}>Done</Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    );
  }

  return (
    <Dialog open onOpenChange={(open) => !open && onClose()}>
      <DialogContent>
        <form onSubmit={submit} className="flex flex-col gap-4">
          <DialogHeader>
            <DialogTitle>New DynDNS token</DialogTitle>
            <DialogDescription>
              A token lets a device keep the A/AAAA record of one host up to date, without approval and without signing in.
            </DialogDescription>
          </DialogHeader>
          <Field label="Host" htmlFor="dd-name">
            <div className="flex items-center gap-2">
              <Input id="dd-name" value={name} onChange={(e) => setName(e.target.value)} placeholder="home" required autoFocus />
              <Small className="shrink-0 font-mono">.{zone.name}</Small>
            </div>
          </Field>
          <Field label="Description" htmlFor="dd-desc" hint="Which device or person uses this token.">
            <Input id="dd-desc" value={description} onChange={(e) => setDescription(e.target.value)} />
          </Field>
          <Field label="TTL (seconds)" htmlFor="dd-ttl">
            <Input id="dd-ttl" type="number" min={1} max={86400} value={ttl} onChange={(e) => setTtl(e.target.value)} required />
          </Field>
          {error && <ErrorAlert>{error}</ErrorAlert>}
          <DialogFooter>
            <Button type="button" variant="outline" onClick={onClose}>
              Cancel
            </Button>
            <Button type="submit" disabled={busy}>
              Create token
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}

export function DynDnsTab({ project }: { project: Project }) {
  const [zoneId, setZoneId] = useState(project.zones[0]?.id ?? 0);
  const zone = project.zones.find((z) => z.id === zoneId) ?? project.zones[0];
  const { data, error, reload } = useLoad<DynToken[]>(zone ? `/api/zones/${zone.id}/dyndns-tokens` : null);
  const [creating, setCreating] = useState(false);
  const [revoking, setRevoking] = useState<DynToken | null>(null);

  if (!zone) {
    return (
      <Card>
        <CardHeader>
          <CardTitle>No zone configured</CardTitle>
          <CardDescription>Add a zone on the Settings tab first.</CardDescription>
        </CardHeader>
      </Card>
    );
  }

  const revoke = async (token: DynToken) => {
    try {
      await api("DELETE", `/api/dyndns-tokens/${token.id}`);
      toast.success(`Token for ${token.fqdn} revoked`);
      await reload();
    } catch (err) {
      toast.error(errorMessage(err));
    }
    setRevoking(null);
  };

  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-center gap-3">
        <ZoneSelect zones={project.zones} value={zone.id} onChange={setZoneId} />
        <Small>Tokens let devices update their own address through the DynDNS endpoint.</Small>
        <Button className="ml-auto" onClick={() => setCreating(true)}>
          <Plus className="h-4 w-4" /> New token
        </Button>
      </div>

      <Alert>
        <AlertTitle>Endpoint</AlertTitle>
        <AlertDescription>
          <span className="font-mono break-all">GET {window.location.origin}/nic/update?hostname=&lt;host&gt;&amp;myip=&lt;address&gt;</span>
        </AlertDescription>
      </Alert>

      {error && <ErrorAlert title="Tokens could not be loaded">{error.message}</ErrorAlert>}
      {!data && !error && <LoadingRows />}
      {data && (
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead>Host</TableHead>
              <TableHead>Description</TableHead>
              <TableHead>TTL</TableHead>
              <TableHead>Last update</TableHead>
              <TableHead>Created</TableHead>
              <TableHead className="text-right">Actions</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {data.length === 0 && (
              <TableRow>
                <TableCell colSpan={6} className="py-8 text-center text-text-muted">
                  No DynDNS tokens for this zone.
                </TableCell>
              </TableRow>
            )}
            {data.map((t) => (
              <TableRow key={t.id}>
                <TableCell className="font-mono text-sm">{t.fqdn}</TableCell>
                <TableCell className="whitespace-normal">{t.description || "—"}</TableCell>
                <TableCell>{t.ttl}</TableCell>
                <TableCell>
                  {t.last_used_at ? (
                    <>
                      <span className="font-mono text-sm">{t.last_ip}</span>
                      <Small>{formatTime(t.last_used_at)}</Small>
                    </>
                  ) : (
                    "never"
                  )}
                </TableCell>
                <TableCell>
                  {t.created_by}
                  <Small>{formatTime(t.created_at)}</Small>
                </TableCell>
                <TableCell className="text-right">
                  <Button size="sm" variant="outline" onClick={() => setRevoking(t)}>
                    Revoke
                  </Button>
                </TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      )}

      {creating && <NewTokenDialog zone={zone} onDone={reload} onClose={() => setCreating(false)} />}
      {revoking && (
        <AlertDialog open onOpenChange={(open) => !open && setRevoking(null)}>
          <AlertDialogContent>
            <AlertDialogHeader>
              <AlertDialogTitle>Revoke the token for {revoking.fqdn}?</AlertDialogTitle>
              <AlertDialogDescription>
                The device using it can no longer update its address. The current DNS record stays as it is.
              </AlertDialogDescription>
            </AlertDialogHeader>
            <AlertDialogFooter>
              <AlertDialogCancel>Keep token</AlertDialogCancel>
              <AlertDialogAction variant="error" onClick={() => void revoke(revoking)}>
                Revoke token
              </AlertDialogAction>
            </AlertDialogFooter>
          </AlertDialogContent>
        </AlertDialog>
      )}
    </div>
  );
}
