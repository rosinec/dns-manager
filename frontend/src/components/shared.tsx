import {
  Alert,
  AlertDescription,
  AlertTitle,
  Badge,
  Label,
  Muted,
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
  Skeleton,
} from "@e-infra/design-system";
import type { ReactNode } from "react";
import type { ChangeStatus, Role, Zone } from "../api";

const statusClass: Record<ChangeStatus, string> = {
  pending: "bg-warning-100 text-warning-900",
  applied: "bg-success-100 text-success-900",
  rejected: "bg-error-100 text-error-900",
  failed: "bg-error-100 text-error-900",
  cancelled: "bg-base-200 text-base-800",
};

export function StatusBadge({ status }: { status: ChangeStatus }) {
  return <Badge className={statusClass[status]}>{status}</Badge>;
}

const actionClass = {
  create: "bg-success-100 text-success-900",
  update: "bg-info-100 text-info-900",
  delete: "bg-error-100 text-error-900",
} as const;

export function ActionBadge({ action }: { action: keyof typeof actionClass }) {
  return <Badge className={actionClass[action]}>{action}</Badge>;
}

export function RoleBadge({ role }: { role: Role }) {
  return <Badge variant={role === "manager" ? "default" : "secondary"}>{role}</Badge>;
}

export function Field({
  label,
  htmlFor,
  hint,
  children,
}: {
  label: string;
  htmlFor?: string;
  hint?: ReactNode;
  children: ReactNode;
}) {
  return (
    <div className="flex flex-col gap-2">
      <Label htmlFor={htmlFor}>{label}</Label>
      {children}
      {hint && <Muted>{hint}</Muted>}
    </div>
  );
}

export function ErrorAlert({ title = "Something went wrong", children }: { title?: string; children: ReactNode }) {
  return (
    <Alert variant="error">
      <AlertTitle>{title}</AlertTitle>
      <AlertDescription>{children}</AlertDescription>
    </Alert>
  );
}

export function LoadingRows() {
  return (
    <div className="flex flex-col gap-3">
      <Skeleton className="h-8 w-full" />
      <Skeleton className="h-8 w-full" />
      <Skeleton className="h-8 w-2/3" />
    </div>
  );
}

export function ZoneSelect({
  zones,
  value,
  onChange,
}: {
  zones: Zone[];
  value: number;
  onChange: (id: number) => void;
}) {
  if (zones.length < 2) return null;
  return (
    <Select value={String(value)} onValueChange={(v) => onChange(Number(v))}>
      <SelectTrigger className="w-full md:w-64" aria-label="Zone">
        <SelectValue />
      </SelectTrigger>
      <SelectContent>
        {zones.map((z) => (
          <SelectItem key={z.id} value={String(z.id)}>
            {z.name}
          </SelectItem>
        ))}
      </SelectContent>
    </Select>
  );
}

/** Record values, one per line, in monospace; long values wrap instead of stretching the table. */
export function Values({ values }: { values: string[] }) {
  return (
    <div className="flex flex-col gap-1 font-mono text-sm break-all whitespace-normal">
      {values.map((v) => (
        <span key={v}>{v}</span>
      ))}
    </div>
  );
}
