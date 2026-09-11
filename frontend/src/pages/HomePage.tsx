import {
  Activity,
  Archive,
  ArrowRight,
  Building2,
  Check,
  CheckCircle2,
  ChevronDown,
  DatabaseBackup,
  Gauge,
  GitBranch,
  Globe,
  KeyRound,
  Link2,
  Lock,
  Mail,
  Menu,
  MessageCircle,
  Moon,
  Rocket,
  ServerCog,
  ShieldCheck,
  Sun,
  Terminal,
  Users,
  X,
} from "lucide-react";
import { useEffect, useState, type FormEvent, type ReactElement } from "react";
import { Link } from "react-router-dom";
import { ApiError } from "../api/client";
import { billing, branding } from "../api/endpoints";
import type { Plan, StackConfig } from "../api/types";
import { useBranding } from "../context/BrandingContext";
import { useTheme } from "../context/ThemeContext";
import { Reveal } from "../components/Reveal";

// lucide-react dropped third-party brand marks a while back (no Github or
// Linkedin export in the installed version -- confirmed the app crashed
// outright on import before this), so these two are small inline SVGs
// instead, sized to match the size=16 lucide icons used alongside them.
function GithubIcon({ size = 16 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">
      <path d="M12 .5C5.73.5.5 5.73.5 12c0 5.09 3.29 9.4 7.86 10.93.57.1.79-.25.79-.55 0-.27-.01-1.17-.02-2.12-3.2.7-3.88-1.36-3.88-1.36-.52-1.34-1.28-1.69-1.28-1.69-1.04-.72.08-.7.08-.7 1.16.08 1.77 1.19 1.77 1.19 1.03 1.77 2.7 1.26 3.36.96.1-.75.4-1.26.73-1.55-2.55-.29-5.24-1.28-5.24-5.7 0-1.26.45-2.29 1.19-3.09-.12-.29-.52-1.47.11-3.06 0 0 .97-.31 3.18 1.18a11 11 0 0 1 5.79 0c2.2-1.49 3.17-1.18 3.17-1.18.63 1.59.23 2.77.11 3.06.74.8 1.19 1.83 1.19 3.09 0 4.43-2.69 5.4-5.25 5.69.42.36.78 1.07.78 2.16 0 1.56-.01 2.82-.01 3.2 0 .31.21.66.8.55A10.51 10.51 0 0 0 23.5 12c0-6.27-5.23-11.5-11.5-11.5Z" />
    </svg>
  );
}

function LinkedinIcon({ size = 16 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">
      <path d="M20.45 20.45h-3.56v-5.57c0-1.33-.02-3.04-1.85-3.04-1.85 0-2.14 1.45-2.14 2.94v5.67H9.34V9h3.42v1.56h.05c.48-.9 1.64-1.85 3.38-1.85 3.61 0 4.28 2.38 4.28 5.47v6.27ZM5.34 7.43a2.06 2.06 0 1 1 0-4.12 2.06 2.06 0 0 1 0 4.12ZM7.12 20.45H3.56V9h3.56v11.45Z" />
    </svg>
  );
}

function formatPrice(cents: number, currency = "USD") {
  return new Intl.NumberFormat(undefined, { style: "currency", currency, maximumFractionDigits: 0 }).format(cents / 100);
}

const FEATURES = [
  { icon: GitBranch, title: "GitHub deployments", text: "Connect a repository, map branches, and deploy production, staging, and development environments — every branch a real, isolated environment with its own database and subdomain.", tint: "" },
  { icon: Activity, title: "Detailed monitoring", text: "Track CPU, memory, disk, requests, errors, response time, logs, and slow routes per environment.", tint: "tint-info" },
  { icon: Archive, title: "Backups and staging refresh", text: "Prepare Odoo-style production backups, rebuild staging, and neutralize outbound integrations.", tint: "tint-success" },
  { icon: Terminal, title: "Restricted shell", text: "Real SSH access into the environment, non-root, no sudo.", tint: "tint-warning" },
  { icon: Globe, title: "Domains and SSL", text: "Default subdomains plus custom domains with verification and TLS.", tint: "" },
  { icon: ServerCog, title: "Server placement", text: "Start on one server, then place new projects onto regional app servers as you grow.", tint: "tint-info" },
];

// Trial length is admin-configurable (branding.PlatformConfig.trial_days,
// default 7) -- these two entries are functions of it rather than static
// arrays so the marketing copy can't drift from the real value the way a
// hardcoded "30-day" did before.
function getSteps(trialDays: number) {
  return [
    { title: "Create your account", text: "Sign up with email or Google. No server or DevOps knowledge required." },
    { title: "Deploy a project", text: "Pick a stack — Odoo, Node.js, Django, FastAPI, Flask, or a plain Dockerfile." },
    { title: "Connect GitHub", text: "Link an existing repo or generate a new one from a template, then choose which branch each environment tracks." },
    { title: "Choose plan & region", text: `Pick CPU, RAM, storage and staging count, select a region, and start a ${trialDays}-day trial or subscribe.` },
    { title: "Watch it deploy", text: "Production and staging provision automatically with live build and deploy logs." },
    { title: "Manage it all", text: "Branches, monitoring, backups, a restricted shell, custom domains, and team roles — one dashboard." },
  ];
}

const HIGHLIGHTS = [
  {
    icon: GitBranch,
    title: "Branch-based environments for every project",
    text: "Production and staging are provisioned the moment you deploy. Push a new branch and spin up an isolated development environment on demand — its own containers, its own database, its own subdomain.",
    bullets: ["Production + staging included on every plan", "On-demand development environments per branch", "Promote code without merging staging data into production"],
    visual: "tree",
  },
  {
    icon: Gauge,
    title: "Real monitoring, not a black box",
    text: "Every environment reports CPU, memory, disk, request volume, error rate, and response time, plus a live, searchable log stream so you always know what's running.",
    bullets: ["Per-environment CPU / memory / disk / request metrics", "Live build, deploy, and runtime logs", "Alerts on downtime, failed backups, and low disk"],
    visual: "monitor",
  },
  {
    icon: DatabaseBackup,
    title: "Backups and one-click staging refresh",
    text: "Scheduled, encrypted backups with a retention policy you control. Refresh staging from a production backup in one click — secrets rotated and outbound integrations neutralized automatically.",
    bullets: ["Configurable daily/weekly retention", "Download or restore any backup from the dashboard", "Staging refresh neutralizes emails, webhooks, and payment callbacks"],
    visual: "backup",
  },
];

const TRUST_ITEMS = [
  { icon: ShieldCheck, title: "Isolated per project", text: "Each project gets its own network, database credentials, and secrets — never shared across tenants." },
  { icon: Terminal, title: "Restricted, audited shell", text: "Non-root, environment-scoped shell access. No sudo, no host access, every session logged." },
  { icon: KeyRound, title: "Encrypted credentials", text: "GitHub, cloud, and payment credentials are encrypted at rest and injected only at deploy time." },
  { icon: Users, title: "Role-based team access", text: "Invite teammates as Admin, Developer, or Tester, scoped to a single project — not your whole account." },
  { icon: Lock, title: "Automatic SSL", text: "Every default subdomain and verified custom domain gets a TLS certificate, issued and renewed for you." },
  { icon: DatabaseBackup, title: "Recoverable by design", text: "Backups you can actually restore — tested restore paths into staging, not just a checkbox." },
];

function planSpecs(plan: Plan): string[] {
  return [
    `${plan.production_cpu} vCPU · ${(plan.production_ram_mb / 1024).toFixed(1)}GB RAM (production)`,
    `${plan.included_staging_count} staging environment${plan.included_staging_count === 1 ? "" : "s"} included`,
    `${plan.storage_gb}GB storage`,
    plan.scheduled_backups_per_day > 0
      ? `${plan.scheduled_backups_per_day}x daily backups, ${plan.backup_retention_daily}-day retention`
      : "Manual backups",
    plan.requires_dedicated_server ? "Dedicated server" : "Shared server placement",
  ];
}

function getFaqs(trialDays: number) {
  return [
    { q: "How long is the free trial?", a: `Every new project can start on a ${trialDays}-day trial with full access to its plan. Add a subscription any time before the trial ends to keep it running uninterrupted.` },
    { q: "What happens when a trial or subscription lapses?", a: "Environments are stopped so nothing keeps running unbilled. Add a plan before expiry to avoid any interruption — your GitHub repository is always yours and is never touched." },
    { q: "Which stacks and versions are supported?", a: "Odoo Community (17, 18, 19), Node.js, Django, FastAPI, Flask, and any project with a Dockerfile. New stacks and versions are added from the platform's admin configuration." },
    { q: "What GitHub access do you need?", a: "We use a GitHub App, not a personal token. You choose exactly which repositories to install it on, and you can revoke access at any time from GitHub." },
    { q: "Can I restore a backup to staging?", a: "Yes — download any backup from the dashboard, or use one-click staging refresh to rebuild staging from a recent production backup with secrets rotated automatically." },
    { q: "Can I invite my team?", a: "Yes. Invite teammates by email to a specific project with an Owner, Admin, Developer, or Tester role — they only ever see the projects they're invited to." },
    { q: "Do I get shell access?", a: "Yes, a restricted shell into the application environment itself — no sudo, no host access — with every command audit-logged." },
    { q: "Can I use my own domain?", a: "Yes. Point a CNAME at your environment, we verify ownership and issue a TLS certificate automatically." },
  ];
}

function StepCard({ index, title, text }: { index: number; title: string; text: string }) {
  return (
    <Reveal delay={index * 60} className="card card-pad step-card">
      <div className="public-feature-icon">{index + 1}</div>
      <h3 style={{ fontSize: "1rem", marginBottom: 6 }}>{title}</h3>
      <p className="muted">{text}</p>
    </Reveal>
  );
}

function TreeVisual() {
  return (
    <div className="env-tree" style={{ gap: 6 }}>
      <div className="env-tree-group">Production</div>
      <div className="env-tree-item selected">
        <div className="env-tree-item-main"><span className="env-status-dot running" />main</div>
        <div className="env-tree-item-sub">yourapp-prod.apps.yourplatform.com</div>
      </div>
      <div className="env-tree-group">Staging</div>
      <div className="env-tree-item">
        <div className="env-tree-item-main"><span className="env-status-dot running" />staging</div>
        <div className="env-tree-item-sub">yourapp-staging.apps.yourplatform.com</div>
      </div>
      <div className="env-tree-group">Development</div>
      <div className="env-tree-item">
        <div className="env-tree-item-main"><span className="env-status-dot provisioning" />feature/payment-flow</div>
        <div className="env-tree-item-sub">auto-created from staging</div>
      </div>
    </div>
  );
}

function MonitorVisual() {
  const bars = [40, 55, 48, 70, 62, 80, 58, 66, 74, 52, 90, 68];
  return (
    <div>
      <div className="monitor-grid" style={{ gridTemplateColumns: "repeat(3, 1fr)", marginBottom: 16 }}>
        <div className="stat-tile"><div className="stat-tile-label">CPU</div><div className="stat-tile-value">34%</div></div>
        <div className="stat-tile"><div className="stat-tile-label">Memory</div><div className="stat-tile-value">1.2GB</div></div>
        <div className="stat-tile"><div className="stat-tile-label">Requests</div><div className="stat-tile-value">210/min</div></div>
      </div>
      <div className="chart-bars">{bars.map((v, i) => <div key={i} className="chart-bar" style={{ height: `${v}%` }} />)}</div>
    </div>
  );
}

function BackupVisual() {
  const rows = [
    { label: "Daily backup", when: "Today, 03:00", size: "412 MB" },
    { label: "Daily backup", when: "Yesterday, 03:00", size: "409 MB" },
    { label: "Weekly backup", when: "Sunday, 03:00", size: "398 MB" },
  ];
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
      {rows.map((r) => (
        <div key={r.when} style={{ display: "flex", justifyContent: "space-between", alignItems: "center", padding: "10px 12px", borderRadius: "var(--radius-sm)", background: "var(--surface-sunken)" }}>
          <div>
            <div style={{ fontWeight: 600, fontSize: "0.85rem" }}>{r.label}</div>
            <div className="faint">{r.when}</div>
          </div>
          <span className="faint">{r.size}</span>
        </div>
      ))}
    </div>
  );
}

const VISUALS: Record<string, () => ReactElement> = { tree: TreeVisual, monitor: MonitorVisual, backup: BackupVisual };

function FaqItem({ q, a, open, onToggle }: { q: string; a: string; open: boolean; onToggle: () => void }) {
  return (
    <div className={`faq-item ${open ? "open" : ""}`}>
      <button className="faq-question" onClick={onToggle} aria-expanded={open}>
        {q}
        <ChevronDown size={17} className="faq-chevron" />
      </button>
      <div className="faq-answer"><div className="faq-answer-inner">{a}</div></div>
    </div>
  );
}

export function HomePage() {
  const brand = useBranding();
  const { theme, setTheme } = useTheme();
  const [stacks, setStacks] = useState<StackConfig[] | null>(null);
  const [plans, setPlans] = useState<Plan[] | null>(null);
  const [pricingPeriod, setPricingPeriod] = useState<"monthly" | "annual">("monthly");
  const [openFaq, setOpenFaq] = useState(0);
  const [contactSent, setContactSent] = useState(false);
  const [contactSending, setContactSending] = useState(false);
  const [contactName, setContactName] = useState("");
  const [contactEmail, setContactEmail] = useState("");
  const [contactMessage, setContactMessage] = useState("");
  const [contactError, setContactError] = useState("");
  const [scrolled, setScrolled] = useState(false);
  const [mobileNavOpen, setMobileNavOpen] = useState(false);

  useEffect(() => {
    branding.stacks().then((res) => setStacks(res.results)).catch(() => setStacks([]));
    billing.listPlans().then((res) => setPlans(res.results)).catch(() => setPlans([]));
  }, []);

  // The header is sticky at all scroll positions (fixes it disappearing
  // once you scroll past the hero) but stays visually transparent over
  // the hero itself, then picks up a background/shadow once scrolled --
  // toggling one class rather than animating scroll position directly.
  useEffect(() => {
    const onScroll = () => setScrolled(window.scrollY > 8);
    onScroll();
    window.addEventListener("scroll", onScroll, { passive: true });
    return () => window.removeEventListener("scroll", onScroll);
  }, []);

  const isDark = theme === "dark" || (theme === "system" && window.matchMedia?.("(prefers-color-scheme: dark)").matches);

  const onContactSubmit = async (e: FormEvent) => {
    e.preventDefault();
    setContactSending(true);
    setContactError("");
    try {
      await branding.contact({
        name: contactName.trim(),
        email: contactEmail.trim(),
        message: contactMessage.trim(),
      });
      setContactSent(true);
    } catch (err) {
      setContactError(err instanceof ApiError ? err.message : "Could not send message.");
    } finally {
      setContactSending(false);
    }
  };

  return (
    <div className="public-page">
      <header className={`public-nav-outer ${scrolled ? "scrolled" : ""}`}>
        <div className="public-nav">
          <Link to="/" className="public-brand">
            {brand.logo_url ? <img src={brand.logo_url} alt="" /> : <Rocket size={22} />}
            {brand.product_name}
          </Link>
          <nav style={{ display: "flex", gap: 22, alignItems: "center" }} className="public-nav-links">
            <a href="#how-it-works" className="faint" style={{ fontWeight: 600 }}>How it works</a>
            <a href="#pricing" className="faint" style={{ fontWeight: 600 }}>Pricing</a>
            <a href="#faq" className="faint" style={{ fontWeight: 600 }}>FAQ</a>
            <a href="#contact" className="faint" style={{ fontWeight: 600 }}>Contact</a>
          </nav>
          <div className="public-actions">
            <button
              className="theme-toggle"
              title={isDark ? "Switch to light mode" : "Switch to dark mode"}
              onClick={() => setTheme(isDark ? "light" : "dark")}
            >
              {isDark ? <Sun size={15} /> : <Moon size={15} />}
            </button>
            <Link to="/login" className="btn btn-secondary btn-sm">Log in</Link>
            <Link to="/signup" className="btn btn-sm">Start trial</Link>
          </div>
          <button className="public-nav-burger" aria-label="Menu" onClick={() => setMobileNavOpen((v) => !v)}>
            {mobileNavOpen ? <X size={20} /> : <Menu size={20} />}
          </button>
        </div>
        {mobileNavOpen && (
          <div className="public-nav-mobile">
            <a href="#how-it-works" onClick={() => setMobileNavOpen(false)}>How it works</a>
            <a href="#pricing" onClick={() => setMobileNavOpen(false)}>Pricing</a>
            <a href="#faq" onClick={() => setMobileNavOpen(false)}>FAQ</a>
            <a href="#contact" onClick={() => setMobileNavOpen(false)}>Contact</a>
            <div className="public-nav-mobile-actions">
              <button
                className="theme-toggle"
                title={isDark ? "Switch to light mode" : "Switch to dark mode"}
                onClick={() => setTheme(isDark ? "light" : "dark")}
              >
                {isDark ? <Sun size={15} /> : <Moon size={15} />}
              </button>
              <Link to="/login" className="btn btn-secondary btn-sm" style={{ flex: 1, justifyContent: "center" }}>Log in</Link>
              <Link to="/signup" className="btn btn-sm" style={{ flex: 1, justifyContent: "center" }}>Start trial</Link>
            </div>
          </div>
        )}
      </header>

      <main className="public-main">
        <section className="public-hero">
          <div>
            <div className="public-kicker">
              <Lock size={14} />
              Deploy and manage Odoo, Node, Python, and Docker apps
            </div>
            <h1>{brand.product_name} cloud platform</h1>
            <p>
              Connect a GitHub repository and deploy Odoo, Node.js, Django, FastAPI, Flask, or any
              Dockerfile project in minutes — with production and staging environments, live logs,
              monitoring, automated backups, custom domains, and a restricted shell, all in one dashboard.
            </p>
            <div className="public-cta">
              <Link to="/signup" className="btn">
                Deploy your first project <ArrowRight size={15} />
              </Link>
              <Link to="/login" className="btn btn-secondary">Open dashboard</Link>
            </div>
          </div>
          <div className="public-console" aria-label="Platform preview">
            <div className="console-top">
              <span />
              <span />
              <span />
            </div>
            <div className="console-line success" style={{ animationDelay: "0.1s" }}>production main running</div>
            <div className="console-line" style={{ animationDelay: "0.35s" }}>staging rebuilt from production backup</div>
            <div className="console-line" style={{ animationDelay: "0.6s" }}>feature/payment-flow deployed</div>
            <div className="console-line warning" style={{ animationDelay: "0.85s" }}>2 warnings in last 24h</div>
            <div className="console-line" style={{ animationDelay: "1.1s" }}>custom domain ssl active</div>
          </div>
        </section>

        <Reveal>
          <div className="stack-strip">
            {(stacks && stacks.length > 0
              ? stacks.filter((s) => s.is_active)
              : [
                  { stack: "odoo", label: "Odoo", subtitle: "17 · 18 · 19", versions: [], is_active: true },
                  { stack: "node", label: "Node.js", subtitle: "", versions: [], is_active: true },
                  { stack: "python_django", label: "Django", subtitle: "", versions: [], is_active: true },
                  { stack: "python_fastapi", label: "FastAPI", subtitle: "", versions: [], is_active: true },
                  { stack: "python_flask", label: "Flask", subtitle: "", versions: [], is_active: true },
                  { stack: "dockerfile", label: "Dockerfile", subtitle: "", versions: [], is_active: true },
                ]
            ).map((s) => (
              <span className="stack-chip" key={s.stack}>
                {s.label}
                {(s.subtitle || s.versions?.length > 0) && (
                  <span className="stack-versions">{s.subtitle || s.versions.join(" · ")}</span>
                )}
              </span>
            ))}
          </div>
        </Reveal>

        <section className="public-feature-grid" aria-label="Platform features">
          {FEATURES.map((feature, i) => {
            const Icon = feature.icon;
            return (
              <Reveal delay={i * 50} key={feature.title} className={i === 0 ? "feature-card-wide" : ""}>
                <div className="card card-pad">
                  <div className={`public-feature-icon ${feature.tint}`} style={i === 0 ? { flexShrink: 0 } : undefined}><Icon size={i === 0 ? 22 : 17} /></div>
                  <div>
                    <h2 style={{ fontSize: "1rem" }}>{feature.title}</h2>
                    <p className="muted">{feature.text}</p>
                  </div>
                </div>
              </Reveal>
            );
          })}
        </section>

        <section id="how-it-works" className="public-section">
          <Reveal>
            <div className="public-section-head">
              <div className="public-kicker" style={{ display: "inline-flex" }}><Rocket size={14} />How it works</div>
              <h2>From signup to a live deployment</h2>
              <p>The same flow whether you're shipping an Odoo instance or a Node API.</p>
            </div>
          </Reveal>
          <div className="steps" style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(220px, 1fr))", gap: 16 }}>
            {getSteps(brand.trial_days).map((step, i) => (
              <StepCard key={step.title} index={i} title={step.title} text={step.text} />
            ))}
          </div>
        </section>

        <section className="public-section">
          {HIGHLIGHTS.map((h, i) => {
            const Icon = h.icon;
            const Visual = VISUALS[h.visual];
            return (
              <Reveal key={h.title} className={`feature-highlight ${i % 2 === 1 ? "reverse" : ""}`}>
                <div>
                  <div className="public-feature-icon"><Icon size={20} /></div>
                  <h3>{h.title}</h3>
                  <p>{h.text}</p>
                  <ul>
                    {h.bullets.map((b) => (
                      <li key={b}><CheckCircle2 size={16} />{b}</li>
                    ))}
                  </ul>
                </div>
                <div className="feature-visual"><Visual /></div>
              </Reveal>
            );
          })}
        </section>

        <section className="public-section alt">
          <Reveal>
            <div className="public-section-head">
              <div className="public-kicker" style={{ display: "inline-flex" }}><ShieldCheck size={14} />Why teams choose us</div>
              <h2>Built for teams that host real customer workloads</h2>
              <p>Every project is isolated, every action is audited, every backup is actually restorable.</p>
            </div>
          </Reveal>
          <div className="trust-grid">
            {TRUST_ITEMS.map((t, i) => {
              const Icon = t.icon;
              return (
                <Reveal delay={i * 50} className="trust-item" key={t.title}>
                  <div className="trust-icon"><Icon size={17} /></div>
                  <div>
                    <h4>{t.title}</h4>
                    <p>{t.text}</p>
                  </div>
                </Reveal>
              );
            })}
          </div>
        </section>

        {brand.team_members.length > 0 && (
          <section id="team" className="public-section">
            <Reveal>
              <div className="public-section-head">
                <div className="public-kicker" style={{ display: "inline-flex" }}><Users size={14} />Team</div>
                <h2>The people behind {brand.product_name}</h2>
              </div>
            </Reveal>
            <div className="trust-grid">
              {brand.team_members.map((member, i) => (
                <Reveal delay={i * 50} className="card card-pad" key={member.name}>
                  <div style={{ textAlign: "center", width: "100%" }}>
                    {member.photo_url ? (
                      <img
                        src={member.photo_url}
                        alt={member.name}
                        style={{ width: 64, height: 64, borderRadius: "50%", objectFit: "cover", margin: "0 auto 12px" }}
                      />
                    ) : (
                      <div className="public-feature-icon" style={{ margin: "0 auto 12px" }}>
                        <Users size={20} />
                      </div>
                    )}
                    <h4>{member.name}</h4>
                    {member.role_title && <p className="faint">{member.role_title}</p>}
                    {member.bio && <p className="muted">{member.bio}</p>}
                    {(member.linkedin_url || member.github_url || member.portfolio_url) && (
                      <div style={{ display: "flex", justifyContent: "center", gap: 10, marginTop: 6 }}>
                        {member.linkedin_url && (
                          <a href={member.linkedin_url} target="_blank" rel="noreferrer" className="faint" aria-label={`${member.name} on LinkedIn`}>
                            <LinkedinIcon size={16} />
                          </a>
                        )}
                        {member.github_url && (
                          <a href={member.github_url} target="_blank" rel="noreferrer" className="faint" aria-label={`${member.name} on GitHub`}>
                            <GithubIcon size={16} />
                          </a>
                        )}
                        {member.portfolio_url && (
                          <a href={member.portfolio_url} target="_blank" rel="noreferrer" className="faint" aria-label={`${member.name}'s portfolio`}>
                            <Globe size={16} />
                          </a>
                        )}
                      </div>
                    )}
                  </div>
                </Reveal>
              ))}
            </div>
          </section>
        )}

        <section id="pricing" className="public-section">
          <Reveal>
            <div className="public-section-head">
              <div className="public-kicker" style={{ display: "inline-flex" }}><Building2 size={14} />Pricing</div>
              <h2>Real pricing, per project</h2>
              <p>Every plan includes a {brand.trial_days}-day trial. Extra staging environments, RAM, and storage are available as add-ons on any plan.</p>
            </div>
          </Reveal>
          <Reveal className="pricing-toggle">
            <button
              type="button"
              className={pricingPeriod === "monthly" ? "active" : ""}
              onClick={() => setPricingPeriod("monthly")}
            >
              Monthly
            </button>
            <button
              type="button"
              className={pricingPeriod === "annual" ? "active" : ""}
              onClick={() => setPricingPeriod("annual")}
            >
              Annual <span className="pricing-save">save ~17%</span>
            </button>
          </Reveal>
          {!plans ? (
            <p className="muted" style={{ textAlign: "center" }}>Loading plans…</p>
          ) : plans.length === 0 ? (
            <p className="muted" style={{ textAlign: "center" }}>Pricing isn't configured yet — contact us below.</p>
          ) : (
            <div className="pricing-grid">
              {plans.map((plan, i) => {
                const priceCents = pricingPeriod === "monthly" ? plan.price_monthly_cents : plan.price_annual_cents;
                const extraStagingCents = pricingPeriod === "monthly" ? plan.extra_staging_monthly_cents : plan.extra_staging_annual_cents;
                const featured = i === Math.floor((plans.length - 1) / 2);
                return (
                  <Reveal key={plan.id} delay={i * 60} className={`card pricing-card ${featured ? "featured" : ""}`}>
                    {featured && <span className="pricing-badge">Popular</span>}
                    <h3>{plan.name}</h3>
                    <div className="pricing-sub">{plan.stack === "any" ? "Any stack" : plan.stack.replace("_", " ")}</div>
                    <div className="pricing-price">
                      {formatPrice(priceCents, plan.currency_code)}
                      <span> / {pricingPeriod === "monthly" ? "mo" : "yr"}</span>
                    </div>
                    <ul className="pricing-list">
                      {planSpecs(plan).map((s) => (
                        <li key={s}><Check size={16} />{s}</li>
                      ))}
                    </ul>
                    {extraStagingCents > 0 && (
                      <p className="pricing-addon">
                        + {formatPrice(extraStagingCents, plan.currency_code)}/{pricingPeriod === "monthly" ? "mo" : "yr"} per extra staging environment
                      </p>
                    )}
                    <Link to="/signup" className={`btn ${featured ? "" : "btn-secondary"}`} style={{ justifyContent: "center" }}>
                      Start free trial
                    </Link>
                  </Reveal>
                );
              })}
            </div>
          )}
          <p className="pricing-note">All plans include a {brand.trial_days}-day trial. Add extra staging environments, RAM, or storage to any plan later.</p>
        </section>

        <section id="faq" className="public-section alt">
          <Reveal>
            <div className="public-section-head">
              <div className="public-kicker" style={{ display: "inline-flex" }}><MessageCircle size={14} />FAQ</div>
              <h2>Common questions</h2>
            </div>
          </Reveal>
          <Reveal className="faq-list">
            {getFaqs(brand.trial_days).map((f, i) => (
              <FaqItem key={f.q} q={f.q} a={f.a} open={openFaq === i} onToggle={() => setOpenFaq(openFaq === i ? -1 : i)} />
            ))}
          </Reveal>
        </section>

        <Reveal>
          <section className="cta-banner">
            <h2>Ready to deploy your first project?</h2>
            <p>Start on a {brand.trial_days}-day trial — no server setup, no Kubernetes, no manual SSL.</p>
            <div className="public-cta">
              <Link to="/signup" className="btn btn-secondary">Deploy your first project</Link>
              <Link to="/login" className="btn" style={{ background: "rgba(255,255,255,0.16)", color: "white" }}>Open dashboard</Link>
            </div>
          </section>
        </Reveal>

        <section id="contact" className="public-section">
          <Reveal>
            <div className="public-section-head">
              <div className="public-kicker" style={{ display: "inline-flex" }}><Mail size={14} />Contact</div>
              <h2>Talk to us before you deploy</h2>
              <p>Questions about a stack, a migration, or a plan that doesn't fit the tiers above? Reach out.</p>
            </div>
          </Reveal>
          <Reveal className="card card-pad contact-grid">
            <div>
              <div className="contact-detail">
                <div className="public-feature-icon"><Mail size={16} /></div>
                <div>
                  <h4>Email</h4>
                  <p>{brand.support_email || "Configured by the platform administrator"}</p>
                </div>
              </div>
              <div className="contact-detail">
                <div className="public-feature-icon"><MessageCircle size={16} /></div>
                <div>
                  <h4>Response time</h4>
                  <p>We usually reply within one business day.</p>
                </div>
              </div>
              <div className="contact-detail">
                <div className="public-feature-icon"><Building2 size={16} /></div>
                <div>
                  <h4>Enterprise & migrations</h4>
                  <p>Ask about dedicated servers, custom regions, or migrating an existing Odoo instance.</p>
                </div>
              </div>
            </div>
            <div>
              {contactSent ? (
                <div className="contact-success">
                  <CheckCircle2 size={28} color="var(--success)" />
                  <h3>Message received</h3>
                  <p className="muted">We'll get back to you shortly.</p>
                </div>
              ) : (
                <form onSubmit={onContactSubmit}>
                  <div className="form-field">
                    <label>Name</label>
                    <input className="input" value={contactName} onChange={(e) => setContactName(e.target.value)} required />
                  </div>
                  <div className="form-field">
                    <label>Email</label>
                    <input className="input" type="email" value={contactEmail} onChange={(e) => setContactEmail(e.target.value)} required />
                  </div>
                  <div className="form-field">
                    <label>Message</label>
                    <textarea className="input" rows={4} value={contactMessage} onChange={(e) => setContactMessage(e.target.value)} required style={{ resize: "vertical", fontFamily: "inherit" }} />
                  </div>
                  {contactError && <p className="error-text" style={{ marginBottom: 12 }}>{contactError}</p>}
                  <button className="btn" type="submit" disabled={contactSending} style={{ width: "100%", justifyContent: "center" }}>
                    {contactSending ? "Sending…" : "Send message"}
                  </button>
                </form>
              )}
            </div>
          </Reveal>
        </section>
      </main>

      <footer className="public-footer">
        <div className="footer-inner">
          <div className="footer-brand">
            <Link to="/" className="public-brand">
              {brand.logo_url ? <img src={brand.logo_url} alt="" /> : <Rocket size={22} />}
              {brand.product_name}
            </Link>
            <p>A control panel for GitHub-based deployments, isolated environments, monitoring, backups, and project-based subscriptions — built for teams that host real customer workloads.</p>
          </div>
          <div className="footer-col">
            <h4>Product</h4>
            <a href="#how-it-works">How it works</a>
            <a href="#pricing">Pricing</a>
            <a href="#faq">FAQ</a>
            <Link to="/signup">Start a trial</Link>
          </div>
          <div className="footer-col">
            <h4>Company</h4>
            <a href="#contact">Contact</a>
            <Link to="/login">Open dashboard</Link>
          </div>
          <div className="footer-col">
            <h4>Legal</h4>
            <Link to="/terms">Terms of service</Link>
            <Link to="/privacy">Privacy policy</Link>
          </div>
          {brand.social_links.length > 0 && (
            <div className="footer-col">
              <h4>Follow us</h4>
              {brand.social_links.map((link) => (
                <a key={link.platform} href={link.url} target="_blank" rel="noreferrer" style={{ display: "flex", alignItems: "center", gap: 6 }}>
                  <Link2 size={14} />
                  {link.label}
                </a>
              ))}
            </div>
          )}
        </div>
        <div className="footer-bottom">
          <span>© {new Date().getFullYear()} {brand.product_name}. All rights reserved.</span>
          <span>Hosting for Odoo, Node, and Python apps.</span>
        </div>
      </footer>
    </div>
  );
}
