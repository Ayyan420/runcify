# Secrets and integrations

Do these after `./install.sh`. Only GitHub and e-mail are needed before customers can use the platform.

## Where settings live

- `backend/.env`: made by the installer, with fresh keys. Not in git. **Keep a copy away from the server**: without `FIELD_ENCRYPTION_KEY` stored secrets and backups cannot be read again. Every value is explained in the [configuration reference](../admin/02-configuration-reference.md).
- The admin panel (`https://<console>/admin/`): e-mail, backup storage, payments, branding. Stored encrypted.

After changing `backend/.env`:

```bash
docker compose -f docker-compose.prod.yml up -d
docker compose -f docker-compose.prod.yml exec celery-worker python manage.py doctor   # what is still missing
```

## GitHub App (needed to deploy)

Open [github.com/settings/apps/new](https://github.com/settings/apps/new), or the same page of your organisation, and fill in, with your own console address:

| Field | Value |
|---|---|
| GitHub App name | Any free name. The last part of its address (`github.com/apps/<this>`) is `GITHUB_APP_SLUG` |
| Homepage URL | `https://console.example.com` |
| Callback URL (add both) | `https://console.example.com/projects/new` and `https://console.example.com/auth/github/callback` |
| Setup URL | `https://console.example.com/projects/new`, and tick **Redirect on update** |
| Request user authorization (OAuth) during installation | Leave it **off**: the console asks for it itself, right after the installation |
| Webhook URL | `https://console.example.com/api/webhooks/github/` |
| Webhook secret | The output of `openssl rand -hex 32` |
| Where can it be installed | **Any account**, or your customers cannot use it |

Permissions:

| Permission | Level | Used for |
|---|---|---|
| Repository: Contents | Read and write | Building, creating branches, merging, adding the Odoo Dockerfile |
| Repository: Pull requests | Read and write | Rebase from one environment to another |
| Repository: Administration | Read and write | Giving team members access to the repository. Leave it out if you do not want that |
| Repository: Workflows | Read and write | Merging branches that change GitHub Actions files. Optional |
| Repository: Metadata | Read | Always on |
| Account: Email addresses | Read | "Continue with GitHub" on the sign-in page |

Subscribe to these events: **Push**, **Create**, **Delete**.

Create it, generate a **client secret** and a **private key** (a `.pem` file) on its page, and put the values in `backend/.env`:

```bash
GITHUB_APP_ID=123456
GITHUB_APP_SLUG=my-cloud
GITHUB_APP_CLIENT_ID=Iv23...
GITHUB_APP_CLIENT_SECRET=...
GITHUB_APP_WEBHOOK_SECRET=...
GITHUB_APP_PRIVATE_KEY=...   # the whole key on one line, see below
```

The private key must be one line, with `\n` where the lines break. This prints it that way:

```bash
awk 'NF {printf "%s\\n", $0}' my-app.private-key.pem
```

"Continue with GitHub" appears on the sign-in page by itself once the client id and secret are set.

Who may use what: after installing the App, a customer signs in at GitHub once more, and GitHub tells the console which installations and repositories are theirs. An installation id from the browser is never believed. In a company account a customer sees only the repositories they can open themselves. When their access at GitHub changes, **Refresh from GitHub** on the create page updates it.

## E-mail (needed for customers)

Admin panel, **Email configuration**: any SMTP server, Gmail, Outlook, Amazon SES or Azure, or Google and Microsoft with OAuth. Then press **Send a test email to me** in the staff console, System setup. Until this works nobody receives sign-up codes, invitations or alerts.

As the person running the server you can always get a staff sign-in code without e-mail:

```bash
docker compose -f docker-compose.prod.yml exec backend python manage.py staff_code you@example.com
```

## Backup storage (strongly advised)

New installs keep backups in a folder on the same server, so a lost server loses them too. In the admin panel:

1. **Integration credentials**: add one row per key, all with service `S3-compatible storage`: `bucket`, `access_key_id`, `secret_access_key`, and for anything but AWS `endpoint_url` (and `region` if your provider has one).
2. **Platform configuration**, Backups: set the backup target to S3. Set the copy target too, if you want every backup in two places.
3. Open a project and press **Create backup**.

Google Drive works the same way with `client_id`, `client_secret` and `refresh_token`. Backups are encrypted before they leave the server.

## Card payments with Stripe (optional)

1. In Stripe, make a product with a monthly and a yearly price for each plan you sell.
2. Admin panel, **Plans**: paste each price id (`price_...`) into the plan.
3. In Stripe, add a webhook to `https://console.example.com/api/webhooks/stripe/` with `checkout.session.completed`, `invoice.paid`, `invoice.payment_failed` and `customer.subscription.deleted`.
4. In `backend/.env`: `STRIPE_SECRET_KEY` and `STRIPE_WEBHOOK_SECRET`.

Use test keys first, and pay once with Stripe's test card. Without Stripe, set up bank transfer in the admin panel: customers upload a receipt and you approve it. Invoices you write yourself can be paid by card too, with no extra set-up in Stripe.

## Google sign-in (optional)

Make an OAuth client (type: web application) in the Google Cloud console with `https://console.example.com` as an authorised origin. Put `GOOGLE_OAUTH_CLIENT_ID` and `GOOGLE_OAUTH_CLIENT_SECRET` in `backend/.env` and switch it on in Brand configuration.

## Changing a secret

Change it at the provider and here, then run the `up -d` command above. Never change `FIELD_ENCRYPTION_KEY`: everything encrypted with the old one becomes unreadable.

Next: [first deployment smoke test](08-first-deployment-smoke-test.md).
