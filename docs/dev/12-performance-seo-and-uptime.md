# Speed, uptime and search engines

What the platform does, and what you should not promise.

## Uptime

No platform has 100%. With everything on one server, a fault of that server takes everything down.

| Cause | What helps |
|---|---|
| A bad deploy | Nothing goes live before it answers, and visitors do not notice the switch (Odoo shows a short maintenance page) |
| One app takes everything | Every container has the CPU, memory and process limits of its plan |
| A certificate runs out | Free ones renew. Everyone is warned before one ends |
| A full disk | Nightly cleaning, a reserve on each server, warnings to customers and staff |
| A server breaks | Not covered. There is no automatic failover. Backups on another machine let you rebuild |

Publish a percentage only after you have measured your own for some months. `tools/loadtest.py` measures what your installation can take.

## Speed

Traefik adds next to nothing. How fast an app is depends on its code and on the size of its plan. Put a CDN in front of apps with visitors all over the world; set `BEHIND_CLOUDFLARE=True` when all traffic of the console comes through Cloudflare.

## Search engines

The public site has a title, description and share picture for each page (admin, Page SEO), a sitemap and `robots.txt`. The web server puts them in the page before it is sent, so previews of shared links on LinkedIn, WhatsApp and the like show your own brand (`core/seo.py`, `page_head`). Without a share picture your logo is used. Sign-in and console pages are not meant for search engines.

For customers' apps: HTTPS, correct answers during a deploy, and their own domain. The content is up to them.
