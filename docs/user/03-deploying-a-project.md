# Deploying a project

## Choose a stack

| Stack | For |
|---|---|
| Odoo | Your own modules on Odoo Community or Enterprise. Enterprise needs your own Odoo subscription |
| Node.js | Next.js, NestJS, React, Vue, Angular, Nuxt, SvelteKit, Express and other npm apps |
| Django, Flask, FastAPI | Python apps with a `requirements.txt` or `pyproject.toml` |
| Dockerfile | Anything else: your own Dockerfile is built as it is |

The version list shows what is offered now. For Node.js a preset fills in the install, build and start commands, and you can change them.

## Choose a database

PostgreSQL, MySQL, MariaDB, MongoDB, Redis or none, depending on the stack. Your app gets the address in `DATABASE_URL`. Each environment has a database of its own.

## Choose a plan

A plan sets the memory, CPU and storage, how many staging environments are included, and how often backups run. You can move to another plan later, or add memory, storage or a staging environment to the one you have.

- **Plan with a free trial**: the project starts at once. The page shows for how many days.
- **Plan without a trial**: the project starts by itself when the first payment has arrived.
- **Plan with its own server**: no other customer is on that server. If a new one has to be prepared, the project page says so and the project starts when it is ready.

## Every deploy

1. Push to the branch of an environment, or press **Redeploy**.
2. The new version is built and started next to the old one.
3. Visitors go to the new one only after it answers. If it does not, the old one stays.

Set your environment variables under **Settings**. They apply from the next deploy or restart. The value of a secret is not shown again after you save it.

Files your app writes are kept only in `/data`. Anything written elsewhere is gone at the next deploy.

**Deployments** lists every version. **Deploy a commit** builds a chosen commit, and **Go back to this** makes an earlier version live again. Your database is not changed by going back.

Next: [Environments and branches](04-environments-and-branches.md).
