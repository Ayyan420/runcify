# Environments and Branches

## Production and staging

Every project has two environments:

| Environment | Connected to | Purpose |
|---|---|---|
| Production | Your main branch | Your live application |
| Staging | A branch you choose | Test changes before they go live |

Each environment is completely separate — its own running application, its
own data, its own web address. Nothing you do in staging affects
production, and vice versa.

## Deploying a change

Push a commit to the branch connected to an environment, and Runcify deploys
it automatically:

1. Runcify receives the push and builds your application
2. Your changes are tested and deployed to that environment
3. The environment updates — for a Node.js app, this happens with no
   downtime; for Odoo, there may be a brief maintenance window while
   database updates apply, shown in the dashboard

You can watch this happen live from your project's dashboard.

## Manually redeploying

If you need to redeploy the current code without pushing a new commit
(for example, after changing a setting), use the **Redeploy** button on
the environment page.

## One deployment at a time

If you push two commits close together, Runcify finishes the first deployment
before starting the second — your environment is never left in a
half-updated state from overlapping deploys.

## What happens if a deployment fails

If something goes wrong during a deploy (a broken build, a failing health
check), Runcify leaves your **previous working version running**. Your site
stays up on the last successful deployment while you fix the issue and
push again. Check the deployment logs to see what failed.

Next: [Logs and Monitoring](05-logs-and-monitoring.md).
