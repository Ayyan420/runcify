# Browser shell (the Shell tab)

The Shell tab opens a terminal in the browser. Each session runs as a non-root user in a sandbox container for that environment, and every session is written to the audit log.

It needs one extra process, the terminal gateway (`manage.py runtermd`). Without it the tab says it could not reach the gateway.

## Production (docker-compose.prod.yml)

Already set up. The compose file has a `termd` service, a proxy route for `https://<DOMAIN>/ws/term/`, and sets `TERM_GATEWAY_PUBLIC_URL=wss://<DOMAIN>/ws/term/` for the API. Run `docker compose up -d` and open the Shell tab.

Things to know:
- The gateway starts sandbox containers through the host's Docker, so like the worker it gets the Docker socket. Anyone reaching it still needs a one-time ticket that the API issues only to a signed-in user allowed to open a shell on that environment (owners and admins, or developers on non-production environments).
- The first session on a fresh server builds the sandbox image, which can take a minute. The tab shows a waiting message meanwhile.
- If you run your own proxy, route a path (for example `/ws/term/`) to port 2223 of the `termd` container, allow WebSocket upgrades, and set `TERM_GATEWAY_PUBLIC_URL` to the matching `wss://` address.

## Local development

```
cd backend
python manage.py runtermd        # listens on 127.0.0.1:2223
```
Leave `TERM_GATEWAY_PUBLIC_URL` empty. The browser connects to `ws://127.0.0.1:2223/` directly.

## Settings

| Setting | Meaning |
|---|---|
| `TERM_GATEWAY_PUBLIC_URL` | The `wss://` address browsers use. Empty means `ws://TERM_GATEWAY_HOST:TERM_GATEWAY_PORT/`, which only works on the same machine. |
| `TERM_GATEWAY_HOST` / `TERM_GATEWAY_PORT` | Where `runtermd` listens (default `127.0.0.1:2223`; the compose file passes `--host 0.0.0.0`). |

For key-based `ssh` access instead of the browser, see `docs/dev/19-restricted-shell.md`.
