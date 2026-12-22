# Odoo Enterprise

Odoo publishes no Enterprise image. Runcify adds the Enterprise addons to the app image when a project built as Odoo Enterprise is deployed.

Operator: Admin, Infrastructure, Odoo Enterprise source. Pick where the addons come from:
- Our repository: a PRIVATE git repo with one branch per Odoo version (`17.0`, `18.0`, ...) and the modules (with `web_enterprise`) directly at the root. Give a read-only token. Ask Odoo whether you may host Enterprise for customers from your own copy.
- The customer's own repository: you hold no Enterprise code; each project sets its own repo and token.
- Both: the project's own repository when set, otherwise yours.
"Test the connection" checks every Odoo version.

Customer: choose Enterprise when creating an Odoo project and confirm the subscription. Own repository, branch and token can be changed in the project settings. The token is stored encrypted, never shown again, and sent only in one HTTP header of the git fetch at build time; it is not in the image or in logs.

Build: the customer's own Dockerfile image is built as before, then a small second layer copies the addons to `/mnt/enterprise-addons` and puts them first in the addons path (`ODOO_ENTERPRISE_PATH` for the Runcify entrypoint, and `addons_path` in `/etc/odoo/odoo.conf` when that file exists). A branch without `web_enterprise` at its root fails the deploy with a plain message.

Not built: moving data between Community and Enterprise is not blocked automatically, and the subscription code is not written into the database (Odoo asks for it on its own Enterprise screen).
