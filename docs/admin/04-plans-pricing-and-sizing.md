# Plans, pricing and sizing

A **Plan** is what a customer buys for one project: production size, staging size, storage, backups and extras.

## Sizing rules

- **Production** has its own CPU, RAM and storage.
- **Each included staging** has its own CPU and RAM. Type exact amounts, or a **percent of production** (percent wins when filled, rounded down to a clean step: 64 MB of RAM, 0.05 of a core).
- **Platform minimums** (Platform configuration, Sizing rules) are a floor: a staging under the minimum cannot start the app, so a plan that breaks the minimum is refused when saved, with a sentence saying which number to change. A staging can never be bigger than production.
- Extra stagings a customer buys get the same size as an included one and are paid for.

## Other plan switches
- **Stack**: one stack, or "Any stack".
- **Allow trial**: untick for plans that must be paid first (for example a dedicated server).
- **Development instances allowed**: when off, development branches are listed only, not built.
- **Staging sleep hours**: idle staging environments sleep after this many hours on this plan. Empty uses the platform value, 0 never sleeps. Production never sleeps.
- **Featured** and **Features text**: highlight a plan on the pricing table and write its bullet points (one per line). Empty features text writes the list from the plan's numbers.
- **Regions**: where the plan can be bought. Empty means everywhere.
- **Max extra RAM / storage / staging**: how far a customer can dial add-ons up. 0 means not offered.
- **Requires dedicated server**: each project on the plan gets its own server. You add it by hand, or it is [bought automatically](../dev/22-cloud-provisioning.md#servers-that-are-bought-automatically) after the payment.

## Prices

A plan's price is computed from **Pricing rules**: price per CPU core, GB of RAM, GB of storage, Odoo worker and extra staging, for production and staging together. A rule for a specific stack wins over the "any stack" rule. After changing rules, select plans and run **Recalculate price**. You can overwrite a price by hand for a deliberate one-off.

Not built: a different price per region.


## Backup retention

Plans set how many scheduled backups are kept (`backup_retention_daily`, `backup_retention_weekly`). Admin, Platform settings, "Shared-server capacity" adds the rest:

- Days a manual backup is kept (default 30) and days a safety backup is kept (default 7). Safety backups are the ones taken before a migration, restore or import.
- Scheduled backups follow the plan's own daily and weekly counts; the age rules below never touch them.
- A switch to stop deleting anything. Storage then grows until someone deletes by hand.

The pruning runs with the hourly backup job and writes a `backup.expired` line to the audit log for each backup it removes.
