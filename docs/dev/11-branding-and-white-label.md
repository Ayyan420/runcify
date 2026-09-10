# Branding: Codebase Name vs. Product Brand

## The distinction

**"Runcify"** is only this codebase's engineering codename — used in Docker
image names, internal service names, environment variable prefixes, git
repo name, and throughout these docs so there's an unambiguous word to
refer to "the platform" while writing code and docs. It is not necessarily
what customers see.

**The actual product brand** — display name, logo, favicon, accent color,
support email — lives in the `BrandConfig` row in the ops database (see
`dev/03-data-model.md`) and is read at runtime, never hardcoded into the
frontend. You manage it the same way you manage everything else internal:
through Django Admin, as a superuser.

This split costs almost nothing to build now and buys you two things: you
can rename the customer-facing product without touching code, and you're
already positioned for white-labeling later (Phase 4 in the original
roadmap) without a rewrite — a reseller's `BrandConfig` is just another row.

## What's genuinely DB-dynamic (no rebuild/redeploy needed)

The frontend calls `GET /branding/` once on load (cached client-side) and
renders from the response:
- Product name (page titles, header, emails)
- Logo image (served from a URL — object storage or a small media endpoint,
  not baked into the frontend build)
- Primary accent color (applied as a CSS custom property, e.g.
  `--brand-primary`, so the whole UI re-themes from one value)
- Support email shown in footers/error states

Change any of these in Django Admin and they take effect immediately for
every visitor, no deploy required.

## What's build-time or infrastructure-level, and why

Be honest with yourself about these — they're real, and pretending they're
as dynamic as the fields above will bite you:

- **Favicon**: browsers cache favicons aggressively; treat changes here as
  "eventually consistent," not instant, even though the underlying value is
  DB-driven.
- **The domain itself** (`runcify.yourdomain.com`, `apps.yourdomain.com`):
  changing the actual hostname a customer visits requires new DNS records
  and a new certificate — not something `BrandConfig` can do alone. For
  MVP, one platform = one domain. Multi-domain (each reseller/white-label
  customer on their own domain) is real infra work: per-domain routing in
  Traefik and per-domain certificate issuance, deferred until you actually
  have a reseller to build it for.
- **Outbound email sending domain** (SPF/DKIM): if transactional email
  should come from `notifications@yourbrand.com` instead of a shared
  domain, that's a mail-provider configuration per brand, not a `BrandConfig`
  field.
- **App Store / Play Store listings**, if you ever ship a mobile wrapper —
  entirely outside this system.

## MVP scope: single row, no white-label yet

For now, `BrandConfig` has exactly one row — there is one product, one
brand. Don't build workspace-level or reseller-level brand overrides until
you have a concrete reseller to build them for; the schema note in
`dev/03-data-model.md` just makes sure today's design doesn't make that
addition painful later (a future `workspace_id` nullable FK on
`BrandConfig`, defaulting to the single platform row when null, is a small
migration — not a rearchitecture).

## Practical setup

1. Add a `BrandConfig` migration with the single seed row (your actual
   product name, logo, color) as part of initial deploy — see
   `install/05-runcify-app-deployment.md`'s first-time setup, add a
   `python manage.py loaddata brand_config_initial` step (or equivalent)
   right after `migrate`.
2. Frontend: fetch `/branding/` in the app's root layout before rendering
   anything customer-visible, not per-page — avoids a flash of the wrong
   name/logo.
3. Keep a hardcoded fallback (a neutral default name/color) in the
   frontend for the case the branding endpoint is unreachable — the app
   shouldn't fail to render just because this one call failed.
