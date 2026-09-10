# Performance, SEO & Uptime — Realistic Targets

This file exists to stop "100% uptime" and "fully optimized SEO" from
becoming implicit promises just because nobody wrote down what's actually
achievable. Read it before writing any marketing copy or customer-facing
SLA language.

## Uptime

**No platform promises 100% uptime, and this one specifically cannot at
MVP scale.** The single-server design in `dev/01-architecture-overview.md`
puts your own platform, the database, the job queue, and every customer's
containers on one machine — a hardware fault or provider outage takes all
of it down together. That's an accepted tradeoff for launching fast, not a
reliability guarantee.

Realistic targets, mapped to the roadmap phases in `docs/README.md`:

| Phase | Setup | Realistic target | Notes |
|---|---|---|---|
| MVP (Phase 0/1) | One server | No published number | Monitor, respond fast, be transparent. Don't put an uptime figure in front of customers yet. |
| Phase 3 | Second server, tested restores, alerting live | 99.9% (~8.7 hrs/yr) | First point where a stated target is defensible. |
| Phase 4+ | HA Postgres, redundant app servers, automated failover | 99.95-99.99% | First point where an SLA with credits makes sense. |

## What actually causes downtime at MVP scale

| Cause | Mitigation already in the design |
|---|---|
| Server/provider hardware failure | None — single point of failure by design. Off-server backups (`dev/06-odoo-pipeline.md`, `install/07-secrets-and-integrations.md`) shorten *rebuild* time, they don't prevent the outage. |
| A bad deploy | Mitigated: a failed deploy never replaces a healthy running container (`dev/05-deployment-engine-adapter.md`). |
| One customer's runaway process starving others | Mitigated: per-environment CPU/RAM limits enforced by Docker (`dev/08-security-model.md`). |
| Silent certificate renewal failure | Mitigated by monitoring cert expiry (`dev/10-operations-runbook.md`) — but only if you actually check it. |

## Speed

Two different things, don't conflate them:

1. **Platform-level overhead** — Traefik routing an already-running
   container adds negligible latency. This part is genuinely fine and not
   something a customer will notice.
2. **A customer's actual application speed** — mostly outside platform
   control: their code, database query design, bundle size, image
   optimization. An undersized plan will also make an app feel slow — that's
   a plan-sizing conversation with the customer, not a platform defect.

**Known MVP gap worth fixing earlier than "later": no CDN in front of
static assets.** For static/React sites especially, global load speed
depends heavily on this. Consider pulling a CDN pass-through (e.g.
Cloudflare in front of static builds) into Phase 2 rather than deferring it
with the rest of the scaling work — it's cheap to add and matters
disproportionately for exactly the stacks (React/static) most likely to
care about raw page-load speed.

## SEO

Two unrelated targets — don't let marketing copy blur them together.

### Your own marketing/brand website

Fully within your control. Build it as a separate small site (not the
customer dashboard, which is behind auth and irrelevant to SEO). Checklist:
- Static or server-rendered pages (fast TTFB, no client-side-only render
  blocking crawlers)
- One canonical URL per page, proper `<title>`/meta description/Open Graph
  tags per page
- `sitemap.xml` and `robots.txt`
- HTTPS (already free via Let's Encrypt, same as everything else)
- Mobile-responsive
- Structured data (`Organization`/`Product` schema) where relevant

This is small, cheap, and entirely achievable — treat it as a normal
website build task, separate from the platform engineering work in the
rest of these docs.

### Customer-hosted projects

Runcify can provide good *preconditions* for SEO; it cannot guarantee any
customer's content ranks — same as any other managed hosting platform,
none of which optimize a customer's on-page SEO for them.

What the platform provides:
- HTTPS by default on every environment (a known ranking factor)
- Stable hosting with no crawl-blocking downtime during deploys (the
  zero-downtime deploy guarantee in `dev/05-deployment-engine-adapter.md`
  matters here too, not just for users)
- Correct HTTP status codes (no accidental soft-404s from a misconfigured
  health check)
- **Custom domain support** — this matters more for customer SEO than its
  current "Phase 2, nice to have" placement suggests. A site permanently
  stuck on `project.apps.yourdomain.com` shares that subdomain's domain
  authority with every other customer on it, which actively works against
  their SEO. If SEO outcomes for customer projects are part of your pitch,
  prioritize custom domains earlier than the rest of Phase 2.

What's outside platform control: the customer's actual page content, meta
tags, sitemap, and structured data — that's their application code.

## What to actually tell customers

Don't promise "100% uptime" or "guaranteed SEO results" in any marketing
copy. Accurate, still-compelling language: fast, monitored hosting with
automatic HTTPS, zero-downtime deploys, and infrastructure built for
reliability — backed by a stated uptime target only once you're at the
phase that target is real (see the table above).
