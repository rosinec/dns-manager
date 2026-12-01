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
  Lead,
  Small,
  Textarea,
} from "@e-infra/design-system";
import { Plus } from "lucide-react";
import { useState, type FormEvent } from "react";
import { Link, useNavigate } from "react-router-dom";
import { toast } from "sonner";
import { api, errorMessage, type Project } from "../api";
import { useSession } from "../App";
import { ErrorAlert, Field, LoadingRows, RoleBadge } from "../components/shared";

function NewProjectDialog({ open, onOpenChange }: { open: boolean; onOpenChange: (open: boolean) => void }) {
  const { reloadProjects } = useSession();
  const navigate = useNavigate();
  const [form, setForm] = useState({ slug: "", name: "", description: "", manager_entitlement: "", member_entitlement: "" });
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const set = (key: keyof typeof form) => (e: { target: { value: string } }) => setForm({ ...form, [key]: e.target.value });

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    try {
      const project = await api<Project>("POST", "/api/projects", form);
      await reloadProjects();
      toast.success(`Project ${project.name} created`);
      onOpenChange(false);
      navigate(`/projects/${project.id}?tab=settings`);
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  };

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent>
        <form onSubmit={submit} className="flex flex-col gap-4">
          <DialogHeader>
            <DialogTitle>New project</DialogTitle>
            <DialogDescription>A project groups DNS zones and the team that manages them.</DialogDescription>
          </DialogHeader>
          <Field label="Name" htmlFor="np-name">
            <Input id="np-name" value={form.name} onChange={set("name")} required />
          </Field>
          <Field label="Identifier" htmlFor="np-slug" hint="Lower-case letters, digits and hyphens. Cannot be changed later.">
            <Input id="np-slug" value={form.slug} onChange={set("slug")} pattern="[a-z0-9]([a-z0-9-]*[a-z0-9])?" required />
          </Field>
          <Field label="Description" htmlFor="np-desc">
            <Textarea id="np-desc" rows={2} value={form.description} onChange={set("description")} />
          </Field>
          <Field
            label="Manager entitlement"
            htmlFor="np-mgr"
            hint="eduPersonEntitlement of the group whose members manage zones and approve requests."
          >
            <Input id="np-mgr" value={form.manager_entitlement} onChange={set("manager_entitlement")} placeholder="urn:geant:…:group:project:managers#…" />
          </Field>
          <Field label="Member entitlement" htmlFor="np-mem" hint="Members of this group can view records and request changes.">
            <Input id="np-mem" value={form.member_entitlement} onChange={set("member_entitlement")} placeholder="urn:geant:…:group:project#…" />
          </Field>
          {error && <ErrorAlert>{error}</ErrorAlert>}
          <DialogFooter>
            <Button type="button" variant="outline" onClick={() => onOpenChange(false)}>
              Cancel
            </Button>
            <Button type="submit" disabled={busy}>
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
        {user.is_admin && (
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
              {user.is_admin
                ? "Create the first project to start managing a zone."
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
              <CardDescription>{p.description || p.slug}</CardDescription>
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

      {creating && <NewProjectDialog open onOpenChange={setCreating} />}
    </>
  );
}
