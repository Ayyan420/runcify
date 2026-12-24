# Questions and problems

**My deploy failed. Is my site down?**
No. The version that was running stays live. The log on the Deployments tab shows the error.

**I pushed and nothing happened.**
Check on the Overview tab which branch the environment follows. Then look at Settings, GitHub: it shows whether the app still has access to the repository and when the last push arrived.

**My app builds, but the health check fails.**
The app must listen on `0.0.0.0` and on the port in the `PORT` variable, and answer on the health path (Settings, Project runtime). An app that listens on `localhost` cannot be reached.

**Uploaded files disappear after a deploy.**
Write them to `/data`. Everything else in the container is replaced by a deploy.

**My staging does not answer.**
It may be asleep. Open the address and wait a moment, or press **Wake**.

**Can staging change production or write to my customers?**
No. It has its own database, and cannot send e-mail unless you allow it.

**Who can open a terminal?**
Owner, Manager and Admin on every environment, Developer on staging and development. Each session is recorded, and the owner is told when one is opened on production.

**Can I move my project to another region?**
Yes, the Owner can, under Settings, Region. The data moves with it. The old copy stays until the new one works.

**What happens to my code when I stop?**
Nothing. The repository is yours.

**Do you promise 100% uptime?**
No provider can. A deploy does not interrupt visitors, except Odoo, which shows a short maintenance page while its modules are updated. The Monitor tab shows the real uptime of your app.

**Something else is wrong.**
Open a ticket under **Support** and choose the project, so we can look at the right one.
