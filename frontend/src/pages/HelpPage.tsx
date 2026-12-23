import { BookOpen } from "lucide-react";
import { useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { PlainArticle } from "../components/PlainArticle";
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
    id: "stacks",
    title: "Stacks, frameworks and presets",
    body: () => (
      <>
        <p>Each stack has its own settings. When you create a project, pick the stack and a <strong>preset</strong> fills in the commands for you; you can edit every field.</p>
        <ul>
          <li><strong>Node.js</strong>: Next.js, NestJS, React or Vue (Vite), Angular, Nuxt, SvelteKit, Express. With an output directory and no start command, the site is built once and served as static files.</li>
          <li><strong>Django</strong>: Gunicorn, migrations on every deploy, and optional Celery worker and beat commands.</li>
          <li><strong>FastAPI and Flask</strong>: Uvicorn or Gunicorn, and an optional worker command.</li>
          <li><strong>Dockerfile</strong>: your own image. Set the Dockerfile path, build context, port and health check path.</li>
        </ul>
        <p>Open a project, then <em>Settings</em>, to change commands later. Changes apply from the next deploy.</p>
      </>
    ),
  },
  {
    id: "odoo",
    title: "Odoo: Community, Enterprise and modules",
    body: () => (
      <>
        <p>Odoo 17, 18, 19 and 20 are supported. Choose <strong>Community</strong> or <strong>Enterprise</strong> when you create the project. Enterprise needs your own Odoo subscription: the Enterprise addons are added when your app is built, from the platform's source or from your own private repository (set in the project's Settings).</p>
        <ul>
          <li><strong>Addons paths</strong> tell Odoo which folders of your repository hold custom modules.</li>
          <li><strong>Module update policy</strong>: update only the modules that changed, a list you give, or none.</li>
          <li>The database is PostgreSQL and the filestore is kept on a persistent volume.</li>
          <li>Staging copies of Odoo are <em>neutralized</em>: outgoing mail servers and scheduled actions are switched off so nothing reaches your customers.</li>
          <li>A database from one edition cannot be restored into a project of the other edition.</li>
        </ul>
      </>
    ),
  },
  {
    id: "dockerfile",
    title: "Using your own Dockerfile",
    body: () => (
      <ol>
        <li>Put a <code>Dockerfile</code> in your repository. It must start your app listening on one port.</li>
        <li>Choose the <strong>Dockerfile</strong> stack. Enter the Dockerfile path (default <code>Dockerfile</code>), the build context (default <code>.</code>), the port, and a health check path such as <code>/</code>.</li>
        <li>For a monorepo, set the <strong>root directory</strong> under Advanced.</li>
        <li>Keep anything that must survive a deploy in the persistent <code>/data</code> folder.</li>
        <li>Deploy. A new version must answer on the health check path before traffic moves to it.</li>
      </ol>
    ),
  },
  {
    id: "failed-deploy",
    title: "My deploy failed",
    body: () => (
      <>
        <p>Open the project, then <em>Deployments</em>, and open the failed row to read its build log. The usual causes:</p>
        <ul>
          <li><strong>The build command fails</strong>: run the same commands on your computer. A missing file or a wrong Node or Python version is the most common reason.</li>
          <li><strong>The app starts but the health check fails</strong>: the app must listen on the port in Settings (read it from the <code>PORT</code> variable) and answer on the health check path with a success code.</li>
          <li><strong>Out of memory</strong>: the build or the app needs more RAM than the plan gives. Add RAM or pick a bigger plan.</li>
          <li><strong>Missing variables</strong>: add them under Settings, then redeploy. They only apply from the next deploy.</li>
          <li><strong>Wrong branch</strong>: only pushes to the environment's own branch deploy it.</li>
        </ul>
        <p>If it still fails, send the build log in a support ticket. The version that was running before keeps running while a new one fails.</p>
      </>
    ),
  },
  {
    id: "staging",
    title: "Staging, refresh and sleeping",
    body: () => (
      <ul>
        <li>A staging environment is a private copy for trying changes. <strong>Refresh from production</strong> takes a fresh production backup, copies the data into staging, switches off emails and scheduled jobs, and rebuilds staging from its own branch.</li>
        <li>Staging and development go to sleep when nobody uses them, to save resources. Your data is kept. Press <strong>Wake</strong>, or open the address, to start it again. Production never sleeps.</li>
        <li>Drag one branch onto another in the environment bar to merge or rebase it.</li>
      </ul>
    ),
  },
  {
    id: "shell",
    title: "The terminal and SSH",
    body: () => (
      <ul>
        <li>The <strong>Shell</strong> tab opens a terminal inside your running app, as a normal user. Everything is recorded in the audit log.</li>
        <li>Add your public SSH key in <em>Settings</em> to connect from your own computer.</li>
        <li>Only the <code>/data</code> folder survives a deploy. Production needs an owner or admin.</li>
      </ul>
    ),
  },
  {
    id: "plans",
    title: "Plans, add-ons and the trial",
    body: () => (
      <ul>
        <li>A plan sets production size, storage, included staging copies and backup frequency. Change it any time from the project page: <em>Change plan</em>.</li>
        <li>You can add RAM, storage and extra staging environments up to the limits of your plan.</li>
        <li>Plans with a free trial give you everything during it. Add a payment method, or pay by bank transfer, before it ends to keep the project running.</li>
      </ul>
    ),
  },
  {
    id: "roles",
    title: "Roles and permissions",
    body: () => (
      <ul>
        <li><strong>Owner</strong>: everything, including deleting the project and billing.</li>
        <li><strong>Admin</strong>: deploy, shell, variables, domains, backups, invites.</li>
        <li><strong>Developer</strong>: deploy and shell on staging and development, create branches, non-production variables.</li>
        <li><strong>Tester</strong>: view status, deployments, logs, metrics.</li>
        <li><strong>Billing viewer</strong>: see project and billing information only.</li>
        <li>Workspace owners can create <strong>named roles</strong> on top of these, for example a contractor without production access.</li>
      </ul>
    ),
  },
  {
    id: "github",
    title: "The GitHub connection",
    body: () => (
      <ul>
        <li>Install the platform's GitHub App on your account or organization and choose which repositories it can read. It never needs your password or an SSH key.</li>
        <li>A push to a branch that has an environment deploys it automatically. Open <em>Settings</em> in the project to see whether the repository is reachable and when GitHub last told us about a push.</li>
        <li>If deploys stop starting, check that the App is still installed for that repository and that the branch still exists.</li>
      </ul>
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
  const [q, setQ] = useState("");
  const shown = useMemo(() => {
    const words = q.toLowerCase().split(/\s+/).filter(Boolean);
    return SECTIONS.filter((x) => words.every((w) => x.title.toLowerCase().includes(w) || x.id.includes(w)));
  }, [q]);
  const words = q.toLowerCase().split(/\s+/).filter(Boolean);
  const articles = brand.help_articles.filter((a) => words.every((w) => `${a.title} ${a.body}`.toLowerCase().includes(w)));
  return (
    <div className="page" style={{ maxWidth: 820 }}>
      <Link to="/" className="muted" style={{ fontSize: 13 }}>← Back to home</Link>
      <h1 style={{ margin: "12px 0 4px", display: "flex", alignItems: "center", gap: 10 }}><BookOpen size={26} /> Help</h1>
      <p className="muted" style={{ marginBottom: 20 }}>How to get things done on {brand.product_name}.</p>
      <input className="input" type="search" placeholder="Search the help topics…" aria-label="Search help topics" value={q} onChange={(e) => setQ(e.target.value)} style={{ marginBottom: 14, maxWidth: 420 }} />
      <nav className="card card-pad" aria-label="Help topics" style={{ marginBottom: 20 }}>
        {articles.map((a) => <a key={a.slug} href={`#${a.slug}`} style={{ display: "block", padding: "4px 0" }}>{a.title}</a>)}
        {shown.map((s) => (
          <a key={s.id} href={`#${s.id}`} style={{ display: "block", padding: "4px 0" }}>{s.title}</a>
        ))}
      </nav>
      {shown.length + articles.length === 0 && <p className="muted">No topic matches “{q}”. Try another word, or <Link to="/support">ask support</Link>.</p>}
      {articles.map((a) => (
        <section key={a.slug} id={a.slug} className="card card-pad help-section" style={{ marginBottom: 14 }}>
          <h2 style={{ marginBottom: 8 }}>{a.title}</h2>
          <PlainArticle text={a.body} />
        </section>
      ))}
      {shown.map((s) => (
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
