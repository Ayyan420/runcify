# Environments and branches

| Environment | Branch | Data |
|---|---|---|
| Production | Your main branch | Your real data |
| Staging | A branch you choose | Its own, filled from a copy of production when you ask for it |
| Development | Any branch, one environment each | Starts empty |

They are separate: an app, a database, variables and an address each.

## Staging is safe to try things on

A staging or development environment cannot send e-mail, so a copy of your data never writes to your real customers. On Odoo, scheduled jobs are off too. If you want to test real e-mail, switch on **Let it send real e-mail** on the Overview tab. The copied data itself is not made anonymous: it holds the real names and addresses.

**Copy data** (Settings) fills an environment from another one. A safety backup is made first.

## Sleeping

A staging or development environment that nobody visits goes to sleep after some hours. Open its address or press **Wake** to start it. Tick **Never put to sleep** on the Overview tab to keep it running.

## Working with branches

- Point a staging or development environment at another branch on the Overview tab.
- Drag a development environment onto staging, or staging onto production, to merge its branch. Merging into production needs the Owner, a Manager or an Admin.
- The Owner can limit who may change staging (Team tab, Staging access).

## When a deploy fails

The version that was running stays live. The log on the Deployments tab shows what went wrong. If you push twice quickly, deploys run one after the other and only the newest is built.

Next: [Logs and monitoring](05-logs-and-monitoring.md).
