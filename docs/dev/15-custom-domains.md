# Custom domains

An environment has one free address (`kind="default_subdomain"`, made with the project, cannot be removed) and any number of own domains (`kind="custom"`). A hostname can exist once on the whole platform, so nobody can take a domain another customer has connected.

## What happens to a new domain

1. The customer adds it. It is stored as `pending` and gets no traffic yet.
2. The Domains tab shows the record to make: a CNAME to the free address, or an A record to the server.
3. **Verify DNS** looks the domain up (`environments/dnscheck.py`). Only when it really points here is it added to the routes of the app.
4. Traefik asks Let's Encrypt for a certificate over HTTP, so no DNS access is needed (`TRAEFIK_CUSTOM_CERT_RESOLVER`).

A customer can upload a certificate of their own instead. It is checked against the domain and the key, stored encrypted, and handed to Traefik as a file.

Every morning `environments.monitoring.check_certificates` reads how long each certificate is still valid and warns 14, 7, 3 and 1 day before.

## Free addresses

They come from "Default environment domain" in the admin (Branding). With a DNS provider connected, the platform makes the record of each address itself and points it at the right server: [DNS and team access](25-dns-and-team-access.md).
