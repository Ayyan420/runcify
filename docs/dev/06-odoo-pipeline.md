# Odoo

Your customer's repository holds only their modules. Odoo itself comes from the official image `odoo:<version>.0`. The versions on offer are set in the admin (Stacks). Enterprise adds the private modules during the build, see [Odoo Enterprise](27-odoo-enterprise.md).

On the first deploy the platform commits a small `Dockerfile` and `runcify-entrypoint.sh` to the repository, so everyone can see how the app is built. An own Dockerfile is left alone.

## A deploy, step by step

`environments/odoo_tasks.py`:

1. Take the environment's lock. A newer push cancels this one.
2. Back up database and files, if this environment ever ran. If the backup fails, the deploy stops here.
3. Build the image and start the new version.
4. Show the maintenance page.
5. Update only the modules that changed (never `-u all`).
6. Check that Odoo answers.
7. Remove the maintenance page.

When a step fails, the deployment is marked failed, the customer is told, and the last version that worked is put back.

## Copying production to staging

The copy is neutralised with Odoo's own `odoo neutralize` before staging sees it: outgoing mail servers, payments and scheduled jobs are off. If that fails, staging is stopped rather than left running with live settings. The data is not made anonymous. See [staging refresh](20-staging-refresh.md).

## Database

Each environment has a PostgreSQL container and volume of its own. A restore can therefore never touch another customer.

## Not included

Moving a database from one major version of Odoo to the next. A database of another version or edition is refused at import. Use Odoo's upgrade service or OpenUpgrade, then import the result.
