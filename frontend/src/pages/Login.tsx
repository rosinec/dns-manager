import {
  Alert,
  AlertDescription,
  AlertTitle,
  Button,
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
  Input,
  Textarea,
} from "@e-infra/design-system";
import { useState, type FormEvent } from "react";
import { api, errorMessage, type AppConfig } from "../api";
import { ErrorAlert, Field } from "../components/shared";

export function Login({ config, onSignedIn }: { config: AppConfig; onSignedIn: () => Promise<void> }) {
  const failed = new URLSearchParams(window.location.search).has("error");
  const [sub, setSub] = useState("dev-user");
  const [entitlements, setEntitlements] = useState("");
  const [error, setError] = useState("");

  const devLogin = async (e: FormEvent) => {
    e.preventDefault();
    try {
      await api("POST", "/auth/dev-login", {
        sub,
        name: sub,
        entitlements: entitlements
          .split("\n")
          .map((s) => s.trim())
          .filter(Boolean),
      });
      window.history.replaceState(null, "", "/");
      await onSignedIn();
    } catch (err) {
      setError(errorMessage(err));
    }
  };

  return (
    <div className="mx-auto flex w-full max-w-md flex-col gap-4 md:gap-6">
      {failed && <ErrorAlert title="Sign-in failed">The identity provider did not complete the sign-in. Try again.</ErrorAlert>}
      <Card>
        <CardHeader>
          <CardTitle>Sign in</CardTitle>
          <CardDescription>Manage the DNS records of your projects.</CardDescription>
        </CardHeader>
        <CardContent>
          {config.oidc_enabled ? (
            <Button asChild className="w-full">
              <a href="/auth/login">Sign in with e-INFRA CZ</a>
            </Button>
          ) : (
            <Alert variant="warning">
              <AlertTitle>Single sign-on is not configured</AlertTitle>
              <AlertDescription>Set OIDC_ISSUER and OIDC_CLIENT_ID on the server.</AlertDescription>
            </Alert>
          )}
        </CardContent>
      </Card>

      {config.dev_auth_enabled && (
        <Card>
          <CardHeader>
            <CardTitle>Development sign-in</CardTitle>
            <CardDescription>Enabled by DEV_AUTH_ENABLED. Signs in as any user without a password.</CardDescription>
          </CardHeader>
          <CardContent>
            <form onSubmit={devLogin} className="flex flex-col gap-4">
              <Field label="User" htmlFor="dev-sub">
                <Input id="dev-sub" value={sub} onChange={(e) => setSub(e.target.value)} required />
              </Field>
              <Field label="Entitlements" htmlFor="dev-ent" hint="One eduPersonEntitlement value per line.">
                <Textarea id="dev-ent" rows={3} value={entitlements} onChange={(e) => setEntitlements(e.target.value)} />
              </Field>
              {error && <ErrorAlert>{error}</ErrorAlert>}
              <Button type="submit" variant="outline">
                Sign in as this user
              </Button>
            </form>
          </CardContent>
        </Card>
      )}
    </div>
  );
}
