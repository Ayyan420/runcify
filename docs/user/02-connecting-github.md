# Connecting GitHub

Runcify deploys your application directly from a GitHub repository. To keep
your code secure, Runcify uses a **GitHub App** rather than asking for a
password or a broad access token — you choose exactly which repository (or
repositories) Runcify is allowed to see, and nothing else.

## How it works

1. Click **Connect GitHub** during project setup.
2. You'll be taken to GitHub to install the Runcify app.
3. Choose **"Only select repositories"** and pick the one you're deploying.
   You can add more repositories later from your GitHub account settings.
4. Approve the installation. You're redirected back to Runcify automatically.

## What Runcify can and can't do with this access

Runcify can:
- Read your repository's code and commit history
- Detect pushes to branches you've connected to an environment
- Report deployment status back to GitHub (so you see a check mark/cross
  next to commits, once that feature is enabled)

Runcify cannot:
- See or access repositories you didn't select
- See your GitHub password (Runcify never has it — GitHub Apps don't work
  that way)
- Make changes to your repository unless a specific feature explicitly
  says it will (deploying doesn't modify your code)

## One repository, one project

Each Runcify project is connected to exactly one GitHub repository. If you
have multiple applications in separate repos, each one becomes its own
Runcify project with its own plan and billing.

## Starting from scratch (no existing repo yet)

If you don't already have a repository for what you're deploying, you don't
need to create one on GitHub yourself first. During project setup, choose
**Create a new repository** instead of **Import an existing repository**:

1. Pick a name for the new repository and choose your GitHub account (or
   organization) to create it under.
2. Runcify generates it from a starter template matching your chosen stack
   (a minimal Node.js app, or an empty Odoo custom-addons repo with the
   right folder structure already in place).
3. The new repository is created under **your** GitHub account — Runcify
   never owns or hosts your code — and connected to your project
   automatically, ready for its first deployment.

You can clone it and start committing right away, same as any other GitHub
repository.

## Removing access

You can uninstall the Runcify GitHub App at any time from your GitHub account
settings. Doing so will stop Runcify from receiving new pushes for any
projects connected to that installation — your existing environments keep
running, but won't auto-deploy until you reconnect.

Next: [Deploying a Project](03-deploying-a-project.md).
