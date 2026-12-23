# Traefik, DNS & SSL

> `./install.sh` already sets all of this up: Traefik, and one free certificate per name. You only make the DNS records below.
> The rest of this page is for running **your own** Traefik with a wildcard certificate. Read "Your own Traefik" in
> [05](05-runcify-app-deployment.md#your-own-traefik) as well.

## DNS records

Point these at your server's IP before requesting any certificates:

```
runcify.yourdomain.com        A     <server-ip>     # the Runcify dashboard/API itself
*.apps.yourdomain.com      A     <server-ip>     # every customer environment
```

The wildcard is what lets a new environment go live instantly with SSL —
no per-environment DNS record needed, Traefik routes based on the hostname
and the wildcard cert covers all of them.

## Wildcard certificate requires DNS-01

Let's Encrypt's HTTP-01 challenge cannot issue wildcard certs. You need
DNS-01, which means Traefik needs API credentials for your DNS provider so
it can create the temporary TXT record Let's Encrypt checks.

## Traefik configuration (static)

```yaml
# traefik.yml
entryPoints:
  web:
    address: ":80"
    http:
      redirections:
        entryPoint:
          to: websecure
          scheme: https
  websecure:
    address: ":443"

certificatesResolvers:
  letsencrypt:
    acme:
      email: you@yourdomain.com
      storage: /letsencrypt/acme.json
      dnsChallenge:
        provider: cloudflare   # or route53, etc. -- match your DNS provider

providers:
  docker:
    exposedByDefault: false    # containers must opt in via labels, not auto-exposed
```

Provider API credentials (e.g. `CF_DNS_API_TOKEN` for Cloudflare) go in
Traefik's environment, sourced from your secrets file — see
`install/07-secrets-and-integrations.md`.

## Requesting the wildcard cert

Attach the wildcard as a label on any container Traefik routes for (or
request it once explicitly via a dummy router) so it's issued before the
first customer environment needs it:

```yaml
labels:
  - "traefik.http.routers.wildcard.tls.certresolver=letsencrypt"
  - "traefik.http.routers.wildcard.tls.domains[0].main=apps.yourdomain.com"
  - "traefik.http.routers.wildcard.tls.domains[0].sans=*.apps.yourdomain.com"
```

## How a new Environment gets routed automatically

The deployment engine sets Docker labels on each environment's
container when it deploys it, of the shape:

```yaml
labels:
  - "traefik.enable=true"
  - "traefik.http.routers.<env-id>.rule=Host(`<project>-<env>.apps.yourdomain.com`)"
  - "traefik.http.routers.<env-id>.tls.certresolver=letsencrypt"
```

Because the cert is already a wildcard, this specific router doesn't need
to request its own certificate — it rides on the wildcard. Traefik's Docker
provider picks up new containers automatically via `exposedByDefault:
false` + explicit labels, with no config reload needed.

## Verify before moving on

```bash
curl -I https://runcify.yourdomain.com          # once the app is deployed later, expect a valid cert
docker logs traefik 2>&1 | grep -i acme      # confirm cert issuance succeeded, no rate-limit errors
```

Let's Encrypt rate-limits aggressively for repeated failures — test against
their staging CA first (`caServer: https://acme-staging-v02.api.letsencrypt.org/directory`)
while you're getting the config right, then switch to production once it works.

Next: [install the app](05-runcify-app-deployment.md).
