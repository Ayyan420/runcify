# Request rate and slow routes

The Monitor tab shows requests per minute, average response time, the 5xx rate and the slowest routes. For the Docker engine these come from Traefik's access log.

1. Start Traefik with `--accesslog=true --accesslog.format=json --accesslog.filepath=/logs/access.log` and mount `/logs` on a volume.
2. Mount the same volume read-only into the worker and set `TRAEFIK_ACCESS_LOG=/logs/access.log`.
3. Celery beat runs `environments.accesslog.ingest_access_log` every minute.

How it works: the reader remembers its byte offset (`LogCursor`), reads only whole new lines, starts over if the file is rotated, and maps `RequestHost` to an environment through its domains. It keeps one row per environment per minute (`RequestStat`) and one row per route per hour (`RouteStat`). Ids in paths are folded to `:id`, query strings are dropped, and each environment keeps at most 200 distinct paths an hour (the rest count as `(other)`). Rows older than 14 days are deleted. Without the setting nothing runs and the numbers stay at 0.
