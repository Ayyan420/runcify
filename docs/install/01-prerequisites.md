# Prerequisites

## What you need

| Item | Notes |
|---|---|
| A Linux server with a public IP | Ubuntu 24.04 or Debian 12 are good choices. Any provider |
| Docker with the Compose and Buildx plugins | [Docker's own install guide](https://docs.docker.com/engine/install/) installs all three |
| A name for the console | For example `console.example.com`, with an A record pointing at the server |
| Ports 80 and 443 open | Certificates are issued through port 80 |
| A GitHub account | To register the GitHub App that lets customers connect repositories. Free |

Optional:

| Item | What it gives |
|---|---|
| `*.apps.example.com` DNS record to the same server | Customer apps under your own domain. Without it they get addresses made from the server's IP, through sslip.io |
| An SMTP mailbox or Google/Microsoft mail account | Sign-up codes, invitations and alerts by e-mail. **Needed before you let customers in** |
| S3 storage (Backblaze B2, Wasabi, AWS...) or Google Drive | Backups that survive losing the server |
| Stripe account | Card payments. Bank transfer works without it |

You do not need a DNS provider with an API: each name gets its own free certificate.

## How big

| Use | CPU | Memory | Disk |
|---|---|---|---|
| Trying it out, a few small apps | 2 | 4 GB | 40 GB |
| A handful of customers | 4 to 8 | 16 GB | 160 GB |
| Several Odoo projects | 8 to 16 | 32 GB or more | 200 GB or more, NVMe |

The platform itself takes about 1.5 GB of memory. An Odoo project with a staging wants 2 to 4 GB. You can add more servers later.

Next: [install the app](05-runcify-app-deployment.md). To set up the server with Ansible first, see [02](02-server-provisioning-ansible.md).
