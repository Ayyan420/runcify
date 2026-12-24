# Domains and HTTPS

## The free address

Every environment gets an address made from the project name, for example `my-shop.apps.example.com` and `my-shop-staging.apps.example.com`. You can change the first part on the Domains tab.

## Your own domain

1. Open **Domains** and add your domain, for example `www.example.com`.
2. Create the record that is shown, at the company where you bought the domain: a CNAME for a sub-domain, an A record for the domain itself.
3. Press **Verify DNS**. A new record can take up to a day to be visible everywhere, but is usually there within the hour.

When the record is right, the domain is connected and a free HTTPS certificate is made. You can use a different domain for each environment.

## Certificates

Free certificates renew by themselves. You can also upload your own; renewing that one is up to you, and you get a reminder 14, 7, 3 and 1 day before it ends. The tab shows until when each certificate is valid.

If a certificate does not arrive, check that the record points here, and that the domain has no CAA record that forbids Let's Encrypt.

Next: [Backups and restore](07-backups-and-restore.md).
