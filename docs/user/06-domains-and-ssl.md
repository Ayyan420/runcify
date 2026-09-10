# Domains and SSL

## Your default address

Every environment gets a web address automatically when it's first
deployed, in the form:

```
<your-project>-production.apps.yourdomain.com
<your-project>-staging.apps.yourdomain.com
```

This is live immediately — no configuration needed.

## SSL is automatic

Every environment is served over HTTPS with a valid, automatically-renewed
certificate. You don't need to do anything to enable or maintain this —
there's never a "certificate expired" moment to worry about.

## Custom domains

Connecting your own domain (e.g. `app.yourcompany.com` instead of the
default Runcify address) is coming soon. When available, it will work by
adding a DNS record pointing at Runcify, which will verify ownership and issue
a certificate for it automatically — you won't need to manage certificates
yourself.

Next: [Backups and Restore](07-backups-and-restore.md).
