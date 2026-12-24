# Operations runbook

## Every week

- Admin, Job heartbeats: every background job is "On time".
- Staff console, Overview: the System health list is empty.
- Staff console, Servers: enough free disk and memory.
- A backup of the platform itself exists and is stored on another machine.

`docker compose -f docker-compose.prod.yml exec celery-worker python manage.py doctor` checks the same from the command line.

Keep these outside the server: `backend/.env` (above all `FIELD_ENCRYPTION_KEY`, without it no backup can be read) and the `runcify_server_keys` volume (the SSH key to servers the platform made).

## Once a month: try a restore

Restore a production backup of a project into its staging environment and look at the app. Copies in other storages are read back every week by themselves, but only a restore proves that the app works with the data.

## A customer's app is down

1. Open the project in the staff console and look at the last deployment. A failed one did not replace the running version.
2. Read the app's logs. `OOMKilled` or a restart loop on a small plan means it needs more memory.
3. No answer but the app runs: look at Domains (DNS and certificate) and at Traefik's log.
4. Redeploy, or go back to an earlier version.

## A server is full

Images and build cache are cleaned every night, volumes never. Press **Clean** on the server to do it now. Then look at the largest projects and at the backups. **Drain** the server so that no new project is placed on it.

## Adding a server

From the admin at a cloud provider, or your own over SSH: [cloud servers](22-cloud-provisioning.md). Existing projects stay where they are. The Owner moves a project to another region under Settings.

## Updating

`./update.sh` backs up the platform's database, installs the new version and puts the old one back if it does not start. Read the [changelog](../../CHANGELOG.md) first.

## A key was exposed

Make a new one at the service, put it in `backend/.env` or the admin, run `./install.sh` again, and remove the old key at the service. A new `SECRET_KEY` signs everyone out. Do not simply replace `FIELD_ENCRYPTION_KEY`: what was encrypted with the old one can then no longer be read.
