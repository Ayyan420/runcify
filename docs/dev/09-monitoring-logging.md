# Monitoring and logs

The basics work without extra software. Prometheus and its companions add detail about the servers.

## Built in

| What | How | Kept |
|---|---|---|
| CPU and memory of each app | Read from Docker every minute (`environments/monitoring.py`) | 14 days |
| Requests and slow addresses | From Traefik's access log, every minute. See [access log](23-access-log.md) | Per minute and per hour |
| Uptime | A request to each public address every 5 minutes | 14 days |
| Alert rules of customers | Checked with the samples | |
| Load of each server | Every 5 minutes. Staff get an e-mail when CPU, memory or disk stays high ("Server alert percent") | |
| Build logs | Live, with passwords and keys hidden | 1 day |
| App logs | Read from the container | Docker's own limit per container |
| Background jobs | Admin, Job heartbeats, shows when each last ran | |

## With the monitoring stack

`docker-compose.monitoring.yml` starts Prometheus, node_exporter, cAdvisor and Alertmanager. The rules are in `monitoring/alert_rules.yml`: a target that is down, less than 10% and 3% free disk, and a container close to its memory limit. Setup: [monitoring stack](../install/06-monitoring-stack-setup.md).

## Who sees what

A customer never talks to Docker or Prometheus. The API checks that the environment is theirs, asks for exactly that environment, and returns the answer. Customers have no login to the monitoring tools.

Apps can print anything, including secrets. Treat app logs like production data.
