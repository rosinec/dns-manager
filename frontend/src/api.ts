import { useCallback, useEffect, useState } from "react";

export type Role = "manager" | "member";

export interface User {
  sub: string;
  name: string;
  email: string;
  is_admin: boolean;
  can_create_projects: boolean;
}

export interface AppConfig {
  oidc_enabled: boolean;
  dev_auth_enabled: boolean;
}

export interface NSUpdateConfig {
  server: string;
  port: number;
  key_name: string;
  key_algorithm: string;
  timeout: number;
}

export interface Zone {
  id: number;
  project_id: number;
  name: string;
  backend: string;
  default_ttl: number;
  /** Only present for managers of zones with their own credentials. */
  config: NSUpdateConfig | null;
  /** Name of the shared zone this is a sub-zone of. */
  shared_zone: string | null;
}

export interface SharedZone {
  id: number;
  name: string;
  default_ttl: number;
}

export interface SharedZoneAdmin extends SharedZone {
  backend: string;
  config: NSUpdateConfig;
  allowed_entitlements: string[];
  open_to_all: boolean;
  reserved: string[];
  subzones: number;
}

export interface Availability {
  available: boolean;
  fqdn: string;
  reason: string;
}

export interface ZoneRemoved {
  purged_names: number;
  purge_complete: boolean;
}

export interface Project {
  id: number;
  slug: string;
  name: string;
  description: string;
  role: Role;
  manager_entitlement: string | null;
  member_entitlement: string | null;
  custom_zones: boolean;
  zones: Zone[];
  pending_changes: number;
}

export interface DnsRecord {
  name: string;
  fqdn: string;
  type: string;
  ttl: number;
  values: string[];
  protected: boolean;
}

export interface RecordList {
  source: "server" | "tracked";
  warning: string;
  records: DnsRecord[];
}

export type ChangeStatus = "pending" | "applied" | "rejected" | "failed" | "cancelled";

export interface Change {
  id: number;
  zone_id: number;
  zone_name: string;
  action: "create" | "update" | "delete";
  name: string;
  type: string;
  ttl: number | null;
  values: string[];
  previous: { ttl: number; values: string[] } | null;
  status: ChangeStatus;
  source: "ui" | "dyndns";
  comment: string;
  requester_sub: string;
  requester_name: string;
  reviewer_name: string | null;
  review_comment: string;
  error: string;
  created_at: string;
  reviewed_at: string | null;
}

export interface DynToken {
  id: number;
  zone_id: number;
  name: string;
  fqdn: string;
  description: string;
  ttl: number;
  created_by: string;
  created_at: string;
  last_used_at: string | null;
  last_ip: string;
  token: string | null;
}

export class ApiError extends Error {
  constructor(
    public status: number,
    message: string,
  ) {
    super(message);
  }
}

function describe(detail: unknown, fallback: string): string {
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail) && detail.length > 0) {
    const first = detail[0] as { loc?: unknown[]; msg?: string };
    const field = (first.loc ?? []).filter((p) => p !== "body").join(".");
    return [field, first.msg].filter(Boolean).join(": ") || fallback;
  }
  return fallback;
}

export async function api<T = void>(method: string, path: string, body?: unknown): Promise<T> {
  const response = await fetch(path, {
    method,
    headers: {
      "X-Requested-With": "dns-manager",
      ...(body === undefined ? {} : { "Content-Type": "application/json" }),
    },
    body: body === undefined ? undefined : JSON.stringify(body),
    credentials: "same-origin",
  });
  if (!response.ok) {
    let detail: unknown;
    try {
      detail = (await response.json()).detail;
    } catch {
      /* not JSON */
    }
    throw new ApiError(response.status, describe(detail, `Request failed (${response.status})`));
  }
  if (response.status === 204) return undefined as T;
  return (await response.json()) as T;
}

export const errorMessage = (e: unknown) => (e instanceof Error ? e.message : String(e));

/** Load data on mount and whenever `key` changes; `reload` refetches while keeping the old data on screen. */
export function useLoad<T>(path: string | null, key: unknown = path) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<ApiError | null>(null);
  const [loading, setLoading] = useState(path !== null);

  const reload = useCallback(async () => {
    if (path === null) return;
    try {
      setData(await api<T>("GET", path));
      setError(null);
    } catch (e) {
      setError(e instanceof ApiError ? e : new ApiError(0, errorMessage(e)));
    } finally {
      setLoading(false);
    }
  }, [path]);

  useEffect(() => {
    setData(null);
    setError(null);
    setLoading(path !== null);
    void reload();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key, reload]);

  return { data, error, loading, reload };
}

export function formatTime(iso: string | null): string {
  if (!iso) return "—";
  return new Date(iso).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
}
