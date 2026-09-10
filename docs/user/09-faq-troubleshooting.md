# FAQ & Troubleshooting

**My deployment failed — is my site down?**
No. Runcify never replaces a working environment with a failed deployment.
Your previous version stays live while you fix the issue and push again.
Check the deployment log for the specific error.

**I pushed a change but nothing happened.**
Check that the branch you pushed matches the branch connected to that
environment (project settings show the mapping). Also confirm the Runcify
GitHub App is still installed on the repository — if it was uninstalled,
pushes won't trigger a deploy until it's reconnected.

**Can I connect the same GitHub repository to two projects?**
Not currently — each project maps to one repository.

**Can staging affect production data?**
No. They're fully separate environments with separate data. Nothing you do
on staging touches production.

**What happens to my code if my trial expires?**
Nothing — your GitHub repository is yours and is never deleted or touched
by Runcify, regardless of what happens to your Runcify environments. See
[Billing and Trial](08-billing-and-trial.md).

**Can I get shell/terminal access to my environment?**
Yes. Add an SSH public key under Settings, then use the `ssh` command shown
on the environment's Shell tab to get a real, full interactive shell —
non-root, no `sudo`, every session logged. Owners and admins get shell
access to any environment; developers get it on staging/development only,
never production; testers don't get shell access. See
[Restricted Shell](../dev/19-restricted-shell.md) for how it's isolated.

**Can I add teammates to my project?**
Yes — invite by email from a project's Team tab, with a role (Admin,
Developer, Tester, or Billing viewer). Invited teammates only ever see the
project they were invited to.

**Do you guarantee 100% uptime?**
No — no hosting provider honestly can, and we won't claim otherwise. What
we do provide: automatic HTTPS, zero-downtime deploys (a failed deployment
never takes down your working site), and active monitoring. As the
platform matures we'll publish a real uptime track record rather than an
unverifiable promise.

**Will my project be fast?**
The platform itself adds negligible overhead. Actual speed also depends on
your application's own code and the plan size you've chosen — an
undersized plan will feel slow regardless of hosting. If you're deploying a
static/React site and want the fastest possible global load times, ask
about CDN support for your plan.

**Will my site be SEO-friendly?**
We provide the infrastructure conditions that support good SEO — HTTPS,
reliable uptime during deploys, and (once available) custom domain support
so your site isn't sharing a subdomain's ranking signals with other
customers. The actual on-page SEO — content, meta tags, structured data —
comes from your application, the same as with any hosting provider.

**Something looks wrong and none of this explains it.**
Contact support with your project name and, if relevant, the deployment ID
from the failed deployment's page — that ID lets support trace exactly
what happened.
