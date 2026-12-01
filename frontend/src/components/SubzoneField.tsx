import { Input, Muted, Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@e-infra/design-system";
import { useEffect, useState } from "react";
import { api, type Availability, type SharedZone } from "../api";
import { Field } from "./shared";

/** "Image Analysis Portal" -> "image-analysis-portal" */
export function toLabel(text: string): string {
  return text
    .toLowerCase()
    .normalize("NFD")
    .replace(/[̀-ͯ]/g, "")
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-+|-+$/g, "")
    .slice(0, 40)
    .replace(/-+$/, "");
}

/** Sub-zone name plus the shared zone it lives in, with a live availability check. */
export function SubzoneField({
  zones,
  zoneId,
  name,
  onZone,
  onName,
  onAvailable,
}: {
  zones: SharedZone[];
  zoneId: number;
  name: string;
  onZone: (id: number) => void;
  onName: (name: string) => void;
  onAvailable: (available: boolean) => void;
}) {
  const [state, setState] = useState<Availability | null>(null);

  useEffect(() => {
    setState(null);
    onAvailable(false);
    if (!name) return;
    let stale = false;
    const timer = setTimeout(async () => {
      try {
        const result = await api<Availability>("GET", `/api/shared-zones/${zoneId}/availability?name=${encodeURIComponent(name)}`);
        if (!stale) {
          setState(result);
          onAvailable(result.available);
        }
      } catch {
        /* the submit reports the problem */
      }
    }, 300);
    return () => {
      stale = true;
      clearTimeout(timer);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [name, zoneId]);

  return (
    <Field label="Sub-zone name" htmlFor="sz-name">
      <div className="flex items-center gap-2">
        <Input id="sz-name" className="min-w-0 flex-1 font-mono" value={name} onChange={(e) => onName(e.target.value.toLowerCase())} placeholder="my-app" required />
        <span className="font-mono text-text-muted">.</span>
        <Select value={String(zoneId)} onValueChange={(v) => onZone(Number(v))}>
          <SelectTrigger className="w-auto font-mono" aria-label="Shared zone">
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            {zones.map((z) => (
              <SelectItem key={z.id} value={String(z.id)} className="font-mono">
                {z.name}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
      </div>
      {state?.available && <Muted className="text-success-700">{state.fqdn} is available</Muted>}
      {state && !state.available && <Muted className="text-error-700">{state.reason}</Muted>}
      <Muted>Your project manages this name and everything under it.</Muted>
    </Field>
  );
}
