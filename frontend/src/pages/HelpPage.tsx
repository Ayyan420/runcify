import { BookOpen } from "lucide-react";
import { Link } from "react-router-dom";
import { useBranding } from "../context/BrandingContext";

const SECTIONS: { id: string; title: string; body: (domain: string) => React.ReactNode }[] = [
  {
    id: "first-project",
    title: "Deploy your first project",
    body: () => (
      <ol>
        <li>Choose <strong>Deploy a project</strong>, name it, and pick your stack (Node.js, Django, FastAPI, Flask, Odoo or your own Dockerfile).</li>
        <li>Pick a database if you need one. The platform creates it and gives your app its connection settings.</li>
        <li>Enter your GitHub repository as <code>owner/repository</code>. Check the build, start and port settings, which are filled in with sensible defaults.</li>
        <li>Choose a plan and press <strong>Deploy project</strong>. You get a production and a staging environment, and a free trial starts.</li>
      </ol>
    ),
  },
  {
    id: "environments",
    title: "Production, staging and development",
    body: () => (
      <p>
        Production is your live site. Staging is a safe copy for trying changes; it can be refreshed from production, and it goes to sleep after a quiet period to save resources (press <em>Wake</em> to start it again).
        Development environments are extra branches you add with the <strong>+</strong> next to Development. Each environment has its own address, variables, backups and logs.
      </p>
    ),
  },
  {
    id: "variables",
    title: "Environment variables and secrets",
    body: () => (
      <p>
        Open a project, then <strong>Settings</strong>. Add names and values (for example <code>DATABASE_URL</code> or an API key). Values are encrypted and are never shown again after saving, so keep your own copy.
        Redeploy for a change to take effect.
      </p>
    ),
  },
  {
    id: "domains",
    title: "Use your own domain",
    body: (domain) => (
      <>
        <p>Open <strong>Domains</strong>, add your domain, then create the DNS record it shows you:</p>
        <ul>
          <li>A subdomain such as <code>app.yourcompany.com</code>: add a <strong>CNAME</strong> record pointing to your project's default address{domain ? <> (it ends in <code>.{domain}</code>)</> : null}.</li>
          <li>A bare domain such as <code>yourcompany.com</code>: add an <strong>A</strong> record to the server address shown on the Domains tab.</li>
        </ul>
        <p>The certificate is issued automatically once the record is visible, usually within a few minutes. DNS changes can take longer to spread.</p>
      </>
    ),
  },
  {
    id: "backups",
    title: "Backups and restoring",
    body: () => (
      <p>
        Backups run automatically, and you can press <strong>Create backup</strong> any time. Restore to staging first to check a backup is good, then restore to production.
        Restoring to production asks for a code that is emailed to the owner, so it cannot happen by accident.
      </p>
    ),
  },
  {
    id: "monitoring",
    title: "Monitoring and alerts",
    body: () => (
      <p>
        <strong>Monitor</strong> shows CPU, memory, traffic, response time and your slowest routes. The site is checked every few minutes and you get a notification if it goes down, and again when it recovers.
        Add CPU or memory alerts under <em>Uptime and alerts</em>. Choose which events are also emailed in <Link to="/settings">Settings</Link>.
      </p>
    ),
  },
  {
    id: "team",
    title: "Invite your team",
    body: () => (
      <p>
        Open <strong>Team</strong> in a project and invite people by email. Roles: <em>admin</em> manages the project, <em>developer</em> deploys and edits settings, <em>tester</em> looks around,
        <em> billing viewer</em> sees billing only. People only see the projects they are invited to.
      </p>
    ),
  },
  {
    id: "billing",
    title: "Paying",
    body: () => (
      <p>
        Pay by card, or, if your provider offers it, by bank transfer from <Link to="/settings">Settings</Link>: send the amount, upload the receipt and your project is extended once it is confirmed.
        PDF invoices and receipts are under <em>Billing history</em>.
      </p>
    ),
  },
  {
    id: "security",
    title: "Keep your account safe",
    body: () => (
      <p>
        Turn on two-factor sign-in in <Link to="/settings">Settings</Link> and save the recovery codes somewhere safe. Deleting a project needs the project name and a code emailed to the owner.
      </p>
    ),
  },
];

export function HelpPage() {
  const brand = useBranding();
  return (
    <div className="page" style={{ maxWidth: 820 }}>
      <Link to="/" className="muted" style={{ fontSize: 13 }}>← Back to home</Link>
      <h1 style={{ margin: "12px 0 4px", display: "flex", alignItems: "center", gap: 10 }}><BookOpen size={26} /> Help</h1>
      <p className="muted" style={{ marginBottom: 20 }}>How to get things done on {brand.product_name}.</p>
      <nav className="card card-pad" aria-label="Help topics" style={{ marginBottom: 20 }}>
        {SECTIONS.map((s) => (
          <a key={s.id} href={`#${s.id}`} style={{ display: "block", padding: "4px 0" }}>{s.title}</a>
        ))}
      </nav>
      {SECTIONS.map((s) => (
        <section key={s.id} id={s.id} className="card card-pad help-section" style={{ marginBottom: 14 }}>
          <h2 style={{ marginBottom: 8 }}>{s.title}</h2>
          {s.body(brand.default_environment_domain)}
        </section>
      ))}
      <p className="muted" style={{ marginTop: 18 }}>
        Still stuck? <Link to="/support">Open a support ticket</Link>{brand.support_email ? <> or write to <a href={`mailto:${brand.support_email}`}>{brand.support_email}</a></> : null}.
      </p>
    </div>
  );
}
