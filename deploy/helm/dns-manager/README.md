# dns-manager Helm chart

Defaults target CERIT-SC Kubernetes (kuba-cluster): Traefik ingress with an automatic
`*.dyn.cloud.e-infra.cz` name and certificate, and PostgreSQL from the CloudNativePG operator.

## 1. Image

```sh
docker --context rosinec build -t cerit.io/<project>/dns-manager:0.1.0 .
docker --context rosinec push cerit.io/<project>/dns-manager:0.1.0
```

Set `image.repository` to the same path.

## 2. OIDC client

Register a client at the identity provider (e-INFRA CZ AAI) with redirect URI
`https://<ingress.host>/auth/callback` and the scopes `openid profile email eduperson_entitlement`.

## 3. Secret

Created once, by hand, so that no secret is stored in values or in git:

```sh
kubectl --context kuba-cluster -n <namespace> create secret generic dns-manager-secrets \
  --from-literal=SECRET_KEY="$(python3 -c 'import secrets; print(secrets.token_urlsafe(48))')" \
  --from-literal=ENCRYPTION_KEY="$(python3 -c 'import base64,os; print(base64.urlsafe_b64encode(os.urandom(32)).decode())')" \
  --from-literal=OIDC_CLIENT_ID='<client id>' \
  --from-literal=OIDC_CLIENT_SECRET='<client secret>'
```

Keep a copy of `ENCRYPTION_KEY`: without it the stored TSIG keys cannot be decrypted.

## 4. Install

```sh
helm --kube-context kuba-cluster -n <namespace> upgrade --install dns-manager deploy/helm/dns-manager \
  --set admin.entitlement='<entitlement of the administrators group>'
```

Without `admin.entitlement` or `admin.subs` nobody can create projects.

## Values worth knowing

| Value | Default | |
|---|---|---|
| `image.repository`, `image.tag` | `cerit.io/xrosinec/dns-manager`, chart appVersion | |
| `ingress.host` | `dns-manager.dyn.cloud.e-infra.cz` | also sets `BASE_URL` |
| `oidc.issuer` | `https://login.e-infra.cz/oidc` | |
| `admin.entitlement`, `admin.subs` | empty | administrators |
| `existingSecret` | `dns-manager-secrets` | see step 3 |
| `postgres.enabled` | `true` | CloudNativePG cluster `<release>-db`, one instance on `nfs-csi`, no object-store backups |
| `externalDatabase.existingSecret` | empty | used when `postgres.enabled=false` |
| `networkPolicy.enabled` | `true` | only the ingress controller reaches the app; keep on while `forwardedAllowIps` is `*` |

## Notes

- There are no schema migrations yet; tables are created at startup. Upgrade with care.
- The name servers of managed zones must be reachable from the cluster on TCP 53 and accept the
  TSIG key from the cluster's egress addresses.
