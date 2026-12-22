# Wake on visit

Staging and development environments are stopped after `staging_sleep_hours` without traffic. With wake-on-visit, opening a sleeping site's address starts it again and shows a "waking up" page that reloads every 3 seconds, so nobody has to press Wake.

Turn it on:

1. Set `WAKE_ON_VISIT=True` for the API and worker.
2. Give the API container a low-priority catch-all route in Traefik, so hosts with no running site land on it:

```yaml
- "traefik.http.routers.runcify-wake.rule=HostRegexp(`{host:.+}`)"
- "traefik.http.routers.runcify-wake.priority=1"
- "traefik.http.routers.runcify-wake.entrypoints=websecure"
- "traefik.http.routers.runcify-wake.tls=true"
```

3. Keep a wildcard certificate (DNS challenge) for the default environment domain. A sleeping site can only show the waking page without a browser warning if Traefik still has a certificate for its host. Custom domains keep working as long as their certificate is in Traefik's store.

How it works: `environments.waker.WakeOnVisitMiddleware` runs first. It ignores hosts listed in `DJANGO_ALLOWED_HOSTS`. For any other host it looks up the domain. An unknown host gets 404. A sleeping environment is started once per visit burst (a 2 minute cache lock) by the `wake_environment` task. A suspended or expired project is never woken (402). Production environments never sleep, so they never need this.

While the site is waking the response is 503 with `Retry-After`, so crawlers and uptime checks do not treat the waking page as the site.
