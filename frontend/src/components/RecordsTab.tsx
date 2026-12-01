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
  Badge,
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
  Searchbar,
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
import { Pencil, Plus, Trash2 } from "lucide-react";
import { useMemo, useState, type FormEvent } from "react";
import { toast } from "sonner";
import { api, errorMessage, useLoad, type Change, type DnsRecord, type Project, type RecordList, type Zone } from "../api";
import { ErrorAlert, Field, LoadingRows, Values, ZoneSelect } from "./shared";

const TYPES: Record<string, string> = {
  A: "IPv4 address, e.g. 192.0.2.10",
  AAAA: "IPv6 address, e.g. 2001:db8::10",
  CNAME: "Target host name; end with a dot for names outside this zone",
  TXT: "Text, without surrounding quotes",
  MX: "Priority and mail server, e.g. 10 mail.example.org.",
  SRV: "Priority, weight, port and target, e.g. 10 5 5060 sip.example.org.",
  NS: "Name server host name, e.g. ns1.example.org.",
  PTR: "Target host name, e.g. host.example.org.",
  CAA: 'Flags, tag and value, e.g. 0 issue "letsencrypt.org"',
  TLSA: "Usage, selector, matching type and certificate data",
  SSHFP: "Algorithm, fingerprint type and fingerprint",
};

function notify(change: Change, done: string) {
  if (change.status === "applied") toast.success(done);
  else toast.info("Request submitted", { description: "A project manager has to approve it." });
}

function RecordDialog({
  zone,
  record,
  manager,
  onClose,
  onDone,
}: {
  zone: Zone;
  record: DnsRecord | null;
  manager: boolean;
  onClose: () => void;
  onDone: () => Promise<void>;
}) {
  const editing = record !== null;
  const [name, setName] = useState(record ? (record.name === "@" ? "" : record.name) : "");
  const [type, setType] = useState(record?.type ?? "A");
  const [ttl, setTtl] = useState(String(record?.ttl ?? zone.default_ttl));
  const [values, setValues] = useState(record?.values.join("\n") ?? "");
  const [comment, setComment] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    try {
      const change = await api<Change>("POST", `/api/zones/${zone.id}/changes`, {
        action: editing ? "update" : "create",
        name: name || "@",
        type,
        ttl: Number(ttl),
        values: values.split("\n"),
        comment,
      });
      notify(change, editing ? "Record updated" : "Record created");
      await onDone();
      onClose();
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  };

  return (
    <Dialog open onOpenChange={(open) => !open && onClose()}>
      <DialogContent>
        <form onSubmit={submit} className="flex flex-col gap-4">
          <DialogHeader>
            <DialogTitle>{editing ? "Edit record" : "Add record"}</DialogTitle>
            <DialogDescription>
              {manager
                ? `The change is sent to the name server of ${zone.name} immediately.`
                : "Your change is sent to the project managers for approval."}
            </DialogDescription>
          </DialogHeader>

          <Field label="Name" htmlFor="rec-name" hint={`Leave empty for ${zone.name} itself.`}>
            <div className="flex items-center gap-2">
              <Input id="rec-name" value={name} onChange={(e) => setName(e.target.value)} disabled={editing} placeholder="www" autoFocus={!editing} />
              <Small className="shrink-0 font-mono">.{zone.name}</Small>
            </div>
          </Field>

          <div className="grid grid-cols-2 gap-4">
            <Field label="Type" htmlFor="rec-type">
              <Select value={type} onValueChange={setType} disabled={editing}>
                <SelectTrigger id="rec-type" className="w-full">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  {Object.keys(TYPES).map((t) => (
                    <SelectItem key={t} value={t}>
                      {t}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </Field>
            <Field label="TTL (seconds)" htmlFor="rec-ttl">
              <Input id="rec-ttl" type="number" min={1} max={604800} value={ttl} onChange={(e) => setTtl(e.target.value)} required />
            </Field>
          </div>

          <Field label={type === "CNAME" ? "Value" : "Values"} htmlFor="rec-values" hint={`${TYPES[type]}${type === "CNAME" ? "" : ". One value per line."}`}>
            <Textarea id="rec-values" rows={3} className="font-mono" value={values} onChange={(e) => setValues(e.target.value)} required />
          </Field>

          {!manager && (
            <Field label="Note for the reviewer" htmlFor="rec-comment">
              <Textarea id="rec-comment" rows={2} value={comment} onChange={(e) => setComment(e.target.value)} />
            </Field>
          )}

          {error && <ErrorAlert title="The change was not saved">{error}</ErrorAlert>}
          <DialogFooter>
            <Button type="button" variant="outline" onClick={onClose}>
              Cancel
            </Button>
            <Button type="submit" disabled={busy}>
              {manager ? (editing ? "Save record" : "Add record") : "Submit request"}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}

function DeleteDialog({
  zone,
  record,
  manager,
  onClose,
  onDone,
}: {
  zone: Zone;
  record: DnsRecord;
  manager: boolean;
  onClose: () => void;
  onDone: () => Promise<void>;
}) {
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const remove = async () => {
    setBusy(true);
    try {
      const change = await api<Change>("POST", `/api/zones/${zone.id}/changes`, {
        action: "delete",
        name: record.name,
        type: record.type,
      });
      notify(change, "Record deleted");
      await onDone();
      onClose();
    } catch (err) {
      setError(errorMessage(err));
      setBusy(false);
    }
  };
  return (
    <AlertDialog open onOpenChange={(open) => !open && onClose()}>
      <AlertDialogContent>
        <AlertDialogHeader>
          <AlertDialogTitle>
            Delete {record.type} record of {record.fqdn}?
          </AlertDialogTitle>
          <AlertDialogDescription>
            {manager
              ? "All values of this record are removed from the name server right away."
              : "A deletion request is sent to the project managers for approval."}
          </AlertDialogDescription>
        </AlertDialogHeader>
        {error && <ErrorAlert title="The record was not deleted">{error}</ErrorAlert>}
        <AlertDialogFooter>
          <AlertDialogCancel>Cancel</AlertDialogCancel>
          <AlertDialogAction
            variant="error"
            disabled={busy}
            onClick={(e) => {
              e.preventDefault();
              void remove();
            }}
          >
            {manager ? "Delete record" : "Request deletion"}
          </AlertDialogAction>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  );
}

export function RecordsTab({ project, onChanged }: { project: Project; onChanged: () => Promise<void> }) {
  const manager = project.role === "manager";
  const [zoneId, setZoneId] = useState(project.zones[0]?.id ?? 0);
  const zone = project.zones.find((z) => z.id === zoneId) ?? project.zones[0];
  const { data, error, reload } = useLoad<RecordList>(zone ? `/api/zones/${zone.id}/records` : null);
  const [search, setSearch] = useState("");
  const [adding, setAdding] = useState(false);
  const [editing, setEditing] = useState<DnsRecord | null>(null);
  const [deleting, setDeleting] = useState<DnsRecord | null>(null);

  const visible = useMemo(() => {
    const q = search.trim().toLowerCase();
    if (!data || !q) return data?.records ?? [];
    return data.records.filter((r) => [r.fqdn, r.type, ...r.values].some((s) => s.toLowerCase().includes(q)));
  }, [data, search]);

  if (!zone) {
    return (
      <Card>
        <CardHeader>
          <CardTitle>No zone configured</CardTitle>
          <CardDescription>
            {manager ? "Add a zone and its nsupdate credentials on the Settings tab." : "A project manager has to add a zone first."}
          </CardDescription>
        </CardHeader>
      </Card>
    );
  }

  const done = async () => {
    await Promise.all([reload(), onChanged()]);
  };

  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-center gap-3">
        <ZoneSelect zones={project.zones} value={zone.id} onChange={setZoneId} />
        <Searchbar size="sm" className="w-full md:w-72" placeholder="Filter records" value={search} onValueChange={setSearch} onClear={() => setSearch("")} />
        <Button className="ml-auto" onClick={() => setAdding(true)}>
          <Plus className="h-4 w-4" /> {manager ? "Add record" : "Request record"}
        </Button>
      </div>

      {data?.warning && (
        <Alert variant="warning">
          <AlertTitle>Showing a partial list</AlertTitle>
          <AlertDescription>{data.warning}</AlertDescription>
        </Alert>
      )}
      {error && <ErrorAlert title="Records could not be loaded">{error.message}</ErrorAlert>}
      {!data && !error && <LoadingRows />}

      {data && (
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead>Name</TableHead>
              <TableHead>Type</TableHead>
              <TableHead>TTL</TableHead>
              <TableHead>Values</TableHead>
              <TableHead className="text-right">Actions</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {visible.length === 0 && (
              <TableRow>
                <TableCell colSpan={5} className="py-8 text-center text-text-muted">
                  {data.records.length === 0 ? "This zone has no records yet." : "No record matches the filter."}
                </TableCell>
              </TableRow>
            )}
            {visible.map((r) => (
              <TableRow key={`${r.name}/${r.type}`}>
                <TableCell className="font-mono text-sm">{r.fqdn}</TableCell>
                <TableCell>
                  <Badge variant="outline">{r.type}</Badge>
                </TableCell>
                <TableCell>{r.ttl}</TableCell>
                <TableCell className="max-w-md">
                  <Values values={r.values} />
                </TableCell>
                <TableCell className="text-right whitespace-nowrap">
                  {r.protected ? (
                    <Small>read-only</Small>
                  ) : (
                    <>
                      <Button variant="ghost" size="icon-sm" onClick={() => setEditing(r)} aria-label={`Edit ${r.type} record of ${r.fqdn}`}>
                        <Pencil className="h-4 w-4" />
                      </Button>
                      <Button variant="ghost" size="icon-sm" onClick={() => setDeleting(r)} aria-label={`Delete ${r.type} record of ${r.fqdn}`}>
                        <Trash2 className="h-4 w-4" />
                      </Button>
                    </>
                  )}
                </TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      )}

      {(adding || editing) && (
        <RecordDialog
          zone={zone}
          record={editing}
          manager={manager}
          onDone={done}
          onClose={() => {
            setAdding(false);
            setEditing(null);
          }}
        />
      )}
      {deleting && <DeleteDialog zone={zone} record={deleting} manager={manager} onDone={done} onClose={() => setDeleting(null)} />}
    </div>
  );
}
