import { Input, Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@e-infra/design-system";
import type { NSUpdateConfig } from "../api";
import { Field } from "./shared";

const ALGORITHMS = ["hmac-sha256", "hmac-sha512", "hmac-sha384", "hmac-sha224", "hmac-sha1", "hmac-md5"];

export interface NsupdateForm {
  name: string;
  defaultTtl: string;
  server: string;
  port: string;
  keyName: string;
  algorithm: string;
  secret: string;
}

export function nsupdateForm(zone?: { name: string; default_ttl: number; config: NSUpdateConfig | null } | null): NsupdateForm {
  return {
    name: zone?.name ?? "",
    defaultTtl: String(zone?.default_ttl ?? 3600),
    server: zone?.config?.server ?? "",
    port: String(zone?.config?.port ?? 53),
    keyName: zone?.config?.key_name ?? "",
    algorithm: zone?.config?.key_algorithm ?? "hmac-sha256",
    secret: "",
  };
}

/** Request body shared by project zones and shared zones. */
export function nsupdateBody(form: NsupdateForm) {
  return {
    name: form.name,
    backend: "nsupdate",
    default_ttl: Number(form.defaultTtl),
    config: { server: form.server, port: Number(form.port), key_name: form.keyName, key_algorithm: form.algorithm },
    secrets: { key_secret: form.secret },
  };
}

/** Zone name, name server and TSIG key fields. `existing` locks the zone name and makes the secret optional. */
export function NsupdateFields({
  form,
  onChange,
  existing,
}: {
  form: NsupdateForm;
  onChange: (form: NsupdateForm) => void;
  existing: boolean;
}) {
  const set = (key: keyof NsupdateForm) => (e: { target: { value: string } }) => onChange({ ...form, [key]: e.target.value });
  return (
    <>
      <div className="grid grid-cols-3 gap-4">
        <div className="col-span-2">
          <Field label="Zone" htmlFor="zn-name">
            <Input id="zn-name" className="font-mono" value={form.name} onChange={set("name")} placeholder="example.org" disabled={existing} required />
          </Field>
        </div>
        <Field label="Default TTL" htmlFor="zn-ttl">
          <Input id="zn-ttl" type="number" min={1} max={604800} value={form.defaultTtl} onChange={set("defaultTtl")} required />
        </Field>
        <div className="col-span-2">
          <Field label="Primary name server" htmlFor="zn-server">
            <Input id="zn-server" className="font-mono" value={form.server} onChange={set("server")} placeholder="ns1.example.org" required />
          </Field>
        </div>
        <Field label="Port" htmlFor="zn-port">
          <Input id="zn-port" type="number" min={1} max={65535} value={form.port} onChange={set("port")} required />
        </Field>
        <div className="col-span-2">
          <Field label="TSIG key name" htmlFor="zn-key">
            <Input id="zn-key" className="font-mono" value={form.keyName} onChange={set("keyName")} required />
          </Field>
        </div>
        <Field label="Algorithm" htmlFor="zn-alg">
          <Select value={form.algorithm} onValueChange={(algorithm) => onChange({ ...form, algorithm })}>
            <SelectTrigger id="zn-alg" className="w-full">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              {ALGORITHMS.map((a) => (
                <SelectItem key={a} value={a}>
                  {a}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </Field>
      </div>
      <Field
        label="TSIG key secret"
        htmlFor="zn-secret"
        hint={existing ? "Leave empty to keep the stored secret. It is encrypted and never shown." : "Base64. Stored encrypted and never shown again."}
      >
        <Input id="zn-secret" type="password" autoComplete="off" className="font-mono" value={form.secret} onChange={set("secret")} required={!existing} />
      </Field>
    </>
  );
}
