# Custom Domains

Every Environment gets one `default_subdomain` Domain automatically at
project-creation time (`<project>-<env>.apps.yourdomain.com`, see
`dev/13-infrastructure-and-placement.md`). Customers can additionally
attach their own domain per environment — `api.acme.com` for production,
`staging.acme.com` for staging, independently.

## Data model

`Domain.environment` is a **ForeignKey**, not the earlier OneToOne — an
Environment has exactly one `default_subdomain` Domain plus zero or more
`custom` ones. The default subdomain is created once by
`projects/serializers.py` at project creation and can never be removed
(`EnvironmentDomainDeleteView` rejects deleting a `kind=default_subdomain`
row with a 400).

## API

- `GET /environments/{id}/domains/` — every Domain for that environment,
  default subdomain first in practice (created first).
- `POST /environments/{id}/domains/` — add a custom one. Server-side
  validates hostname format and global uniqueness (two different
  customers can't both claim `app.example.com`).
- `DELETE /environments/{id}/domains/{domain_id}/` — remove a custom
  domain; 400 if it's the default subdomain.

## What "adding" a domain does today (MVP) vs. a real implementation

MVP: adding a custom domain creates a `Domain(kind="custom",
ssl_status="pending")` row. **Nothing else happens automatically yet** —
no DNS check, no certificate issuance. The row exists so the UI and data
model are correct and ready; the operational pieces are still manual:

1. Tell the customer to point a CNAME at their environment's default
   subdomain (the UI's success toast already says this).
2. An operator (or, later, a background job) verifies the CNAME resolves
   correctly.
3. Traefik requests a Let's Encrypt certificate for the new hostname via
   HTTP-01 (per `install/03-traefik-dns-ssl.md` — this works per-domain
   without needing DNS-01/wildcard, unlike the platform's own wildcard
   subdomain cert).
4. `ssl_status` flips to `active` once the cert is issued, or `error` if
   issuance fails (bad CNAME, CAA record blocking Let's Encrypt, etc.)

Building the automated verification + cert-issuance job (steps 2-4) is the
concrete next piece of work here — the API/data model already has the
right shape for it (`ssl_status` transitions are exactly what such a job
would drive).

## Security note

Hostname uniqueness is enforced globally (`Domain.hostname` has a unique
constraint) specifically so one customer can never claim a domain another
customer has already attached — this is the same spirit as the
collision-resistant default-subdomain slug in `dev/13-infrastructure-and-
placement.md`.
