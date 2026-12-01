import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
  Badge,
  Button,
  ContentHeading,
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  Input,
  Label,
  Lead,
  RadioGroup,
  RadioGroupItem,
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
import { toast } from "sonner";
import { api, errorMessage, useLoad, type SharedZoneAdmin } from "../api";
import { useSession } from "../App";
import { NsupdateFields, nsupdateBody, nsupdateForm } from "../components/NsupdateFields";
import { ErrorAlert, Field, LoadingRows } from "../components/shared";

type Check = { ok: boolean; detail: string };

function reportCheck(name: string, check: Check, saved = false) {
  const prefix = saved ? `Shared zone ${name} saved` : name;
  if (check.ok) toast.success(saved ? prefix : `${name}: connection works`, { description: check.detail });
  else toast.warning(saved ? `${prefix}, but the connection test failed` : `${name}: connection failed`, { description: check.detail });
}

function SharedZoneDialog({ zone, onClose, onDone }: { zone: SharedZoneAdmin | null; onClose: () => void; onDone: () => Promise<void> }) {
  const [form, setForm] = useState(() => nsupdateForm(zone));
  const [who, setWho] = useState<"entitlements" | "everyone">(zone?.open_to_all ? "everyone" : "entitlements");
  const [entitlements, setEntitlements] = useState(zone?.allowed_entitlements.join("\n") ?? "");
  const [reserved, setReserved] = useState(zone?.reserved.join(", ") ?? "www, mail, ns1, ns2");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    const body = {
      ...nsupdateBody(form),
      open_to_all: who === "everyone",
      allowed_entitlements: entitlements.split("\n"),
      reserved: reserved.split(/[\s,]+/).filter(Boolean),
    };
    try {
      const saved = zone
        ? await api<SharedZoneAdmin>("PUT", `/api/admin/shared-zones/${zone.id}`, body)
        : await api<SharedZoneAdmin>("POST", "/api/admin/shared-zones", body);
      await onDone();
      onClose();
      reportCheck(saved.name, await api<Check>("POST", `/api/admin/shared-zones/${saved.id}/check`), true);
    } catch (err) {
      setError(errorMessage(err));
      setBusy(false);
    }
  };

  return (
    <Dialog open onOpenChange={(open) => !open && onClose()}>
      <DialogContent className="max-h-[90vh] overflow-y-auto">
        <form onSubmit={submit} className="flex flex-col gap-4">
          <DialogHeader>
            <DialogTitle>{zone ? `Edit ${zone.name}` : "Add shared zone"}</DialogTitle>
            <DialogDescription>
              Projects get a sub-zone such as my-app.{form.name || "example.org"} and manage records under it. They never see these credentials. Allow
              the key to transfer the zone, so that sub-zones can be listed and cleaned up on release.
            </DialogDescription>
          </DialogHeader>
          <NsupdateFields form={form} onChange={setForm} existing={!!zone} />
          <Field label="Who can create projects in this zone">
            <RadioGroup value={who} onValueChange={(v) => setWho(v as "entitlements" | "everyone")} className="flex flex-wrap gap-4">
              <Label htmlFor="sz-ent" className="flex items-center gap-2 font-normal">
                <RadioGroupItem id="sz-ent" value="entitlements" /> Holders of these entitlements
              </Label>
              <Label htmlFor="sz-all" className="flex items-center gap-2 font-normal">
                <RadioGroupItem id="sz-all" value="everyone" /> Everyone signed in
              </Label>
            </RadioGroup>
          </Field>
          {who === "entitlements" && (
            <Field label="Entitlements" htmlFor="sz-ents" hint="One eduPersonEntitlement per line; holding any of them is enough. Leave empty for administrators only.">
              <Textarea id="sz-ents" rows={3} className="font-mono text-sm" value={entitlements} onChange={(e) => setEntitlements(e.target.value)} />
            </Field>
          )}
          <Field label="Reserved names" htmlFor="sz-res" hint="Names that cannot be taken as a sub-zone, separated by commas.">
            <Input id="sz-res" className="font-mono" value={reserved} onChange={(e) => setReserved(e.target.value)} />
          </Field>
          {error && <ErrorAlert title="The shared zone was not saved">{error}</ErrorAlert>}
          <DialogFooter>
            <Button type="button" variant="outline" onClick={onClose}>
              Cancel
            </Button>
            <Button type="submit" disabled={busy}>
              {zone ? "Save shared zone" : "Add shared zone"}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}

export function SharedZones() {
  const { reloadSharedZones } = useSession();
  const { data, error, reload } = useLoad<SharedZoneAdmin[]>("/api/admin/shared-zones");
  const [dialog, setDialog] = useState<{ zone: SharedZoneAdmin | null } | null>(null);
  const [removing, setRemoving] = useState<SharedZoneAdmin | null>(null);

  const done = async () => {
    await Promise.all([reload(), reloadSharedZones()]);
  };
  const test = async (zone: SharedZoneAdmin) => {
    try {
      reportCheck(zone.name, await api<Check>("POST", `/api/admin/shared-zones/${zone.id}/check`));
    } catch (err) {
      toast.error(errorMessage(err));
    }
  };
  const remove = async (zone: SharedZoneAdmin) => {
    try {
      await api("DELETE", `/api/admin/shared-zones/${zone.id}`);
      toast.success(`Shared zone ${zone.name} removed`);
      await done();
    } catch (err) {
      toast.error(errorMessage(err));
    }
    setRemoving(null);
  };

  return (
    <>
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <ContentHeading className="mb-2">Shared zones</ContentHeading>
          <Lead>Preconfigured zones in which people can create projects with a sub-zone of their own.</Lead>
        </div>
        <Button onClick={() => setDialog({ zone: null })}>
          <Plus className="h-4 w-4" /> Add shared zone
        </Button>
      </div>

      {error && <ErrorAlert title="Shared zones could not be loaded">{error.message}</ErrorAlert>}
      {!data && !error && <LoadingRows />}
      {data && (
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead>Zone</TableHead>
              <TableHead>Name server</TableHead>
              <TableHead>Who can use it</TableHead>
              <TableHead>Sub-zones</TableHead>
              <TableHead className="text-right">Actions</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {data.length === 0 && (
              <TableRow>
                <TableCell colSpan={5} className="py-8 text-center text-text-muted">
                  No shared zones yet. Until you add one, only administrators can create projects.
                </TableCell>
              </TableRow>
            )}
            {data.map((z) => (
              <TableRow key={z.id} className="align-top">
                <TableCell className="font-mono text-sm">{z.name}</TableCell>
                <TableCell>
                  <span className="font-mono text-sm">
                    {z.config.server}:{z.config.port}
                  </span>
                  <Small>{z.config.key_name}</Small>
                </TableCell>
                <TableCell className="max-w-sm whitespace-normal">
                  {z.open_to_all ? (
                    <Badge variant="secondary">Everyone signed in</Badge>
                  ) : z.allowed_entitlements.length === 0 ? (
                    <Small>Administrators only</Small>
                  ) : (
                    <div className="flex flex-col items-start gap-1">
                      {z.allowed_entitlements.map((e) => (
                        <Badge key={e} variant="outline" className="max-w-full font-mono break-all whitespace-normal">
                          {e}
                        </Badge>
                      ))}
                    </div>
                  )}
                </TableCell>
                <TableCell>{z.subzones}</TableCell>
                <TableCell>
                  <div className="flex justify-end gap-2">
                    <Button size="sm" variant="outline" onClick={() => void test(z)}>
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
      )}

      {dialog && <SharedZoneDialog zone={dialog.zone} onDone={done} onClose={() => setDialog(null)} />}
      {removing && (
        <AlertDialog open onOpenChange={(open) => !open && setRemoving(null)}>
          <AlertDialogContent>
            <AlertDialogHeader>
              <AlertDialogTitle>Remove shared zone {removing.name}?</AlertDialogTitle>
              <AlertDialogDescription>
                {removing.subzones > 0
                  ? `${removing.subzones} project sub-zone(s) still use it. Release them first; the zone cannot be removed while they exist.`
                  : "Its stored credentials are deleted. Records on the name server are not touched."}
              </AlertDialogDescription>
            </AlertDialogHeader>
            <AlertDialogFooter>
              <AlertDialogCancel>Keep zone</AlertDialogCancel>
              {removing.subzones === 0 && (
                <AlertDialogAction variant="error" onClick={() => void remove(removing)}>
                  Remove shared zone
                </AlertDialogAction>
              )}
            </AlertDialogFooter>
          </AlertDialogContent>
        </AlertDialog>
      )}
    </>
  );
}
