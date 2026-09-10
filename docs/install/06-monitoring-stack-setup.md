# Monitoring Stack Setup

Brings up the pieces referenced in `dev/09-monitoring-logging.md`:
Prometheus, Grafana, Loki, and Grafana Alloy.

## docker-compose addition

```yaml
services:
  prometheus:
    image: prom/prometheus:latest
    volumes:
      - ./prometheus.yml:/etc/prometheus/prometheus.yml
      - prometheus-data:/prometheus
    networks: [runcify-internal]

  cadvisor:
    image: gcr.io/cadvisor/cadvisor:latest
    volumes:
      - /:/rootfs:ro
      - /var/run:/var/run:ro
      - /sys:/sys:ro
      - /var/lib/docker/:/var/lib/docker:ro
    networks: [runcify-internal]

  grafana:
    image: grafana/grafana:latest
    volumes: [grafana-data:/var/lib/grafana]
    networks: [runcify-internal, traefik-public]
    labels:
      - "traefik.enable=true"
      - "traefik.http.routers.grafana.rule=Host(`grafana-internal.yourdomain.com`)"
      - "traefik.http.routers.grafana.tls.certresolver=letsencrypt"
      - "traefik.http.routers.grafana.middlewares=staff-ip-allowlist@file"

  loki:
    image: grafana/loki:latest
    volumes: [loki-data:/loki]
    networks: [runcify-internal]

  alloy:
    image: grafana/alloy:latest
    volumes:
      - /var/run/docker.sock:/var/run/docker.sock:ro   # read-only, log collection only
      - ./alloy-config.river:/etc/alloy/config.river
    networks: [runcify-internal]
```

## Critical: Grafana is staff-only

Note the `staff-ip-allowlist` Traefik middleware on the `grafana` service
above — Grafana must never be reachable by customers, per the boundary
established in `dev/09-monitoring-logging.md` ("customers never get a
Grafana login"). Restrict it to your IP/VPN, or don't expose it via Traefik
at all and access it only over an SSH tunnel.

## prometheus.yml (scrape config)

```yaml
scrape_configs:
  - job_name: node
    static_configs:
      - targets: ["localhost:9100"]     # node_exporter from install/02
  - job_name: cadvisor
    static_configs:
      - targets: ["cadvisor:8080"]
```

## Alloy config

Point Alloy's Docker log collection at all containers, tagging by the
labels set in `dev/09-monitoring-logging.md` (`project_id`,
`environment_id`, `environment_kind`, `stack`) so Loki queries can filter
by them later. Consult Alloy's current Docker log collection docs for the
exact `river` config syntax — this changes between versions, don't
hardcode a config here that could drift from what Alloy actually expects.

## Verify

```bash
curl http://localhost:9090/-/healthy      # Prometheus
curl http://localhost:3100/ready          # Loki
```

Log into Grafana, add Prometheus and Loki as data sources, confirm you can
see host metrics and at least one container's logs.

## Set up the MVP staff alerts

Per `dev/09-monitoring-logging.md`: disk >85%, crash-looping containers,
stuck deployments. Configure these in Prometheus Alertmanager, routed to
your own email/Slack — this is a small config, don't over-build the
alerting rule set before you have real traffic to tune it against.

Next: `install/07-secrets-and-integrations.md`.
