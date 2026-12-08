# dns-manager Helm chart

Defaults target CERIT-SC Kubernetes (kuba-cluster): Traefik ingress with an automatic
`*.dyn.cloud.e-infra.cz` name and certificate, and PostgreSQL from the CloudNativePG operator.

## 1. Image

```sh
docker --context rosinec build -t cerit.io/<project>/dns-manager:0.3.0 .
docker --context rosinec push cerit.io/<project>/dns-manager:0.3.0
```

Set `image.repository` to the same path.

## 2. OIDC client

Register a client at the identity provider (e-INFRA CZ AAI) that is allowed to introspect access
tokens. Nobody signs in with it: users sign in to the my.e-infra.cz portal, which calls this API
with their access token, and this client only checks those tokens. For shared zones restricted to
entitlements, the portal's own client must request the `eduperson_entitlement` scope.

## 3. Secret

Created once, by hand, so that no secret is stored in values or in git:

```sh
kubectl --context kuba-cluster -n <namespace> create secret generic dns-manager-secrets \
  --from-literal=ENCRYPTION_KEY="$(python3 -c 'import base64,os; print(base64.urlsafe_b64encode(os.urandom(32)).decode())')" \
  --from-literal=OIDC_CLIENT_ID='<client id>' \
  --from-literal=OIDC_CLIENT_SECRET='<client secret>'
```

Keep a copy of `ENCRYPTION_KEY`: without it the stored TSIG keys cannot be decrypted.

## 4. Install

```sh
helm --kube-context kuba-cluster -n <namespace> upgrade --install dns-manager deploy/helm/dns-manager \
  --set portal.apiUrl='https://<portal>/api' \
  --set 'oidc.allowedClientIds={<client id of the portal>}' \
  --set portal.adminScope='<the portal's PORTAL_ADMIN_SCOPE>' \
  --set networkPolicy.portal.namespace='<namespace of the portal UI>'
```

Without `portal.adminScope`, `admin.entitlement` or `admin.subs` nobody can add shared zones.

The portal's API must already return `role` in `GET /me/projects/`; projects without it are
ignored, so with an older portal everybody sees an empty list.

## 5. Portal

The portal UI calls the API inside the cluster; only `/nic/update` is published, for DynDNS
clients. Set in the portal UI's deployment (server-side variable, no rebuild needed):

```
DNS_API_URL=http://dns-manager.<namespace>.svc.cluster.local
```

`networkPolicy.portal` lets exactly the portal's pods in: its namespace and the pod labels
(`app.kubernetes.io/name: my-einfra-cz-ui` by default). If the two cannot talk inside the cluster
(another cluster, a policy on the portal's side), publish the API instead with
`--set 'ingress.paths={/}'` and point `DNS_API_URL` at `https://<ingress.host>`.

## 6. Orders from the portal's catalogue

Users get zones by ordering the portal's *DNS* service; this service is its provisioner.

1. Add `PROVISIONER_SECRET` (any long random string) to the Secret of step 3.
2. Let the portal backend's pods in: `--set networkPolicy.portalBackend.namespace=<its namespace>`
   (pod labels default to `app.kubernetes.io/name: my-einfra-backend`).
3. In the portal's Django admin create a Provisioner with the URL
   `http://dns-manager.<namespace>.svc.cluster.local/provisioner/commands` and the same secret, and
   choose it as the provisioner of the *DNS* service type (the type itself comes with
   `python manage.py load_service_catalog`).

## Values worth knowing

| Value | Default | |
|---|---|---|
| `image.repository`, `image.tag` | `cerit.io/xrosinec/dns-manager`, chart appVersion | |
| `ingress.host` | `dns-manager.dyn.cloud.e-infra.cz` | where DynDNS clients reach the service; also sets `PUBLIC_URL` |
| `ingress.paths` | `[/nic/update]` | what is published; add `/` to publish the API too |
| `oidc.issuer` | `https://login.e-infra.cz/oidc` | |
| `oidc.allowedClientIds` | empty | clients whose access tokens are accepted (the portal's); empty accepts any |
| `portal.apiUrl` | empty, required | my.e-infra.cz portal API, the source of projects and roles |
| `portal.adminScope` | empty | scope that marks administrator tokens |
| `admin.entitlement`, `admin.subs` | empty | further administrators |
| `existingSecret` | `dns-manager-secrets` | see step 3 |
| `postgres.enabled` | `true` | CloudNativePG cluster `<release>-db`, one instance on `nfs-csi`, no object-store backups |
| `externalDatabase.existingSecret` | empty | used when `postgres.enabled=false` |
| `networkPolicy.enabled` | `true` | only the ingress controller and the portal reach the app; keep on while `forwardedAllowIps` is `*` |
| `networkPolicy.portal.namespace`, `.podLabels` | empty, `app.kubernetes.io/name: my-einfra-cz-ui` | the portal UI's pods, allowed to call the API |
| `networkPolicy.portalBackend.namespace`, `.podLabels` | empty, `app.kubernetes.io/name: my-einfra-backend` | the portal backend's pods, which send the commands of approved orders |

## Notes

- There are no schema migrations yet; tables are created at startup. Upgrade with care.
- The name servers of managed zones must be reachable from the cluster on TCP 53 and accept the
  TSIG key from the cluster's egress addresses.
