import {
  Badge,
  Button,
  Card,
  CardAction,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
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
  Muted,
  RadioGroup,
  RadioGroupItem,
  Small,
} from "@e-infra/design-system";
import { Plus } from "lucide-react";
import { useState, type FormEvent } from "react";
import { Link, useNavigate } from "react-router-dom";
import { toast } from "sonner";
import { api, errorMessage, type Project } from "../api";
import { useSession } from "../App";
import { ErrorAlert, Field, LoadingRows, RoleBadge } from "../components/shared";
import { SubzoneField, toLabel } from "../components/SubzoneField";

function NewProjectDialog({ onClose }: { onClose: () => void }) {
  const { user, sharedZones, reloadProjects } = useSession();
  const navigate = useNavigate();
  const [name, setName] = useState("");
  const [kind, setKind] = useState<"shared" | "custom">(sharedZones.length > 0 ? "shared" : "custom");
  const [zoneId, setZoneId] = useState(sharedZones[0]?.id ?? 0);
  const [subzone, setSubzone] = useState("");
  // The sub-zone follows the display name until the user edits it.
  const [edited, setEdited] = useState(false);
  const [available, setAvailable] = useState(false);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    try {
      const body = kind === "shared" ? { name, subzone: { shared_zone_id: zoneId, name: subzone } } : { name };
      const project = await api<Project>("POST", "/api/projects", body);
      await reloadProjects();
      toast.success(`Project ${project.name} created`);
      onClose();
      navigate(kind === "shared" ? `/projects/${project.id}` : `/projects/${project.id}?tab=settings`);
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
            <DialogTitle>New project</DialogTitle>
            <DialogDescription>You become the manager of the project and its DNS records.</DialogDescription>
          </DialogHeader>

          <Field label="Display name" htmlFor="np-name">
            <Input
              id="np-name"
              value={name}
              onChange={(e) => {
                setName(e.target.value);
                if (!edited) setSubzone(toLabel(e.target.value));
              }}
              placeholder="Image Analysis Portal"
              required
              autoFocus
            />
          </Field>

          {user.is_admin && sharedZones.length > 0 && (
            <Field label="Zone">
              <RadioGroup value={kind} onValueChange={(v) => setKind(v as "shared" | "custom")} className="gap-2">
                <Label htmlFor="np-shared" className="flex cursor-pointer items-start gap-3 rounded-md border border-border p-3 font-normal">
                  <RadioGroupItem id="np-shared" value="shared" className="mt-1" />
                  <span>
                    Sub-zone of a shared zone
                    <Muted>Ready immediately, no credentials needed.</Muted>
                  </span>
                </Label>
                <Label htmlFor="np-custom" className="flex cursor-pointer items-start gap-3 rounded-md border border-border p-3 font-normal">
                  <RadioGroupItem id="np-custom" value="custom" className="mt-1" />
                  <span>
                    Custom zone
                    <Muted>Your own zone with its own nsupdate key. Administrators only.</Muted>
                  </span>
                </Label>
              </RadioGroup>
            </Field>
          )}

          {kind === "shared" ? (
            <SubzoneField
              zones={sharedZones}
              zoneId={zoneId}
              name={subzone}
              onZone={setZoneId}
              onName={(v) => {
                setEdited(true);
                setSubzone(v);
              }}
              onAvailable={setAvailable}
            />
          ) : (
            <Small>You add the zone, its name server and TSIG key on the project's Settings tab right after creating it.</Small>
          )}

          {error && <ErrorAlert title="The project was not created">{error}</ErrorAlert>}
          <DialogFooter>
            <Button type="button" variant="outline" onClick={onClose}>
              Cancel
            </Button>
            <Button type="submit" disabled={busy || (kind === "shared" && !available)}>
              Create project
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}

export function Projects() {
  const { user, projects } = useSession();
  const [creating, setCreating] = useState(false);

  return (
    <>
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <ContentHeading className="mb-2">Projects</ContentHeading>
          <Lead>DNS zones you can manage or request changes in.</Lead>
        </div>
        {user.can_create_projects && (
          <Button onClick={() => setCreating(true)}>
            <Plus className="h-4 w-4" /> New project
          </Button>
        )}
      </div>

      {projects === null && <LoadingRows />}
      {projects?.length === 0 && (
        <Card>
          <CardHeader>
            <CardTitle>No projects yet</CardTitle>
            <CardDescription>
              {user.can_create_projects
                ? "Create a project to get a DNS name of your own."
                : "You are not a member of any project. Access is granted through group membership — ask your project manager or an administrator."}
            </CardDescription>
          </CardHeader>
        </Card>
      )}

      <div className="grid grid-cols-1 gap-4 md:grid-cols-2 md:gap-6 xl:grid-cols-3">
        {projects?.map((p) => (
          <Card key={p.id} animation="translate" className="relative">
            <CardHeader>
              <CardTitle>
                <Link to={`/projects/${p.id}`} className="after:absolute after:inset-0">
                  {p.name}
                </Link>
              </CardTitle>
              <CardAction>
                <RoleBadge role={p.role} />
              </CardAction>
              {p.description && <CardDescription>{p.description}</CardDescription>}
            </CardHeader>
            <CardContent className="flex flex-col gap-2">
              {p.zones.length === 0 ? (
                <Small>No zones configured</Small>
              ) : (
                <div className="flex flex-wrap gap-2">
                  {p.zones.map((z) => (
                    <Badge key={z.id} variant="outline" className="font-mono">
                      {z.name}
                    </Badge>
                  ))}
                </div>
              )}
              {p.pending_changes > 0 && (
                <Small>
                  {p.pending_changes} pending request{p.pending_changes === 1 ? "" : "s"}
                </Small>
              )}
            </CardContent>
          </Card>
        ))}
      </div>

      {creating && <NewProjectDialog onClose={() => setCreating(false)} />}
    </>
  );
}
