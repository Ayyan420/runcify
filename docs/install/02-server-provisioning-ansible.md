# Server Provisioning with Ansible

> Optional. `./install.sh` only needs a server with Docker. This page is a plan for people who set up servers with Ansible: the playbook itself
> is not part of this repository.

Goal: a fresh server becomes a hardened, Docker-ready host, entirely via a
playbook you can re-run against any new server later — never manual
SSH-and-configure.

## Inventory

```ini
# inventory/production.ini
[app_servers]
app-01 ansible_host=<server-ip> ansible_user=root
```

## Playbook structure

```
ansible/
  inventory/production.ini
  playbook.yml
  roles/
    base/          # users, SSH hardening, unattended-upgrades, timezone
    firewall/       # ufw: allow 22 (restricted), 80, 443 only
    docker/         # install Docker Engine (Moby), docker compose plugin
    node_exporter/  # host metrics for Prometheus
    fail2ban/       # basic brute-force protection on SSH
```

## What each role does

**base**: creates a non-root deploy user with sudo, disables root SSH login
after the deploy user is confirmed working, sets up automatic security
updates.

**firewall**: `ufw` (or your provider's equivalent) allowing only 22 (ideally
restricted to your IP or a bastion), 80, 443. Nothing else public — the
Docker socket, Postgres, Valkey, Grafana, etc. must never
be reachable from the public internet directly.

**docker**: installs Docker Engine from the official repository (not the
distro's often-outdated package), installs the compose plugin, adds the
deploy user to the `docker` group.

**node_exporter**: runs Prometheus's `node_exporter` as a systemd service so
host-level CPU/RAM/disk/network metrics are scrapeable — this is a
prerequisite for `install/06-monitoring-stack-setup.md`.

**fail2ban**: baseline protection against SSH brute-forcing, since 22 is
still reachable at all in most setups.

## Run it

```bash
cd ansible
ansible-playbook -i inventory/production.ini playbook.yml
```

## Verify before moving on

```bash
ssh deploy@<server-ip> docker ps          # Docker works, deploy user has access
ssh deploy@<server-ip> sudo ufw status    # only 22/80/443 open
curl http://<server-ip>:9100/metrics      # node_exporter responding (from your machine, then lock this down further once Prometheus is scraping it internally)
```

## Repeatability is the point

The value of this step isn't the specific roles above — it's that
`dev/10-operations-runbook.md`'s "onboarding a second server" procedure
is just "run this same playbook against a new IP." If you provision server
#1 by hand and write the playbook later from memory, you will get it wrong
in a way you won't notice until server #2 behaves differently. Write the
playbook first, use it for server #1 too.

Next: [install the app](05-runcify-app-deployment.md).
