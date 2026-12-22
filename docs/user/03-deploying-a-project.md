# Deploying a Project

## 1. Choose your stack

Runcify currently supports:

- **Odoo** (Community or Enterprise; Enterprise needs your own Odoo subscription) — one supported version at launch; more versions are
  coming
- **Node.js**

More frameworks (React, Django, FastAPI, Flask, and generic Docker
projects) are on the roadmap — this guide covers what's available today.

## 2. Choose your plan

Every plan defines:

- CPU and RAM for your production environment
- CPU and RAM for your staging environment
- Storage allocation
- How many staging environments are included (one, at launch)
- Backup retention

Odoo projects need more resources than a small Node.js app — Runcify will
only let you select plans that meet the minimum requirements for your
chosen stack, so you can't accidentally under-provision a production Odoo
instance.

## 3. Choose your billing period and start

- **Monthly** or **annual** billing (annual is discounted)
- Or start a **30-day free trial** — no card required

If you start on a trial, you'll see the exact date it ends before you
confirm. You can add payment at any time during the trial to convert
seamlessly to a paid subscription — nothing is interrupted.

## 4. Runcify provisions your project

Once you confirm, Runcify automatically creates:

- A **production** environment, connected to your repository's main branch
- A **staging** environment, connected to a branch you choose (or Runcify will
  ask you to create one if it doesn't exist yet)

Your first deployment starts immediately — you'll see live build and
deploy progress in the dashboard.

## 5. Your project is live

Once the deployment succeeds, both environments are reachable at their own
web addresses, e.g.:

```
your-project-production.apps.yourdomain.com
your-project-staging.apps.yourdomain.com
```

SSL is already active — no setup needed. (Connecting your own custom
domain is coming soon.)

Next: [Environments and Branches](04-environments-and-branches.md).
