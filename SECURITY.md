# Security policy

## Reporting a vulnerability

Please do not file a public issue. Report it privately through GitHub's
"Report a vulnerability" (Security tab of this repository). Include what you
found, how to reproduce it, and what it affects. You will get an answer within
7 days, and we will tell you when a fix is released.

## Running Runcify safely

- Set `DJANGO_SECRET_KEY` and `FIELD_ENCRYPTION_KEY` to your own values. With
  `DEBUG` off, Runcify refuses to start on the public development defaults.
- The worker that deploys customer apps needs the Docker socket, which is
  root-equivalent on that host. Dedicate the host to customer workloads and
  never mount the socket into the web API.
- Keep your GitHub App private key, Stripe keys and SMTP password out of git.
  `.gitignore` already excludes `.env` and `*.pem`.
- Back up `FIELD_ENCRYPTION_KEY` and `BACKUP_ENCRYPTION_KEY`; without them
  stored secrets and encrypted backups cannot be read.
