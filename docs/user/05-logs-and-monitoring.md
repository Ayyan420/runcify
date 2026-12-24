# Logs and monitoring

- **Deployments**: the build log of each deploy, live while it runs. Passwords and keys are hidden in it.
- **Logs**: what your app prints. Choose a period, or show only warnings and errors.
- **Monitor**: CPU, memory, disk and requests over time, the slowest addresses of your app, and uptime checks every five minutes. History is kept for 14 days.
- **Shell**: a terminal in the running app, in the browser or over SSH. For SSH, add your public key under Settings and use the command on the tab.

## Alerts

Set your own rules on the Monitor tab, for example CPU above 90% for 10 minutes, disk use or slow answers. You are told when it starts and when it is over.

Without any rule you already hear about failed deploys and backups, a certificate that is running out, storage that is nearly full, and payments. Messages appear under the bell. Choose under Settings which ones are also e-mailed. On the Team tab you can add a Slack, Discord or JSON address that gets them too.

Next: [Domains and HTTPS](06-domains-and-ssl.md).
