# Secrets & Integrations

## Where secrets live

`.env.prod` on the app server, never committed to git, permissions
`600`, owned by the deploy user. Back this file up somewhere separate from
the server itself (per `dev/08-security-model.md`'s "separate backups,
keys, and recovery credentials from the application server") — if the
server is lost, you still need these values to stand up a replacement.

## Required values

```bash
# Django
DJANGO_SECRET_KEY=              # generate with: python -c "import secrets; print(secrets.token_urlsafe(50))"
DJANGO_ALLOWED_HOSTS=runcify.yourdomain.com
FIELD_ENCRYPTION_KEY=           # for the Secret model's value_encrypted -- see dev/08-security-model.md

# Database
POSTGRES_DB=runcify
POSTGRES_USER=runcify
POSTGRES_PASSWORD=              # generate, don't hand-pick

# Valkey/Redis
VALKEY_URL=redis://valkey:6379/0

# GitHub App
GITHUB_APP_ID=
GITHUB_APP_PRIVATE_KEY=         # PEM contents, or a path Django reads at boot
GITHUB_APP_WEBHOOK_SECRET=
GITHUB_APP_CLIENT_ID=
GITHUB_APP_CLIENT_SECRET=

# Stripe
STRIPE_SECRET_KEY=
STRIPE_WEBHOOK_SECRET=
STRIPE_PUBLISHABLE_KEY=         # goes to the frontend build, not actually secret

# Coolify (deployment engine adapter)
COOLIFY_API_URL=
COOLIFY_API_TOKEN=

# Object storage (backups)
BACKUP_S3_ENDPOINT=             # e.g. Backblaze B2 or Wasabi endpoint
BACKUP_S3_BUCKET=
BACKUP_S3_ACCESS_KEY=
BACKUP_S3_SECRET_KEY=

# DNS provider (Traefik's DNS-01 challenge -- set on the Traefik container, not backend)
CF_DNS_API_TOKEN=               # or your provider's equivalent env var
```

## Setting up the GitHub App

1. `github.com/settings/apps/new` (or your org's).
2. Permissions: Repository → Contents (read), Metadata (read), Deployments
   (write) if you'll use GitHub's deployment status API. Nothing broader —
   see `dev/08-security-model.md`'s "request only what's needed."
3. Webhook URL: `https://runcify.yourdomain.com/api/webhooks/github/`.
4. Subscribe to the `push` event.
5. Set "Where can this GitHub App be installed?" to allow installation on
   any account (so customers can install it on their own repos) unless
   you're deliberately restricting to specific orgs during a private pilot.
6. Generate a private key, store its PEM contents as `GITHUB_APP_PRIVATE_KEY`.
7. Note the App ID, Client ID, Client Secret, and the webhook secret you set.

## Setting up Stripe

1. Create products/prices matching your Plan catalog (one Stripe Price per
   Plan × billing_period combination) — keep `Plan.id` and the Stripe Price
   ID linked in your Plan table so checkout sessions reference the right one.
2. Webhook endpoint: `https://runcify.yourdomain.com/api/webhooks/stripe/`,
   subscribed at minimum to `checkout.session.completed`, `invoice.paid`,
   `invoice.payment_failed`, `customer.subscription.deleted`.
3. Copy the webhook signing secret into `STRIPE_WEBHOOK_SECRET`.
4. Test the whole flow in Stripe test mode before switching to live keys —
   use `stripe listen` locally per `dev/02-local-dev-setup.md`, and in
   staging, use Stripe's test-mode webhook forwarding against your real
   staging URL before ever touching live keys.

## Setting up object storage

Backblaze B2 or Wasabi both speak the S3 API — create a bucket, generate an
access key scoped only to that bucket, plug the endpoint/keys into the
`BACKUP_S3_*` values above. Confirm from the server:

```bash
aws s3 ls s3://<bucket> --endpoint-url <BACKUP_S3_ENDPOINT>
```

## Rotation

Per `dev/10-operations-runbook.md`: rotate the GitHub webhook secret and
Stripe keys on a reasonable cadence, and immediately on suspected exposure.
Rotating means updating `.env.prod`, restarting affected services, and
updating the corresponding webhook secret on GitHub's/Stripe's side to match.

Next: `install/08-first-deployment-smoke-test.md`.


## Sign in with GitHub (optional)

The same GitHub App that deploys code can sign customers in. In the App's settings:

1. Add the callback URL `https://<your console domain>/auth/github/callback`.
2. Under "Account permissions" set **Email addresses** to read-only (Runcify only trusts a verified primary email).
3. Make sure `GITHUB_APP_CLIENT_ID` and `GITHUB_APP_CLIENT_SECRET` are set.

The "Continue with GitHub" button appears on the login page by itself once both are set. A customer
who turned on two-factor still has to enter their authenticator code after GitHub or Google sign-in.
