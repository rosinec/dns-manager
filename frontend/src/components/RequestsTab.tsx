import {
  Button,
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  Muted,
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
import { useState } from "react";
import { toast } from "sonner";
import { api, errorMessage, formatTime, useLoad, type Change, type Project } from "../api";
import { useSession } from "../App";
import { ActionBadge, ErrorAlert, Field, LoadingRows, StatusBadge, Values } from "./shared";

const FILTERS = ["open", "all", "applied", "rejected", "cancelled"] as const;
type Filter = (typeof FILTERS)[number];

const fqdn = (c: Change) => (c.name === "@" ? c.zone_name : `${c.name}.${c.zone_name}`);

function ReviewDialog({
  change,
  decision,
  onClose,
  onDone,
}: {
  change: Change;
  decision: "approve" | "reject";
  onClose: () => void;
  onDone: () => Promise<void>;
}) {
  const [comment, setComment] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const approve = decision === "approve";

  const submit = async () => {
    setBusy(true);
    try {
      const result = await api<Change>("POST", `/api/changes/${change.id}/${decision}`, { comment });
      if (result.status === "applied") toast.success("Request approved and applied");
      else if (result.status === "rejected") toast.success("Request rejected");
      else toast.error("The name server refused the change", { description: result.error });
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
        <DialogHeader>
          <DialogTitle>{approve ? "Approve and apply request?" : "Reject request?"}</DialogTitle>
          <DialogDescription>
            {change.requester_name} asked to {change.action} the {change.type} record of {fqdn(change)}.
            {approve && " Approving sends the change to the name server right away."}
          </DialogDescription>
        </DialogHeader>
        <ChangeDetails change={change} />
        <Field label="Comment for the requester (optional)" htmlFor="review-comment">
          <Textarea id="review-comment" rows={2} value={comment} onChange={(e) => setComment(e.target.value)} />
        </Field>
        {error && <ErrorAlert>{error}</ErrorAlert>}
        <DialogFooter>
          <Button variant="outline" onClick={onClose}>
            Cancel
          </Button>
          <Button variant={approve ? "success" : "error"} disabled={busy} onClick={() => void submit()}>
            {approve ? "Approve and apply" : "Reject request"}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

function ChangeDetails({ change }: { change: Change }) {
  return (
    <div className="flex flex-col gap-2">
      {change.action !== "delete" && (
        <div>
          <Muted>New value{change.values.length === 1 ? "" : "s"} · TTL {change.ttl}</Muted>
          <Values values={change.values} />
        </div>
      )}
      {change.previous && (
        <div>
          <Muted>
            {change.action === "delete" ? "Removes" : "Replaces"} · TTL {change.previous.ttl}
          </Muted>
          <Values values={change.previous.values} />
        </div>
      )}
    </div>
  );
}

export function RequestsTab({ project, onChanged }: { project: Project; onChanged: () => Promise<void> }) {
  const { user } = useSession();
  const manager = project.role === "manager";
  const { data, error, reload } = useLoad<Change[]>(`/api/projects/${project.id}/changes`);
  const [filter, setFilter] = useState<Filter>(project.pending_changes > 0 ? "open" : "all");
  const [review, setReview] = useState<{ change: Change; decision: "approve" | "reject" } | null>(null);

  const done = async () => {
    await Promise.all([reload(), onChanged()]);
  };
  const cancel = async (change: Change) => {
    try {
      await api("POST", `/api/changes/${change.id}/cancel`);
      toast.success("Request cancelled");
      await done();
    } catch (err) {
      toast.error(errorMessage(err));
    }
  };

  const visible = (data ?? []).filter((c) =>
    filter === "all" ? true : filter === "open" ? c.status === "pending" || c.status === "failed" : c.status === filter,
  );

  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-center gap-3">
        <Select value={filter} onValueChange={(v) => setFilter(v as Filter)}>
          <SelectTrigger className="w-full md:w-56" aria-label="Filter requests">
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            <SelectItem value="open">Waiting for review</SelectItem>
            <SelectItem value="all">All changes</SelectItem>
            <SelectItem value="applied">Applied</SelectItem>
            <SelectItem value="rejected">Rejected</SelectItem>
            <SelectItem value="cancelled">Cancelled</SelectItem>
          </SelectContent>
        </Select>
        <Small>
          {manager
            ? "Changes requested by members wait here for your decision."
            : "Your changes are applied once a project manager approves them."}
        </Small>
      </div>

      {error && <ErrorAlert title="Requests could not be loaded">{error.message}</ErrorAlert>}
      {!data && !error && <LoadingRows />}

      {data && (
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead>Record</TableHead>
              <TableHead>Change</TableHead>
              <TableHead>Requested</TableHead>
              <TableHead>Status</TableHead>
              <TableHead className="text-right">Actions</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {visible.length === 0 && (
              <TableRow>
                <TableCell colSpan={5} className="py-8 text-center text-text-muted">
                  {filter === "open" ? "Nothing is waiting for review." : "No changes to show."}
                </TableCell>
              </TableRow>
            )}
            {visible.map((c) => (
              <TableRow key={c.id} className="align-top">
                <TableCell>
                  <div className="flex items-center gap-2">
                    <ActionBadge action={c.action} />
                    <span className="font-mono text-sm">{fqdn(c)}</span>
                  </div>
                  <Muted className="mt-1">{c.type} record</Muted>
                </TableCell>
                <TableCell className="max-w-sm whitespace-normal">
                  <ChangeDetails change={c} />
                </TableCell>
                <TableCell className="whitespace-normal">
                  {c.requester_name}
                  <Muted>{formatTime(c.created_at)}</Muted>
                  {c.comment && <Muted className="mt-1 italic">“{c.comment}”</Muted>}
                </TableCell>
                <TableCell className="max-w-xs whitespace-normal">
                  <StatusBadge status={c.status} />
                  {c.reviewer_name && c.source === "ui" && c.reviewer_name !== c.requester_name && (
                    <Muted className="mt-1">
                      by {c.reviewer_name}, {formatTime(c.reviewed_at)}
                    </Muted>
                  )}
                  {c.review_comment && <Muted className="italic">“{c.review_comment}”</Muted>}
                  {c.status === "failed" && <Muted className="text-error-700">{c.error}</Muted>}
                </TableCell>
                <TableCell className="text-right whitespace-nowrap">
                  {manager && (c.status === "pending" || c.status === "failed") && (
                    <div className="flex justify-end gap-2">
                      <Button size="sm" variant="success" onClick={() => setReview({ change: c, decision: "approve" })}>
                        {c.status === "failed" ? "Retry" : "Approve"}
                      </Button>
                      <Button size="sm" variant="outline" onClick={() => setReview({ change: c, decision: "reject" })}>
                        Reject
                      </Button>
                    </div>
                  )}
                  {!manager && c.status === "pending" && c.requester_sub === user.sub && (
                    <Button size="sm" variant="outline" onClick={() => void cancel(c)}>
                      Cancel request
                    </Button>
                  )}
                </TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      )}

      {review && <ReviewDialog {...review} onDone={done} onClose={() => setReview(null)} />}
    </div>
  );
}
