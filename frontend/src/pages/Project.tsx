import { Badge, ContentHeading, Lead, Tabs, TabsContent, TabsList, TabsTrigger } from "@e-infra/design-system";
import { useParams, useSearchParams } from "react-router-dom";
import { useLoad, type Project } from "../api";
import { useSession } from "../App";
import { DynDnsTab } from "../components/DynDnsTab";
import { RecordsTab } from "../components/RecordsTab";
import { RequestsTab } from "../components/RequestsTab";
import { SettingsTab } from "../components/SettingsTab";
import { ErrorAlert, LoadingRows, RoleBadge } from "../components/shared";

export function ProjectPage() {
  const { id } = useParams();
  const { reloadProjects } = useSession();
  const { data: project, error, reload } = useLoad<Project>(`/api/projects/${id}`);
  const [params, setParams] = useSearchParams();

  if (error) return <ErrorAlert title={error.status === 404 ? "Project not found" : undefined}>{error.message}</ErrorAlert>;
  if (!project) return <LoadingRows />;

  const manager = project.role === "manager";
  const tabs = manager ? ["records", "requests", "dyndns", "settings"] : ["records", "requests"];
  const requested = params.get("tab") ?? "";
  const tab = tabs.includes(requested) ? requested : "records";
  // Counters in the header, the sidebar and the project list all derive from the project.
  const refresh = async () => {
    await Promise.all([reload(), reloadProjects()]);
  };

  return (
    <>
      <div>
        <div className="flex flex-wrap items-center gap-3">
          <ContentHeading className="mb-0">{project.name}</ContentHeading>
          <RoleBadge role={project.role} />
        </div>
        {project.description && <Lead className="mt-2">{project.description}</Lead>}
      </div>

      <Tabs value={tab} onValueChange={(t) => setParams(t === "records" ? {} : { tab: t }, { replace: true })}>
        <TabsList>
          <TabsTrigger value="records">Records</TabsTrigger>
          <TabsTrigger value="requests">
            Requests
            {project.pending_changes > 0 && <Badge className="bg-warning-100 text-warning-900">{project.pending_changes}</Badge>}
          </TabsTrigger>
          {manager && <TabsTrigger value="dyndns">DynDNS</TabsTrigger>}
          {manager && <TabsTrigger value="settings">Settings</TabsTrigger>}
        </TabsList>
        <TabsContent value="records" className="pt-4">
          <RecordsTab project={project} onChanged={refresh} />
        </TabsContent>
        <TabsContent value="requests" className="pt-4">
          <RequestsTab project={project} onChanged={refresh} />
        </TabsContent>
        {manager && (
          <TabsContent value="dyndns" className="pt-4">
            <DynDnsTab project={project} />
          </TabsContent>
        )}
        {manager && (
          <TabsContent value="settings" className="pt-4">
            <SettingsTab project={project} onChanged={refresh} />
          </TabsContent>
        )}
      </Tabs>
    </>
  );
}
