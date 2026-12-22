import {
  Activity,
  ArrowRight,
  Blocks,
  Building2,
  Check,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  Clock,
  Container,
  Cpu,
  Database,
  DatabaseBackup,
  Gauge,
  GitBranch,
  GitPullRequest,
  Globe,
  Hexagon,
  Layers,
  Link2,
  Lock,
  Mail,
  Menu,
  MessageCircle,
  Moon,
  Play,
  RefreshCw,
  Rocket,
  RotateCcw,
  Server,
  ServerCog,
  Shield,
  ShieldCheck,
  Sliders,
  Sparkles,
  Sun,
  Terminal,
  User,
  Users,
  Wifi,
  X,
  Zap,
} from "lucide-react";
import { useEffect, useMemo, useState, type FormEvent } from "react";
import { Link } from "react-router-dom";
import { ApiError } from "../api/client";
import { billing, branding } from "../api/endpoints";
import type { Plan, StackConfig } from "../api/types";
import { Reveal } from "../components/Reveal";
import { useBranding } from "../context/BrandingContext";
import { useTheme } from "../context/ThemeContext";

function GithubIcon({ size = 16 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">
      <path d="M12 .5C5.73.5.5 5.73.5 12c0 5.09 3.29 9.4 7.86 10.93.57.1.79-.25.79-.55 0-.27-.01-1.17-.02-2.12-3.2.7-3.88-1.36-3.88-1.36-.52-1.34-1.28-1.69-1.28-1.69-1.04-.72.08-.7.08-.7 1.16.08 1.77 1.19 1.77 1.19 1.03 1.77 2.7 1.26 3.36.96.1-.75.4-1.26.73-1.55-2.55-.29-5.24-1.28-5.24-5.7 0-1.26.45-2.29 1.19-3.09-.12-.29-.52-1.47.11-3.06 0 0 .97-.31 3.18 1.18a11 11 0 0 1 5.79 0c2.2-1.49 3.17-1.18 3.17-1.18.63 1.59.23 2.77.11 3.06.74.8 1.19 1.83 1.19 3.09 0 4.43-2.69 5.4-5.25 5.69.42.36.78 1.07.78 2.16 0 1.56-.01 2.82-.01 3.2 0 .31.21.66.8.55A10.51 10.51 0 0 0 23.5 12c0-6.27-5.23-11.5-11.5-11.5Z" />
    </svg>
  );
}

function formatPrice(cents: number, currency = "USD") {
  return new Intl.NumberFormat(undefined, {
    style: "currency",
    currency,
    maximumFractionDigits: 0,
  }).format(cents / 100);
}

interface StackDetail {
  id: string;
  name: string;
  subtitle: string;
  badge: string;
  icon: typeof Blocks;
  color: string;
  accentBg: string;
  tagline: string;
  features: string[];
  archFlow: { step: string; label: string; desc: string }[];
  codeSample: { file: string; code: string };
}

const STACK_DATA: Record<string, StackDetail> = {
  odoo: {
    id: "odoo",
    name: "Odoo Community & Enterprise",
    subtitle: "17 · 18 · 19 · 20",
    badge: "Specialized PaaS",
    icon: Blocks,
    color: "#9333ea",
    accentBg: "rgba(147, 51, 234, 0.12)",
    tagline: "The modern alternative to Odoo.sh with true multi-tenant branch isolation.",
    features: [
      "Automated addons paths mounting & live module upgrade on push",
      "Persistent filestore volumes with automated daily/weekly retention",
      "1-click staging refresh with automatic neutralization of emails & webhooks",
      "Dedicated or shared PostgreSQL 16 clusters with connection pooling",
      "Odoo Enterprise: pick the edition per project, the Enterprise addons are added when your app is built (bring your own subscription)",
    ],
    archFlow: [
      { step: "01", label: "Git Push", desc: "Addons detected" },
      { step: "02", label: "Safety Snapshot", desc: "Auto-backup before update" },
      { step: "03", label: "Odoo Worker", desc: "Python 3.12 + Gevent/WSGI" },
      { step: "04", label: "Filestore + DB", desc: "Isolated PostgreSQL 16" },
    ],
    codeSample: {
      file: "odoo.conf",
      code: `[options]\naddons_path = /workspace/custom_addons,/workspace/enterprise\ndata_dir = /var/lib/odoo/filestore\ndb_host = postgresql-internal\ndb_port = 5432\ndb_user = odoo_user\nlimit_time_cpu = 600\nlimit_time_real = 1200\nworkers = 4`,
    },
  },
  node: {
    id: "node",
    name: "Node.js & TypeScript",
    subtitle: "20 · 22 LTS",
    badge: "Zero-Config",
    icon: Hexagon,
    color: "#22c55e",
    accentBg: "rgba(34, 197, 94, 0.12)",
    tagline: "Ultra-fast deployments for React, Next.js, Express, NestJS, Remix, and any npm app.",
    features: [
      "Instant pnpm/npm/yarn dependency caching for sub-minute builds",
      "Standalone Next.js SSR and static asset CDN optimization",
      "Zero-downtime rolling container restarts with health check probing",
      "Built-in environment variable secret vault injected at runtime",
    ],
    archFlow: [
      { step: "01", label: "Push to Main", desc: "Detects package.json" },
      { step: "02", label: "Turbo Build", desc: "Cached node_modules" },
      { step: "03", label: "Cluster Start", desc: "Node cluster mode" },
      { step: "04", label: "Edge Proxy", desc: "TLS 1.3 + HTTP/3" },
    ],
    codeSample: {
      file: "runcify.json",
      code: `{\n  "build": "pnpm build",\n  "start": "node dist/main.js",\n  "port": 3000,\n  "health_check": "/api/health",\n  "workers": 2\n}`,
    },
  },
  django: {
    id: "django",
    name: "Django",
    subtitle: "Python · 4.2 · 5.1",
    badge: "Full-Stack Python",
    icon: Layers,
    color: "#059669",
    accentBg: "rgba(5, 150, 105, 0.12)",
    tagline: "First-class Django deployment with automated migrations and Celery.",
    features: [
      "Automated python manage.py migrate executed before container traffic cutover",
      "Managed Celery workers and Celery Beat scheduler sidecars out-of-the-box",
      "Integrated Valkey/Redis cache and PostgreSQL database provisioned in 1 click",
      "Gunicorn and Uvicorn ASGI support with WebSocket channels",
    ],
    archFlow: [
      { step: "01", label: "Git Hook", desc: "Poetry/pip resolution" },
      { step: "02", label: "DB Migration", desc: "Zero-fail migration check" },
      { step: "03", label: "Gunicorn/ASGI", desc: "Multiprocess Web Worker" },
      { step: "04", label: "Celery Pool", desc: "Background job queue" },
    ],
    codeSample: {
      file: "Procfile",
      code: `web: gunicorn config.wsgi:application --workers 4 --bind 0.0.0.0:8000\nworker: celery -A config worker -l info\nbeat: celery -A config beat -l info --scheduler django_celery_beat.schedulers:DatabaseScheduler`,
    },
  },
  fastapi: {
    id: "fastapi",
    name: "FastAPI & Async Python",
    subtitle: "High Throughput",
    badge: "Async Speed",
    icon: Zap,
    color: "#0284c7",
    accentBg: "rgba(2, 132, 199, 0.12)",
    tagline: "Blazing fast Uvicorn ASGI microservices with auto-generated OpenAPI docs.",
    features: [
      "Native async event loop with uvloop and httptools optimization",
      "Configurable auto-restart on memory thresholds",
      "Direct WebSocket clustering and background tasks",
      "Live request latency tracing and error rate metrics",
    ],
    archFlow: [
      { step: "01", label: "Git Push", desc: "Async app detected" },
      { step: "02", label: "Docker Build", desc: "Multi-stage python slim" },
      { step: "03", label: "Uvicorn ASGI", desc: "uvloop high concurrency" },
      { step: "04", label: "Live Metrics", desc: "P99 latency tracking" },
    ],
    codeSample: {
      file: "main.py",
      code: `from fastapi import FastAPI\n\napp = FastAPI(title="Payment Microservice")\n\n@app.get("/health")\nasync def health_check():\n    return {"status": "healthy", "cluster": "runcify-eu-central"}\n`,
    },
  },
  flask: {
    id: "flask",
    name: "Flask",
    subtitle: "Python microframework",
    badge: "Light Python",
    icon: Layers,
    color: "#a16207",
    accentBg: "rgba(161, 98, 7, 0.12)",
    tagline: "Small Python web apps and APIs served by Gunicorn, with a worker command for background jobs.",
    features: [
      "Gunicorn serves your app; set the start command or keep the default",
      "Optional migration command before traffic moves to the new version",
      "Worker command for background jobs next to the web process",
      "PostgreSQL, MySQL or Redis added in one click",
    ],
    archFlow: [
      { step: "01", label: "Git Push", desc: "requirements.txt found" },
      { step: "02", label: "Install", desc: "pip install in the build" },
      { step: "03", label: "Gunicorn", desc: "Web workers" },
      { step: "04", label: "Auto TLS", desc: "Free address + HTTPS" },
    ],
    codeSample: {
      file: "app.py",
      code: `from flask import Flask\n\napp = Flask(__name__)\n\n@app.get("/health")\ndef health():\n    return {"status": "ok"}\n`,
    },
  },
  dockerfile: {
    id: "dockerfile",
    name: "Any Dockerfile",
    subtitle: "Custom Containers",
    badge: "Universal PaaS",
    icon: Container,
    color: "#2563eb",
    accentBg: "rgba(37, 99, 235, 0.12)",
    tagline: "Deploy Go, Rust, Ruby, PHP, Java, or any custom Linux container seamlessly.",
    features: [
      "Full BuildKit caching with layer re-use across branch deployments",
      "Custom multi-port mapping and private internal network overlays",
      "Custom health check command and liveness probes",
      "Environment isolation with non-root security constraints",
    ],
    archFlow: [
      { step: "01", label: "Detect Dockerfile", desc: "Layered build context" },
      { step: "02", label: "BuildKit Compile", desc: "Multi-stage layer cache" },
      { step: "03", label: "Container Exec", desc: "Isolated cgroups" },
      { step: "04", label: "Auto TLS", desc: "Custom domain ready" },
    ],
    codeSample: {
      file: "Dockerfile",
      code: `FROM golang:1.22-alpine AS builder\nWORKDIR /app\nCOPY . .\nRUN go build -o server .\n\nFROM alpine:3.19\nCOPY --from=builder /app/server /server\nEXPOSE 8080\nCMD ["/server"]`,
    },
  },
};


const FEATURE_ICONS: Record<string, typeof Sparkles> = {
  git: GitBranch, backup: DatabaseBackup, terminal: Terminal, globe: Globe, shield: ShieldCheck, rocket: Rocket,
  server: Server, gauge: Gauge, database: Database, users: Users, lock: Lock, layers: Layers, sparkles: Sparkles,
};
const FEATURE_TINTS = ["tint-primary", "tint-success", "tint-warning"];

const FAQS = [
  {
    q: "How does the free trial work?",
    a: "Every project starts on a full-featured trial with all capabilities enabled — isolated production and staging environments, automated backups, and live metrics. You can connect your GitHub repositories, deploy branches, and test without entering payment details upfront.",
  },
  {
    q: "How does 1-click Staging Refresh protect our live customers?",
    a: "When refreshing staging from a production snapshot, the platform automatically sanitizes outbound communication channels: mail servers are deactivated so test emails never reach real customers, payment gateway callbacks (Stripe, PayPal) are neutralized, and sensitive production credentials are automatically rotated.",
  },
  {
    q: "What stacks and versions are supported?",
    a: "We support Odoo Community and Odoo Enterprise (17, 18, 19, 20; Enterprise needs your own Odoo subscription), Node.js (20, 22 LTS), Python (Django, FastAPI, Flask), and any application with a valid Dockerfile. Stacks, allowed database engines, and runtime parameters are managed dynamically from the platform configuration.",
  },
  {
    q: "How does the GitHub App integration work?",
    a: "We authenticate via a verified GitHub App rather than insecure personal access tokens. You select exactly which repositories the platform can access. Pushing to your tracked branch triggers an automated build, deploy, and health verification cycle.",
  },
  {
    q: "Do developers get real shell access to their containers?",
    a: "Yes. You get audited, non-root SSH access scoped directly to your application container. You can run management commands, inspect logs, and debug processes safely without risking host server stability. Every command is audit-logged.",
  },
  {
    q: "Can I connect my own custom domains and SSL?",
    a: "Yes. Point a CNAME or A record at your environment's gateway, and our platform automatically verifies DNS, issues Let's Encrypt TLS certificates with automated renewals, and enables HTTP/2 and HTTP/3 acceleration.",
  },
  {
    q: "How are backups stored and recovered?",
    a: "Backups follow an automated Grandfather-Father-Son retention policy (daily and weekly snapshots). You can download raw backups, restore them to staging for testing, or execute an OTP-protected restore to production.",
  },
  {
    q: "Can I invite team members with restricted permissions?",
    a: "Yes. Projects support granular Role-Based Access Control (RBAC). You can invite collaborators as Admin, Developer, Tester, or Billing Viewer — scoped specifically to individual projects rather than your entire account.",
  },
];

export function HomePage() {
  const brand = useBranding();
  const { theme, setTheme } = useTheme();

  const [stacks, setStacks] = useState<StackConfig[] | null>(null);
  const [plans, setPlans] = useState<Plan[] | null>(null);
  const [pricingPeriod, setPricingPeriod] = useState<"monthly" | "annual">("monthly");
  const [activeStackId, setActiveStackId] = useState<string>("odoo");
  const [consoleTab, setConsoleTab] = useState<"deploy" | "metrics" | "shell" | "tree">("deploy");

  // Terminal Simulator State
  const [deployStep, setDeployStep] = useState(4);
  const [shellCommand, setShellCommand] = useState("uptime");

  // Staging Refresh Simulator State
  const [refreshState, setRefreshState] = useState<"idle" | "running" | "complete">("idle");
  const [refreshProgress, setRefreshProgress] = useState(0);

  // Dynamic Pricing Calculator State
  const [calcPlanId, setCalcPlanId] = useState("");
  const [calcStaging, setCalcStaging] = useState(1);
  const [calcRam, setCalcRam] = useState(2);
  const [calcStorage, setCalcStorage] = useState(20);

  // Accordion & UI state
  const [openFaq, setOpenFaq] = useState<number | null>(0);
  const [scrolled, setScrolled] = useState(false);
  const [mobileNavOpen, setMobileNavOpen] = useState(false);

  // Contact form
  const [contactSent, setContactSent] = useState(false);
  const [contactSending, setContactSending] = useState(false);
  const [contactName, setContactName] = useState("");
  const [contactEmail, setContactEmail] = useState("");
  const [contactMessage, setContactMessage] = useState("");
  const [contactError, setContactError] = useState("");

  useEffect(() => {
    branding
      .stacks()
      .then((res) => setStacks(res.results))
      .catch(() => setStacks([]));
    billing
      .listPlans()
      .then((res) => setPlans(res.results))
      .catch(() => setPlans([]));
  }, []);

  useEffect(() => {
    const onScroll = () => setScrolled(window.scrollY > 12);
    onScroll();
    window.addEventListener("scroll", onScroll, { passive: true });
    return () => window.removeEventListener("scroll", onScroll);
  }, []);

  const isDark =
    theme === "dark" ||
    (theme === "system" &&
      typeof window !== "undefined" &&
      window.matchMedia?.("(prefers-color-scheme: dark)").matches);

  const activeStack = STACK_DATA[activeStackId] || STACK_DATA.odoo;

  const runRefreshSimulation = () => {
    if (refreshState === "running") return;
    setRefreshState("running");
    setRefreshProgress(10);
    setTimeout(() => setRefreshProgress(35), 700);
    setTimeout(() => setRefreshProgress(70), 1500);
    setTimeout(() => setRefreshProgress(90), 2200);
    setTimeout(() => {
      setRefreshProgress(100);
      setRefreshState("complete");
    }, 2800);
  };

  const replayDeploy = () => {
    setDeployStep(0);
    setTimeout(() => setDeployStep(1), 500);
    setTimeout(() => setDeployStep(2), 1200);
    setTimeout(() => setDeployStep(3), 2000);
    setTimeout(() => setDeployStep(4), 2800);
  };

  // Pricing calculation: every number comes from the plan the operator set up (and the unit prices behind it), nothing is hard-coded.
  const calcPlan = useMemo(() => (plans && plans.length ? plans.find((p) => p.id === calcPlanId) ?? plans[0] : null), [plans, calcPlanId]);
  const currencySymbol = useMemo(() => {
    const code = calcPlan?.currency_code || "USD";
    try {
      return (0).toLocaleString("en", { style: "currency", currency: code, maximumFractionDigits: 0 }).replace(/[\d\s.,]/g, "") || code;
    } catch {
      return code;
    }
  }, [calcPlan]);
  const calcMax = useMemo(
    () => ({
      staging: Math.min(5, calcPlan?.max_extra_staging_count ?? 0),
      ram: Math.min(16, calcPlan?.max_extra_ram_gb ?? 0),
      storage: Math.min(200, calcPlan?.max_extra_storage_gb ?? 0),
    }),
    [calcPlan]
  );
  const calculatedTotal = useMemo(() => {
    if (!calcPlan) return 0;
    const annual = pricingPeriod === "annual";
    // Yearly add-on prices follow the plan's own yearly/monthly ratio.
    const ratio = calcPlan.price_monthly_cents > 0 ? calcPlan.price_annual_cents / calcPlan.price_monthly_cents : 1;
    const scale = annual ? ratio : 1;
    const base = annual ? calcPlan.price_annual_cents : calcPlan.price_monthly_cents;
    const staging = Math.min(calcStaging, calcMax.staging) * calcPlan.extra_staging_monthly_cents * scale;
    const ram = Math.min(calcRam, calcMax.ram) * calcPlan.extra_ram_gb_monthly_cents * scale;
    const storage = Math.min(calcStorage, calcMax.storage) * calcPlan.extra_storage_gb_monthly_cents * scale;
    return (base + staging + ram + storage) / 100;
  }, [calcPlan, pricingPeriod, calcStaging, calcRam, calcStorage, calcMax]);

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

  // Dynamic branding name from Django admin
  const productName = brand.product_name || "Runcify";

  return (
    <div className="public-page">
      {/* Background Animated Gradient Mesh */}
      <div className="public-ambient-glow" aria-hidden="true">
        <div className="glow-orb orb-primary" />
        <div className="glow-orb orb-secondary" />
        <div className="glow-orb orb-accent" />
      </div>

      {/* Floating Navbar */}
      <header className={`public-nav-outer ${scrolled ? "scrolled" : ""}`}>
        <div className="public-nav">
          <Link to="/" className="public-brand">
            {brand.logo_url ? (
              <img src={brand.logo_url} alt={productName} />
            ) : (
              <div className="brand-logo-icon">
                <Rocket size={18} />
              </div>
            )}
            <span className="brand-name-text">{productName}</span>
          </Link>

          <nav className="public-nav-links">
            <a href="#how-it-works">How it works</a>
            <a href="#stacks">Stacks</a>
            <a href="#staging-refresh">Staging Refresh</a>
            <a href="#features">Features</a>
            {brand.comparison.rows.length > 0 && <a href="#comparison">Compare</a>}
            <a href="#pricing">Pricing</a>
            <a href="#faq">FAQ</a>
          </nav>

          <div className="public-actions">
            <button
              className="theme-toggle desktop-theme-toggle"
              title={isDark ? "Switch to light mode" : "Switch to dark mode"}
              onClick={() => setTheme(isDark ? "light" : "dark")}
              aria-label="Toggle theme"
            >
              {isDark ? <Sun size={15} /> : <Moon size={15} />}
            </button>
            <Link to="/login" className="btn btn-secondary btn-sm">
              Log in
            </Link>
            <Link to="/signup" className="btn btn-sm btn-primary-glow">
              <span>Start free trial</span>
              <ArrowRight size={14} />
            </Link>
          </div>

          <div className="mobile-header-controls">
            <button
              className="theme-toggle mobile-theme-toggle"
              title={isDark ? "Switch to light mode" : "Switch to dark mode"}
              onClick={() => setTheme(isDark ? "light" : "dark")}
              aria-label="Toggle theme"
            >
              {isDark ? <Sun size={15} /> : <Moon size={15} />}
            </button>
            <button
              className="public-nav-burger"
              aria-label="Toggle menu"
              onClick={() => setMobileNavOpen((v) => !v)}
            >
              {mobileNavOpen ? <X size={20} /> : <Menu size={20} />}
            </button>
          </div>
        </div>

        {mobileNavOpen && (
          <div className="public-nav-mobile">
            <a href="#how-it-works" onClick={() => setMobileNavOpen(false)}>
              How it works
            </a>
            <a href="#stacks" onClick={() => setMobileNavOpen(false)}>
              Supported Stacks
            </a>
            <a href="#staging-refresh" onClick={() => setMobileNavOpen(false)}>
              Safe Staging Refresh
            </a>
            <a href="#features" onClick={() => setMobileNavOpen(false)}>
              Features
            </a>
            {brand.comparison.rows.length > 0 && (
              <a href="#comparison" onClick={() => setMobileNavOpen(false)}>
                Platform Comparison
              </a>
            )}
            <a href="#pricing" onClick={() => setMobileNavOpen(false)}>
              Pricing &amp; Calculator
            </a>
            <a href="#faq" onClick={() => setMobileNavOpen(false)}>
              FAQ
            </a>
            <a href="#contact" onClick={() => setMobileNavOpen(false)}>
              Contact
            </a>
            <div className="public-nav-mobile-actions">
              <Link to="/login" className="btn btn-secondary btn-sm" style={{ flex: 1 }}>
                Log in
              </Link>
              <Link to="/signup" className="btn btn-sm btn-primary-glow" style={{ flex: 1 }}>
                Start free trial
              </Link>
            </div>
          </div>
        )}
      </header>

      <main className="public-main">
        {/* ================= HERO SECTION ================= */}
        <section className="public-hero">
          <div className="hero-left-content">
            <Reveal>
              <div className="hero-kicker-pill">
                <span className="kicker-pulse-dot" />
                <span className="kicker-text">
                  <strong>{productName}</strong> • High-Performance Developer PaaS
                </span>
                <ChevronRight size={13} className="kicker-arrow" />
              </div>
            </Reveal>

            <Reveal delay={60}>
              <h1 className="hero-headline">
                {brand.hero_title ? (
                  brand.hero_title
                ) : (
                  <>
                    Deploy <span className="text-gradient">Odoo, Node.js &amp; Python Apps</span> with Push-to-Git Simplicity
                  </>
                )}
              </h1>
            </Reveal>

            <Reveal delay={120}>
              <p className="hero-subtext">
                {brand.hero_subtitle ? brand.hero_subtitle : <>Connect your GitHub repository and orchestrate <strong>Odoo (17·18·19·20)</strong>, <strong>Node.js (React·Next·Express·Nest & any npm app)</strong>, <strong>Python (Django·FastAPI·Flask)</strong>, or <strong>Docker</strong> applications with automated backups, isolated staging environments with email neutralization, real-time telemetry, and zero DevOps friction.</>}
              </p>
            </Reveal>

            <Reveal delay={180}>
              <div className="public-cta">
                <Link to="/signup" className="btn btn-lg btn-primary-glow">
                  <span>Start {brand.trial_days}-Day Free Trial</span>
                  <ArrowRight size={16} />
                </Link>
                <a href="#how-it-works" className="btn btn-lg btn-secondary">
                  <Play size={15} />
                  <span>How It Works</span>
                </a>
              </div>
              <div className="hero-trust-badges">
                <div className="trust-badge-item">
                  <CheckCircle2 size={14} /> No credit card needed
                </div>
                <div className="trust-badge-item">
                  <CheckCircle2 size={14} /> Instant automated provisioning
                </div>
                <div className="trust-badge-item">
                  <CheckCircle2 size={14} /> Verified GitHub App integration
                </div>
              </div>
              <div className="hero-stats-row">
                <div className="hero-stat-box">
                  <span className="stat-val">2 envs</span>
                  <span className="stat-lbl">Production + Staging</span>
                </div>
                <div className="hero-stat-box">
                  <span className="stat-val">Daily</span>
                  <span className="stat-lbl">Automatic Backups</span>
                </div>
                <div className="hero-stat-box">
                  <span className="stat-val">1-Click</span>
                  <span className="stat-lbl">Staging Refresh</span>
                </div>
              </div>
            </Reveal>
          </div>

          {/* ================= HERO INTERACTIVE CONSOLE ================= */}
          <div className="hero-right-content">
            <Reveal delay={150} className="hero-console-container" id="demo-console">
              <div className="public-console-window">
                {/* Window Bar */}
              <div className="console-window-bar">
                <div className="window-dots">
                  <span className="dot dot-close" />
                  <span className="dot dot-min" />
                  <span className="dot dot-expand" />
                </div>
                <div className="console-tabs-bar">
                  <button
                    className={`console-tab-btn ${consoleTab === "deploy" ? "active" : ""}`}
                    onClick={() => setConsoleTab("deploy")}
                  >
                    <Rocket size={13} />
                    <span>Deploy Pipeline</span>
                  </button>
                  <button
                    className={`console-tab-btn ${consoleTab === "metrics" ? "active" : ""}`}
                    onClick={() => setConsoleTab("metrics")}
                  >
                    <Gauge size={13} />
                    <span>Live Metrics</span>
                  </button>
                  <button
                    className={`console-tab-btn ${consoleTab === "shell" ? "active" : ""}`}
                    onClick={() => setConsoleTab("shell")}
                  >
                    <Terminal size={13} />
                    <span>Restricted Shell</span>
                  </button>
                  <button
                    className={`console-tab-btn ${consoleTab === "tree" ? "active" : ""}`}
                    onClick={() => setConsoleTab("tree")}
                  >
                    <GitBranch size={13} />
                    <span>Branches</span>
                  </button>
                </div>
              </div>

              {/* Console Body */}
              <div className="console-body">
                {consoleTab === "deploy" && (
                  <div className="console-deploy-view">
                    <div className="terminal-header-action">
                      <span className="terminal-status-tag">
                        <span className="status-dot running" /> Production Deploy #8f42d1a
                      </span>
                      <button className="terminal-replay-btn" onClick={replayDeploy} title="Replay deploy pipeline">
                        <RotateCcw size={12} /> Replay
                      </button>
                    </div>

                    <div className="terminal-lines">
                      <div className="term-line prompt-line">
                        <span className="term-prompt">$</span>
                        <span className="term-cmd">git push origin main</span>
                        <span className="term-badge">GitHub App Webhook</span>
                      </div>

                      {deployStep >= 1 && (
                        <div className="term-line success-line animate-in">
                          <span className="term-icon">✓</span>
                          <span className="term-msg">
                            [build] Detected <strong>Odoo 18.0</strong> · Python 3.12 · PostgreSQL 16
                          </span>
                          <span className="term-time">0.8s</span>
                        </div>
                      )}

                      {deployStep >= 2 && (
                        <div className="term-line success-line animate-in">
                          <span className="term-icon">✓</span>
                          <span className="term-msg">
                            [snapshot] Pre-deployment automated backup <strong>#bk_7721</strong> secured
                          </span>
                          <span className="term-time">2.1s</span>
                        </div>
                      )}

                      {deployStep >= 3 && (
                        <div className="term-line success-line animate-in">
                          <span className="term-icon">✓</span>
                          <span className="term-msg">
                            [deploy] Rolling container swap completed with 0 downtime
                          </span>
                          <span className="term-time">4.4s</span>
                        </div>
                      )}

                      {deployStep >= 4 && (
                        <>
                          <div className="term-line success-line animate-in">
                            <span className="term-icon">✓</span>
                            <span className="term-msg">
                              [health] GET <strong>/web/health</strong> → 200 OK (36ms response)
                            </span>
                            <span className="term-time">0.3s</span>
                          </div>
                          <div className="term-line highlight-line animate-in">
                            <span className="term-icon">🚀</span>
                            <span className="term-msg">
                              Live at: <span className="term-url">https://app.{brand.default_environment_domain || "yourdomain.com"}</span>
                            </span>
                            <span className="term-badge ssl-badge">SSL Active</span>
                          </div>
                        </>
                      )}
                    </div>
                  </div>
                )}

                {consoleTab === "metrics" && (
                  <div className="console-metrics-view">
                    <div className="metrics-summary-grid">
                      <div className="metric-stat-card">
                        <div className="metric-stat-title">
                          <Cpu size={14} /> CPU Usage
                        </div>
                        <div className="metric-stat-val">28%</div>
                        <div className="metric-stat-sub">1.2 vCPU alloc</div>
                      </div>
                      <div className="metric-stat-card">
                        <div className="metric-stat-title">
                          <Activity size={14} /> Memory
                        </div>
                        <div className="metric-stat-val">1.4 GB</div>
                        <div className="metric-stat-sub">of 4.0 GB total</div>
                      </div>
                      <div className="metric-stat-card">
                        <div className="metric-stat-title">
                          <Wifi size={14} /> Throughput
                        </div>
                        <div className="metric-stat-val">1,480</div>
                        <div className="metric-stat-sub">requests / min</div>
                      </div>
                      <div className="metric-stat-card">
                        <div className="metric-stat-title">
                          <Clock size={14} /> P99 Latency
                        </div>
                        <div className="metric-stat-val success-val">42 ms</div>
                        <div className="metric-stat-sub">99.99% uptime</div>
                      </div>
                    </div>

                    {/* Dynamic SVG Sparkline Graph */}
                    <div className="metrics-chart-box">
                      <div className="chart-header">
                        <span>Cluster Request Traffic (Last 1 Hour)</span>
                        <span className="live-pill">LIVE 1s</span>
                      </div>
                      <svg className="sparkline-svg" viewBox="0 0 400 90">
                        <defs>
                          <linearGradient id="chartGrad" x1="0" y1="0" x2="0" y2="1">
                            <stop offset="0%" stopColor="var(--brand)" stopOpacity="0.45" />
                            <stop offset="100%" stopColor="var(--brand)" stopOpacity="0.0" />
                          </linearGradient>
                        </defs>
                        <path
                          d="M 0,70 Q 30,55 60,62 T 120,40 T 180,48 T 240,25 T 300,35 T 360,15 T 400,22 L 400,90 L 0,90 Z"
                          fill="url(#chartGrad)"
                        />
                        <path
                          d="M 0,70 Q 30,55 60,62 T 120,40 T 180,48 T 240,25 T 300,35 T 360,15 T 400,22"
                          fill="none"
                          stroke="var(--brand)"
                          strokeWidth="2.5"
                        />
                        <circle cx="360" cy="15" r="4" fill="var(--brand)" className="pulse-circle" />
                      </svg>
                    </div>
                  </div>
                )}

                {consoleTab === "shell" && (
                  <div className="console-shell-view">
                    <div className="shell-helper-bar">
                      <span className="shell-title">
                        <Lock size={12} /> Restricted Environment Shell (Non-Root, Audited)
                      </span>
                      <div className="quick-commands">
                        <button
                          className={`quick-cmd-chip ${shellCommand === "uptime" ? "active" : ""}`}
                          onClick={() => setShellCommand("uptime")}
                        >
                          uptime
                        </button>
                        <button
                          className={`quick-cmd-chip ${shellCommand === "version" ? "active" : ""}`}
                          onClick={() => setShellCommand("version")}
                        >
                          odoo-bin --version
                        </button>
                        <button
                          className={`quick-cmd-chip ${shellCommand === "df" ? "active" : ""}`}
                          onClick={() => setShellCommand("df")}
                        >
                          df -h
                        </button>
                      </div>
                    </div>

                    <div className="shell-output">
                      <div className="shell-line">
                        <span className="prompt-user">app-user@env-prod-01:~$</span> {shellCommand === "uptime" ? "uptime" : shellCommand === "version" ? "python3 /workspace/odoo-bin --version" : "df -h /var/lib/odoo/filestore"}
                      </div>
                      {shellCommand === "uptime" && (
                        <div className="shell-result">
                          11:34:02 up 48 days, 3:14, 1 user, load average: 0.28, 0.34, 0.40
                        </div>
                      )}
                      {shellCommand === "version" && (
                        <div className="shell-result">
                          Odoo Server 18.0-20260901 (Community or Enterprise)
                          <br />
                          Python 3.12.3 (main, Apr 10 2026, 02:45:00) [GCC 13.2.0]
                        </div>
                      )}
                      {shellCommand === "df" && (
                        <div className="shell-result">
                          Filesystem      Size  Used Avail Use% Mounted on
                          <br />
                          /dev/nvme0n1p1  100G   24G   76G  24% /var/lib/odoo/filestore
                        </div>
                      )}
                      <div className="shell-line cursor-line">
                        <span className="prompt-user">app-user@env-prod-01:~$</span> <span className="blinking-cursor">█</span>
                      </div>
                    </div>
                  </div>
                )}

                {consoleTab === "tree" && (
                  <div className="console-tree-view">
                    <div className="tree-group-label">Production Environment</div>
                    <div className="tree-node selected">
                      <div className="tree-node-left">
                        <span className="env-status-dot running" />
                        <GitBranch size={14} />
                        <strong>main</strong>
                      </div>
                      <div className="tree-node-right">
                        <span>app.{brand.default_environment_domain || "yourdomain.com"}</span>
                        <span className="status-pill active">Protected</span>
                      </div>
                    </div>

                    <div className="tree-group-label">Staging Environment</div>
                    <div className="tree-node">
                      <div className="tree-node-left">
                        <span className="env-status-dot running" />
                        <GitBranch size={14} />
                        <strong>staging</strong>
                      </div>
                      <div className="tree-node-right">
                        <span>staging.{brand.default_environment_domain || "yourdomain.com"}</span>
                        <span className="status-pill info">Auto-Neutralized</span>
                      </div>
                    </div>

                    <div className="tree-group-label">Feature Previews (Ephemeral)</div>
                    <div className="tree-node">
                      <div className="tree-node-left">
                        <span className="env-status-dot provisioning" />
                        <GitPullRequest size={14} />
                        <strong>pr-42/payment-v2</strong>
                      </div>
                      <div className="tree-node-right">
                        <span>pr-42.preview.{brand.default_environment_domain || "yourdomain.com"}</span>
                        <span className="status-pill warning">Dev Branch</span>
                      </div>
                    </div>
                  </div>
                )}
              </div>
            </div>
          </Reveal>

          <Reveal delay={200}>
            <div className="hero-quick-features">
              <div className="hero-feature-mini">
                <div className="hero-feature-mini-icon">
                  <Blocks size={15} />
                </div>
                <span>Odoo 17·18·19·20 Native Engine</span>
              </div>
              <div className="hero-feature-mini">
                <div className="hero-feature-mini-icon">
                  <Layers size={15} />
                </div>
                <span>Node.js · React · Next · Express & more</span>
              </div>
              <div className="hero-feature-mini">
                <div className="hero-feature-mini-icon">
                  <Cpu size={15} />
                </div>
                <span>Django · FastAPI · Flask</span>
              </div>
              <div className="hero-feature-mini">
                <div className="hero-feature-mini-icon">
                  <Container size={15} />
                </div>
                <span>Dockerfile · Any Linux Container</span>
              </div>
              <div className="hero-feature-mini">
                <div className="hero-feature-mini-icon">
                  <RefreshCw size={15} />
                </div>
                <span>1-Click Staging Refresh</span>
              </div>
              <div className="hero-feature-mini">
                <div className="hero-feature-mini-icon">
                  <DatabaseBackup size={15} />
                </div>
                <span>Grandfather Backups</span>
              </div>
              <div className="hero-feature-mini">
                <div className="hero-feature-mini-icon">
                  <Terminal size={15} />
                </div>
                <span>Audited Non-Root SSH</span>
              </div>
            </div>
          </Reveal>
        </div>
      </section>

        {/* ================= STACK STRIP TICKER ================= */}
        <Reveal>
          <div className="stack-strip-wrapper">
            <span className="strip-kicker">Native Multi-Stack Support:</span>
            <div className="stack-strip">
              {(stacks && stacks.length > 0
                ? stacks.filter((s) => s.is_active)
                : [
                    { stack: "odoo", label: "Odoo", subtitle: "17 · 18 · 19 · 20", versions: [], is_active: true },
                    { stack: "node", label: "Node.js", subtitle: "React · Next · Express · Nest & more", versions: [], is_active: true },
                    { stack: "python_django", label: "Django", subtitle: "Celery & Postgres", versions: [], is_active: true },
                    { stack: "python_fastapi", label: "FastAPI", subtitle: "High-Throughput ASGI", versions: [], is_active: true },
                    { stack: "python_flask", label: "Flask", subtitle: "Lightweight Services", versions: [], is_active: true },
                    { stack: "dockerfile", label: "Dockerfile", subtitle: "Any Linux Container", versions: [], is_active: true },
                  ]
              ).map((s) => (
                <button
                  type="button"
                  key={s.stack}
                  className={`stack-chip ${activeStackId === s.stack ? "active" : ""}`}
                  onClick={() => {
                    const mapped = s.stack.replace("python_", "");
                    setActiveStackId(mapped in STACK_DATA ? mapped : "odoo");
                  }}
                >
                  <span className="stack-chip-label">{s.label}</span>
                  {(s.subtitle || s.versions?.length > 0) && (
                    <span className="stack-versions">{s.subtitle || s.versions.join(" · ")}</span>
                  )}
                </button>
              ))}
            </div>
          </div>
        </Reveal>

        {/* ================= HOW IT WORKS SECTION ================= */}
        <section id="how-it-works" className="public-section alt">
          <Reveal>
            <div className="public-section-head">
              <div className="public-kicker">
                <Zap size={14} />
                3-Step Automation
              </div>
              <h2>How {productName} Works in 3 Simple Steps</h2>
              <p>
                From your local machine to zero-downtime production without managing servers, Dockerfiles, or SSL certificates.
              </p>
            </div>
          </Reveal>

          <Reveal delay={100}>
            <div className="how-it-works-grid">
              <div className="how-step-card">
                <div className="step-num-badge">01</div>
                <div className="step-icon-wrapper">
                  <Blocks size={24} />
                </div>
                <h3>Choose Framework &amp; Database</h3>
                <p>
                  Select your stack (Odoo, Node.js, Django, FastAPI, Flask, or Dockerfile), runtime version, and isolated database engine (PostgreSQL, Valkey/Redis).
                </p>
                <div className="step-tag-strip">
                  <span>Multi-Stack Support</span>
                  <span>Isolated Database</span>
                </div>
              </div>

              <div className="how-step-card">
                <div className="step-num-badge">02</div>
                <div className="step-icon-wrapper">
                  <GitBranch size={24} />
                </div>
                <h3>Connect Repo &amp; Select Plan</h3>
                <p>
                  Connect your GitHub repository or create a new repo automatically. Pick your server plan with a 7-day unrestricted free trial.
                </p>
                <div className="step-tag-strip">
                  <span>GitHub App Sync</span>
                  <span>7-Day Free Trial</span>
                </div>
              </div>

              <div className="how-step-card">
                <div className="step-num-badge">03</div>
                <div className="step-icon-wrapper">
                  <Rocket size={24} />
                </div>
                <h3>Deploy &amp; Launch Staging</h3>
                <p>
                  {productName} provisions isolated containers, sets up automatic SSL certificates, runs migrations, and launches your production and staging environments instantly.
                </p>
                <div className="step-tag-strip">
                  <span>Zero-Downtime Deploy</span>
                  <span>Auto SSL &amp; Staging</span>
                </div>
              </div>
            </div>
          </Reveal>
        </section>

        {/* ================= INTERACTIVE STACK EXPLORER ================= */}
        <section id="stacks" className="public-section">
          <Reveal>
            <div className="public-section-head">
              <div className="public-kicker">
                <Layers size={14} />
                Architecture Superpowers
              </div>
              <h2>Engineered specifically for your chosen runtime</h2>
              <p>
                Unlike generic hosters that treat every app like a black box, {productName} understands your framework's filestore, database migrations, workers, and deployment lifecycle.
              </p>
            </div>
          </Reveal>

          {/* Stack Tab Selector */}
          <div className="stack-tabs-row">
            {Object.values(STACK_DATA).map((s) => {
              const Icon = s.icon;
              return (
                <button
                  key={s.id}
                  className={`stack-selector-card ${activeStackId === s.id ? "active" : ""}`}
                  onClick={() => setActiveStackId(s.id)}
                >
                  <div className="stack-selector-icon" style={{ color: s.color, background: s.accentBg }}>
                    <Icon size={20} />
                  </div>
                  <div className="stack-selector-meta">
                    <span className="stack-selector-title">{s.name.split(" ")[0]}</span>
                    <span className="stack-selector-sub">{s.subtitle}</span>
                  </div>
                </button>
              );
            })}
          </div>

          {/* Active Stack Showcase Card */}
          <Reveal className="stack-showcase-panel">
            <div className="stack-showcase-grid">
              <div className="stack-showcase-info">
                <div className="stack-badge-tag">{activeStack.badge}</div>
                <h3>{activeStack.name}</h3>
                <p className="stack-tagline">{activeStack.tagline}</p>

                <ul className="stack-features-list">
                  {activeStack.features.map((feat) => (
                    <li key={feat}>
                      <CheckCircle2 size={16} className="text-success" />
                      <span>{feat}</span>
                    </li>
                  ))}
                </ul>

                {/* Architecture Pipeline Flow */}
                <div className="stack-arch-flow">
                  <div className="flow-title">
                    <Server size={13} /> Orchestration Pipeline:
                  </div>
                  <div className="flow-steps-grid">
                    {activeStack.archFlow.map((st, idx) => (
                      <div key={st.step} className="flow-step-box">
                        <span className="step-num">{st.step}</span>
                        <strong>{st.label}</strong>
                        <small>{st.desc}</small>
                        {idx < activeStack.archFlow.length - 1 && <ChevronRight size={14} className="step-arrow" />}
                      </div>
                    ))}
                  </div>
                </div>
              </div>

              {/* Code / Config Preview */}
              <div className="stack-code-preview">
                <div className="code-box-header">
                  <div className="code-dots">
                    <span />
                    <span />
                    <span />
                  </div>
                  <span className="code-filename">{activeStack.codeSample.file}</span>
                  <span className="code-lang">Auto-generated config</span>
                </div>
                <pre className="code-content">
                  <code>{activeStack.codeSample.code}</code>
                </pre>
              </div>
            </div>
          </Reveal>
        </section>

        {/* ================= ODOO EDITIONS ================= */}
        <section id="odoo-editions" className="public-section">
          <Reveal>
            <div className="public-section-head">
              <span className="public-kicker">Odoo</span>
              <h2>Community or Enterprise. You choose per project.</h2>
              <p>Both run the same way: Git in, a live ERP out, with staging and backups included.</p>
            </div>
          </Reveal>
          <div className="edition-cards">
            <Reveal className="edition-card">
              <h3>Odoo Community</h3>
              <p className="muted">The free edition.</p>
              <ul>
                <li>Versions 17, 18, 19 and 20</li>
                <li>Your custom addons straight from Git</li>
                <li>PostgreSQL, filestore and websockets set up for you</li>
                <li>Staging copies with emails and scheduled jobs switched off</li>
              </ul>
            </Reveal>
            <Reveal delay={90} className="edition-card featured">
              <h3>Odoo Enterprise</h3>
              <p className="muted">Everything in Community, plus the Enterprise addons.</p>
              <ul>
                <li>The Enterprise addons for your version are added when your app is built</li>
                <li>Use our source, or bring your own private addons repository</li>
                <li>You bring your own Odoo Enterprise subscription</li>
                <li>Backups and restores are checked, so Community data can never land in an Enterprise project, or the reverse</li>
              </ul>
            </Reveal>
          </div>
        </section>

        {/* ================= PYTHON, NODE AND YOUR OWN DOCKERFILE ================= */}
        <section id="own-stack" className="public-section alt">
          <Reveal>
            <div className="public-section-head">
              <span className="public-kicker">Your stack</span>
              <h2>Django, Flask, FastAPI, Node, or your own Dockerfile.</h2>
              <p>Pick a ready-made recipe, or take full control. Either way you get staging, backups, logs and a shell.</p>
            </div>
          </Reveal>
          <div className="edition-cards three">
            <Reveal className="edition-card">
              <h3>Django, Flask and FastAPI</h3>
              <p className="muted">Python 3.12 and 3.13, Django 4.2 to 5.2.</p>
              <ul>
                <li>Gunicorn or Uvicorn start command, ready to edit</li>
                <li>Runs <code>manage.py migrate</code> on every deploy</li>
                <li>Separate worker and scheduler commands, for Celery and beat</li>
                <li>PostgreSQL, MySQL, MariaDB, MongoDB or Valkey next to the app</li>
              </ul>
            </Reveal>
            <Reveal delay={80} className="edition-card">
              <h3>Node.js</h3>
              <p className="muted">Node 18, 20 and 22. React, Next, Express, Nest, any npm app.</p>
              <ul>
                <li>Install, build and start commands detected from your repo</li>
                <li>Static sites are built and served on their own, no server code needed</li>
                <li>Monorepo friendly: set the root directory</li>
                <li>Environment variables and secrets, kept encrypted</li>
              </ul>
            </Reveal>
            <Reveal delay={160} className="edition-card featured">
              <h3>Your own Dockerfile</h3>
              <p className="muted">Any Linux container, any language.</p>
              <ul>
                <li>Choose the Dockerfile path and the build context</li>
                <li>Set the port and a health check path: a new version must answer before traffic moves</li>
                <li>A persistent <code>/data</code> volume survives every deploy</li>
                <li>Private repositories through the GitHub App, no keys to paste</li>
              </ul>
            </Reveal>
          </div>
        </section>

        {/* ================= 1-CLICK STAGING REFRESH (KILLER FEATURE) ================= */}
        <section id="staging-refresh" className="public-section alt">
          <Reveal>
            <div className="public-section-head">
              <div className="public-kicker">
                <ShieldCheck size={14} />
                Odoo &amp; Enterprise Safety
              </div>
              <h2>1-Click Staging Refresh with Outbound Neutralization</h2>
              <p>
                Refresh staging with fresh production data in seconds — without the nightmare of test emails firing to real customers or sandbox orders hitting live payment gateways.
              </p>
            </div>
          </Reveal>

          <Reveal className="staging-refresh-showcase">
            <div className="staging-refresh-grid">
              <div className="staging-explainer">
                <h3>Zero-Risk Staging Synchronization</h3>
                <p>
                  On conventional hosting, copying a production database to test a new module or release can trigger disastrous outbound communications. {productName}&apos;s staging engine neutralizes your environment at the database level before containers boot:
                </p>

                <div className="safety-points">
                  <div className="safety-point-card">
                    <div className="safety-icon-wrapper danger-bg">
                      <Mail size={16} />
                    </div>
                    <div>
                      <h4>Outgoing Mail Servers Deactivated</h4>
                      <p>All SMTP and mail.server records disabled so customers never receive test emails.</p>
                    </div>
                  </div>

                  <div className="safety-point-card">
                    <div className="safety-icon-wrapper warning-bg">
                      <Lock size={16} />
                    </div>
                    <div>
                      <h4>Payment Gateways &amp; Webhooks Neutralized</h4>
                      <p>Stripe, PayPal, and delivery API callbacks switched to mocked sandbox keys.</p>
                    </div>
                  </div>

                  <div className="safety-point-card">
                    <div className="safety-icon-wrapper success-bg">
                      <DatabaseBackup size={16} />
                    </div>
                    <div>
                      <h4>Filestore Attached &amp; Deduplicated</h4>
                      <p>Document attachments and assets mapped instantly with copy-on-write storage.</p>
                    </div>
                  </div>
                </div>

                <div className="staging-action-row">
                  <button
                    className="btn btn-primary-glow"
                    onClick={runRefreshSimulation}
                    disabled={refreshState === "running"}
                  >
                    <RefreshCw size={15} className={refreshState === "running" ? "spin" : ""} />
                    <span>{refreshState === "running" ? "Simulating Refresh..." : "Simulate 1-Click Refresh"}</span>
                  </button>
                  {refreshState === "complete" && (
                    <span className="refresh-complete-msg">
                      <CheckCircle2 size={16} /> Refresh completed safely in 2.8s!
                    </span>
                  )}
                </div>
              </div>

              {/* Interactive Simulation Visualizer */}
              <div className="staging-interactive-visual">
                <div className="simulation-top-bar">
                  <span>Staging Neutralization Engine</span>
                  <span className="badge-running">{refreshState === "running" ? "PROCESSING" : "READY"}</span>
                </div>

                <div className="simulation-nodes-flow">
                  {/* Production Node */}
                  <div className="sim-node">
                    <div className="sim-node-header">
                      <Server size={14} /> Production Cluster
                    </div>
                    <div className="sim-node-body">
                      <div>Database: <strong>app_prod_db</strong> (4.2 GB)</div>
                      <div>Filestore: <strong>/var/odoo/filestore</strong></div>
                      <span className="live-pill">SOURCE</span>
                    </div>
                  </div>

                  {/* Transfer Pipeline */}
                  <div className="sim-transfer-track">
                    <div
                      className="sim-transfer-bar"
                      style={{ height: `${refreshProgress}%` }}
                    />
                    <div className="sim-step-indicators">
                      <div className={`step-dot ${refreshProgress >= 30 ? "done" : ""}`}>1. Snapshot</div>
                      <div className={`step-dot ${refreshProgress >= 65 ? "done" : ""}`}>2. Neutralize SMTP</div>
                      <div className={`step-dot ${refreshProgress >= 90 ? "done" : ""}`}>3. Rotate API Keys</div>
                    </div>
                  </div>

                  {/* Staging Node */}
                  <div className="sim-node staging-target">
                    <div className="sim-node-header">
                      <Database size={14} /> Staging Sandbox
                    </div>
                    <div className="sim-node-body">
                      <div>Database: <strong>staging_sanitized_db</strong></div>
                      <div className="status-tag success">Outbound Disabled ✓</div>
                      <div className="status-tag success">Webhooks Neutralized ✓</div>
                    </div>
                  </div>
                </div>
              </div>
            </div>
          </Reveal>
        </section>

        {/* ================= BENTO GRID FEATURES ================= */}
        <section id="features" className="public-section">
          <Reveal>
            <div className="public-section-head">
              <div className="public-kicker">
                <Sparkles size={14} />
                Platform Superpowers
              </div>
              <h2>Everything developers and agencies need in one panel</h2>
              <p>
                From push-to-deploy GitOps to audited non-root SSH and resource bin-packing — built for serious production workloads.
              </p>
            </div>
          </Reveal>

          <div className="bento-grid">
            {brand.features.length > 0 ? brand.features.map((f, i) => {
              const Icon = FEATURE_ICONS[f.icon] ?? Sparkles;
              return (
                <Reveal key={`${f.title}-${i}`} delay={Math.min(i, 5) * 60} className={`bento-card${f.wide ? " bento-wide" : ""}`}>
                  <div className={`bento-icon ${FEATURE_TINTS[i % FEATURE_TINTS.length]}`}><Icon size={20} /></div>
                  <div className="bento-content">
                    <h3>{f.title}</h3>
                    <p>{f.text}</p>
                    {f.tags.length > 0 && <div className="bento-tags-row">{f.tags.map((t) => <span key={t} className="bento-tag">{t}</span>)}</div>}
                  </div>
                </Reveal>
              );
            }) : (<>
            {/* Bento Card 1: GitOps */}
            <Reveal className="bento-card bento-wide">
              <div className="bento-icon tint-primary">
                <GitBranch size={22} />
              </div>
              <div className="bento-content">
                <h3>GitHub-Native Automated Deployments</h3>
                <p>
                  Connect your repository once via our verified GitHub App. Every push to your production branch executes automated build steps, database migration checks, and zero-downtime rolling container swaps with instant health verification.
                </p>
                <div className="bento-tags-row">
                  <span className="bento-tag">Zero-Downtime Swaps</span>
                  <span className="bento-tag">Branch-to-Subdomain</span>
                  <span className="bento-tag">PR Preview Environments</span>
                </div>
              </div>
            </Reveal>

            {/* Bento Card 2: Backups */}
            <Reveal delay={60} className="bento-card">
              <div className="bento-icon tint-success">
                <DatabaseBackup size={20} />
              </div>
              <div className="bento-content">
                <h3>Grandfather-Father-Son Backups</h3>
                <p>
                  Automated daily and weekly snapshots with retention policies you control. Download raw dumps anytime or restore with 1 click.
                </p>
              </div>
            </Reveal>

            {/* Bento Card 3: Restricted Shell */}
            <Reveal delay={120} className="bento-card">
              <div className="bento-icon tint-warning">
                <Terminal size={20} />
              </div>
              <div className="bento-content">
                <h3>Audited Non-Root SSH</h3>
                <p>
                  Real, secure shell access into your isolated application namespace. No sudo privileges and zero host-level access risk.
                </p>
              </div>
            </Reveal>

            {/* Bento Card 4: Metrics */}
            <Reveal delay={60} className="bento-card">
              <div className="bento-icon tint-info">
                <Activity size={20} />
              </div>
              <div className="bento-content">
                <h3>Deep Prometheus Telemetry</h3>
                <p>
                  Inspect real-time CPU, RAM, disk I/O, error rates, and response time percentiles for every container without installing external agents.
                </p>
              </div>
            </Reveal>

            {/* Bento Card 5: Placement */}
            <Reveal delay={120} className="bento-card">
              <div className="bento-icon tint-primary">
                <ServerCog size={20} />
              </div>
              <div className="bento-content">
                <h3>Bin-Packed or Dedicated Servers</h3>
                <p>
                  Scale economically on our smart bin-packed shared server pools, or pin sensitive customer projects to dedicated regional hardware.
                </p>
              </div>
            </Reveal>

            {/* Bento Card 6: Domains & SSL */}
            <Reveal delay={180} className="bento-card">
              <div className="bento-icon tint-success">
                <Globe size={20} />
              </div>
              <div className="bento-content">
                <h3>Edge TLS &amp; Custom Domains</h3>
                <p>
                  Point any domain with a CNAME or A record. Automated Let&apos;s Encrypt certificate issuance, renewals, and HTTP/3 edge routing.
                </p>
              </div>
            </Reveal>
            </>)}
          </div>
        </section>

        {/* ================= COMPETITOR COMPARISON MATRIX ================= */}
        {brand.comparison.rows.length > 0 && (
        <section id="comparison" className="public-section alt">
          <Reveal>
            <div className="public-section-head">
              <div className="public-kicker">
                <Shield size={14} />
                Why Choose {productName}
              </div>
              <h2>How {productName} Compares</h2>
              <p>A side-by-side look at how {productName} compares with {brand.comparison.names.join(", ")}.</p>
            </div>
          </Reveal>

          <Reveal className="comparison-table-wrapper">
            <table className="comparison-table">
              <thead>
                <tr>
                  <th>Platform Feature</th>
                  <th className="highlight-col">{productName}</th>
                  {brand.comparison.names.map((n) => <th key={n}>{n}</th>)}
                </tr>
              </thead>
              <tbody>
                {brand.comparison.rows.map((row) => (
                  <tr key={row.feature}>
                    <td className="feature-cell">
                      <strong>{row.feature}</strong>
                      {row.detail && <small>{row.detail}</small>}
                    </td>
                    <td className="highlight-col">
                      {typeof row.ours === "boolean" ? (
                        row.ours ? <CheckCircle2 size={18} className="text-success" aria-label="Yes" /> : <X size={18} className="text-danger" aria-label="No" />
                      ) : (
                        <span className="badge-highlight">{row.ours}</span>
                      )}
                    </td>
                    {brand.comparison.names.map((n, i) => {
                      const v = row.others[i];
                      return (
                        <td key={n}>
                          {typeof v === "boolean" ? (
                            v ? <Check size={16} className="text-success" aria-label="Yes" /> : <X size={16} className="text-muted" aria-label="No" />
                          ) : (
                            <span>{v}</span>
                          )}
                        </td>
                      );
                    })}
                  </tr>
                ))}
              </tbody>
            </table>
          </Reveal>
        </section>
        )}

        {/* ================= DYNAMIC PRICING & CALCULATOR ================= */}
        <section id="pricing" className="public-section">
          <Reveal>
            <div className="public-section-head">
              <div className="public-kicker">
                <Building2 size={14} />
                Transparent Pricing
              </div>
              <h2>Simple, Resource-Based Pricing Per Project</h2>
              <p>
                Every plan includes a {brand.trial_days}-day unrestricted free trial. Add extra staging environments, RAM, or storage dynamically.
              </p>
            </div>
          </Reveal>

          {/* Monthly / Annual Toggle */}
          <Reveal className="pricing-toggle-container">
            <div className="pricing-toggle">
              <button
                type="button"
                className={pricingPeriod === "monthly" ? "active" : ""}
                onClick={() => setPricingPeriod("monthly")}
              >
                Monthly Billing
              </button>
              <button
                type="button"
                className={pricingPeriod === "annual" ? "active" : ""}
                onClick={() => setPricingPeriod("annual")}
              >
                Annual Billing <span className="pricing-save">Save ~17%</span>
              </button>
            </div>
          </Reveal>

          {/* Pricing Cards Grid */}
          <div className="pricing-grid">
            {plans && plans.length > 0 ? (
              plans.map((plan, i) => {
                const priceCents = pricingPeriod === "monthly" ? plan.price_monthly_cents : plan.price_annual_cents;
                const anyFeatured = plans.some((x) => x.is_featured);
                const featured = anyFeatured ? !!plan.is_featured : i === Math.floor((plans.length - 1) / 2);
                return (
                  <Reveal key={plan.id} delay={i * 60} className={`card pricing-card ${featured ? "featured" : ""}`}>
                    {featured && <span className="pricing-badge">Recommended</span>}
                    <h3>{plan.name}</h3>
                    <div className="pricing-sub">{plan.stack === "any" ? "Any supported stack" : plan.stack.replace("_", " ")}</div>
                    <div className="pricing-price">
                      {formatPrice(priceCents, plan.currency_code)}
                      <span> / {pricingPeriod === "monthly" ? "mo" : "yr"}</span>
                    </div>

                    <ul className="pricing-list">
                      {plan.features_text?.trim() ? plan.features_text.split("\n").map((l) => l.trim()).filter(Boolean).map((l) => (
                        <li key={l}><Check size={16} /><span>{l}</span></li>
                      )) : <>
                      <li>
                        <Check size={16} />
                        <span>{plan.production_cpu} vCPU · {(plan.production_ram_mb / 1024).toFixed(1)} GB RAM (Production)</span>
                      </li>
                      <li>
                        <Check size={16} />
                        <span>{plan.included_staging_count} staging environment{plan.included_staging_count === 1 ? "" : "s"} included</span>
                      </li>
                      <li>
                        <Check size={16} />
                        <span>{plan.storage_gb} GB NVMe persistent storage</span>
                      </li>
                      <li>
                        <Check size={16} />
                        <span>{plan.scheduled_backups_per_day}x daily backups with {plan.backup_retention_daily}-day retention</span>
                      </li>
                      <li>
                        <Check size={16} />
                        <span>{plan.requires_dedicated_server ? "Dedicated server placement" : "Optimized shared placement"}</span>
                      </li>
                      </>}
                    </ul>

                    <Link to="/signup" className={`btn ${featured ? "btn-primary-glow" : "btn-secondary"}`} style={{ justifyContent: "center", marginTop: "auto" }}>
                      Start {brand.trial_days}-Day Trial
                    </Link>
                  </Reveal>
                );
              })
            ) : (
              // Fallback default tiers if backend plans API is loading
              [
                {
                  name: "Starter",
                  sub: "For single apps & dev teams",
                  priceMonthly: 2900,
                  priceAnnual: 2400,
                  cpu: "1 vCPU",
                  ram: "2 GB",
                  staging: "1 Staging",
                  storage: "25 GB",
                  backups: "Daily backups (7-day retention)",
                  featured: false,
                },
                {
                  name: "Professional",
                  sub: "For production Odoo & SaaS apps",
                  priceMonthly: 5900,
                  priceAnnual: 4900,
                  cpu: "2 vCPU",
                  ram: "4 GB",
                  staging: "2 Staging environments",
                  storage: "60 GB",
                  backups: "Twice daily backups (14-day retention)",
                  featured: true,
                },
                {
                  name: "Dedicated Enterprise",
                  sub: "For high-concurrency client workloads",
                  priceMonthly: 12900,
                  priceAnnual: 10900,
                  cpu: "4 vCPU",
                  ram: "8 GB",
                  staging: "4 Staging environments",
                  storage: "150 GB",
                  backups: "Hourly backups (30-day retention)",
                  featured: false,
                },
              ].map((tier) => {
                const price = pricingPeriod === "monthly" ? tier.priceMonthly : tier.priceAnnual;
                return (
                  <Reveal key={tier.name} className={`card pricing-card ${tier.featured ? "featured" : ""}`}>
                    {tier.featured && <span className="pricing-badge">Most Popular</span>}
                    <h3>{tier.name}</h3>
                    <div className="pricing-sub">{tier.sub}</div>
                    <div className="pricing-price">
                      {formatPrice(price, "USD")}
                      <span> / {pricingPeriod === "monthly" ? "mo" : "yr"}</span>
                    </div>
                    <ul className="pricing-list">
                      <li><Check size={16} /><span>{tier.cpu} · {tier.ram} RAM</span></li>
                      <li><Check size={16} /><span>{tier.staging}</span></li>
                      <li><Check size={16} /><span>{tier.storage} NVMe Storage</span></li>
                      <li><Check size={16} /><span>{tier.backups}</span></li>
                      <li><Check size={16} /><span>Restricted audited SSH access</span></li>
                    </ul>
                    <Link to="/signup" className={`btn ${tier.featured ? "btn-primary-glow" : "btn-secondary"}`} style={{ justifyContent: "center", marginTop: "auto" }}>
                      Start {brand.trial_days}-Day Trial
                    </Link>
                  </Reveal>
                );
              })
            )}
          </div>

          {/* ================= DYNAMIC ADDON CALCULATOR ================= */}
          <Reveal className="pricing-calculator-card">
            <div className="calc-header">
              <Sliders size={18} />
              <div>
                <h3>Interactive Resource Addon Calculator</h3>
                <p>Estimate customized server capacity for your agency or enterprise workload.</p>
              </div>
            </div>

            <div className="calc-sliders-grid">
              {plans && plans.length > 1 && (
                <div className="calc-control-group">
                  <div className="calc-label-row"><span>Plan</span></div>
                  <select className="input" aria-label="Plan to estimate" value={calcPlan?.id ?? ""} onChange={(e) => { setCalcPlanId(e.target.value); setCalcStaging(0); setCalcRam(0); setCalcStorage(0); }}>
                    {plans.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
                  </select>
                  <small className="calc-hint">{calcPlan ? `Includes ${calcPlan.storage_gb} GB storage and ${calcPlan.included_staging_count} staging environment(s)` : ""}</small>
                </div>
              )}
              {/* Slider 1: Extra Staging */}
              {calcMax.staging > 0 && (
              <div className="calc-control-group">
                <div className="calc-label-row">
                  <span>Additional Staging Environments</span>
                  <strong>+{calcStaging} env{calcStaging === 1 ? "" : "s"}</strong>
                </div>
                <input
                  type="range"
                  aria-label="Additional staging environments"
                  min="0"
                  max={calcMax.staging}
                  value={Math.min(calcStaging, calcMax.staging)}
                  onChange={(e) => setCalcStaging(Number(e.target.value))}
                  className="calc-range-input"
                />
                <small className="calc-hint">{currencySymbol}{((calcPlan?.extra_staging_monthly_cents ?? 0) / 100).toFixed(0)}/mo per extra isolated staging database</small>
              </div>
              )}

              {/* Slider 2: Extra RAM */}
              {calcMax.ram > 0 && (
              <div className="calc-control-group">
                <div className="calc-label-row">
                  <span>Dedicated Production RAM</span>
                  <strong>+{calcRam} GB</strong>
                </div>
                <input
                  type="range"
                  aria-label="Dedicated production RAM in GB"
                  min="0"
                  max={calcMax.ram}
                  step="1"
                  value={Math.min(calcRam, calcMax.ram)}
                  onChange={(e) => setCalcRam(Number(e.target.value))}
                  className="calc-range-input"
                />
                <small className="calc-hint">{currencySymbol}{((calcPlan?.extra_ram_gb_monthly_cents ?? 0) / 100).toFixed(2)}/mo per extra GB of dedicated RAM</small>
              </div>
              )}

              {/* Slider 3: Extra Storage */}
              {calcMax.storage > 0 && (
              <div className="calc-control-group">
                <div className="calc-label-row">
                  <span>Extra storage</span>
                  <strong>+{calcStorage} GB</strong>
                </div>
                <input
                  type="range"
                  aria-label="Storage expansion in GB"
                  min="0"
                  max={calcMax.storage}
                  step="5"
                  value={Math.min(calcStorage, calcMax.storage)}
                  onChange={(e) => setCalcStorage(Number(e.target.value))}
                  className="calc-range-input"
                />
                <small className="calc-hint">{currencySymbol}{((calcPlan?.extra_storage_gb_monthly_cents ?? 0) / 100).toFixed(2)}/mo per extra GB, for files and database</small>
              </div>
              )}
            </div>

            <div className="calc-footer-summary">
              <div className="calc-total-box">
                <span className="calc-total-label">Estimated {pricingPeriod === "annual" ? "yearly" : "monthly"} cost:</span>
                <span className="calc-total-amount">
                  {currencySymbol}{calculatedTotal.toFixed(0)}
                  <small> / {pricingPeriod === "annual" ? "year" : "month"}</small>
                </span>
              </div>
              <Link to="/signup" className="btn btn-primary-glow">
                <span>Deploy with this configuration</span>
                <ArrowRight size={14} />
              </Link>
            </div>
          </Reveal>
        </section>

        {/* ================= FAQ ACCORDION ================= */}
        <section id="faq" className="public-section alt">
          <Reveal>
            <div className="public-section-head">
              <div className="public-kicker">
                <MessageCircle size={14} />
                Frequently Asked Questions
              </div>
              <h2>Everything You Need to Know</h2>
              <p>Clear answers about billing, security, staging neutralization, and server infrastructure.</p>
            </div>
          </Reveal>

          <Reveal className="faq-list">
            {(brand.faqs.length ? brand.faqs : FAQS).map((faq, i) => {
              const isOpen = openFaq === i;
              return (
                <div key={faq.q} className={`faq-item ${isOpen ? "open" : ""}`}>
                  <button
                    className="faq-question"
                    onClick={() => setOpenFaq(isOpen ? null : i)}
                    aria-expanded={isOpen}
                  >
                    <span>{faq.q}</span>
                    <ChevronDown size={18} className="faq-chevron" />
                  </button>
                  <div className="faq-answer">
                    <div className="faq-answer-inner">{faq.a}</div>
                  </div>
                </div>
              );
            })}
          </Reveal>
        </section>

        {/* ================= HIGH-IMPACT CTA BANNER ================= */}
        <Reveal>
          <section className="cta-banner-card">
            <div className="cta-banner-bg" aria-hidden="true" />
            <div className="cta-banner-content">
              <span className="cta-kicker">Get Started in 2 Minutes</span>
              <h2>Ready to deploy your next application on {productName}?</h2>
              <p>
                Experience the speed of git-push deployments, automated backups, and isolated staging environments with your {brand.trial_days}-day free trial.
              </p>
              <div className="cta-banner-actions">
                <Link to="/signup" className="btn btn-lg btn-white-glow">
                  <span>Deploy Your First Project</span>
                  <ArrowRight size={16} />
                </Link>
                <a href="#contact" className="btn btn-lg btn-outline-white">
                  <span>Talk to an Engineer</span>
                </a>
              </div>
              <small className="cta-fineprint">
                Instant setup · No credit card required · Cancel anytime
              </small>
            </div>
          </section>
        </Reveal>

        {/* ================= TEAM SECTION ================= */}
        <section id="team" className="public-section alt">
          <Reveal>
            <div className="public-section-head">
              <div className="public-kicker">
                <Users size={14} />
                {brand.team_kicker || "The team"}
              </div>
              <h2>{brand.team_title || "The people behind it"}</h2>
              <p>
                {brand.team_intro || "Engineers who run these platforms every day: Odoo, Python, Node.js and containers."}
              </p>
            </div>
          </Reveal>

          <Reveal delay={80}>
            <div className="team-grid">
              {(brand.team_members && brand.team_members.length > 0
                ? brand.team_members
                : [
                    {
                      name: "Alex Morgan",
                      role_title: "Lead Infrastructure Engineer",
                      bio: "Specializing in Odoo 17/18/19/20 multi-tenant clustering, PostgreSQL 16 connection pooling, and automated failover orchestration.",
                      github_url: "https://github.com",
                      linkedin_url: "https://linkedin.com",
                      portfolio_url: "",
                      photo_url: "",
                    },
                    {
                      name: "Marcus Vance",
                      role_title: "Principal PaaS Architect",
                      bio: "Pioneer in zero-downtime rolling container swaps, Next.js CDN routing, and high-throughput Python ASGI microservices.",
                      github_url: "https://github.com",
                      linkedin_url: "https://linkedin.com",
                      portfolio_url: "",
                      photo_url: "",
                    },
                    {
                      name: "Elena Rostova",
                      role_title: "Site Reliability & Security Lead",
                      bio: "Architect behind 1-click staging refresh with automatic email neutralization, GFS automated backups, and audited SSH.",
                      github_url: "https://github.com",
                      linkedin_url: "https://linkedin.com",
                      portfolio_url: "",
                      photo_url: "",
                    },
                  ]
              ).map((member, i) => (
                <div key={member.name || i} className="team-member-card">
                  <div className="member-photo-wrapper">
                    {member.photo_url ? (
                      <img src={member.photo_url} alt={member.name} className="member-photo" />
                    ) : (
                      <div className="member-photo-fallback">
                        <User size={32} />
                      </div>
                    )}
                  </div>
                  <h3>{member.name}</h3>
                  {member.role_title && <div className="member-role">{member.role_title}</div>}
                  {member.bio && <p className="member-bio">{member.bio}</p>}
                  <div className="member-links">
                    {member.github_url && (
                      <a href={member.github_url} target="_blank" rel="noreferrer" title="GitHub">
                        <GithubIcon size={16} />
                      </a>
                    )}
                    {member.linkedin_url && (
                      <a href={member.linkedin_url} target="_blank" rel="noreferrer" title="LinkedIn">
                        <Link2 size={16} />
                      </a>
                    )}
                    {member.portfolio_url && (
                      <a href={member.portfolio_url} target="_blank" rel="noreferrer" title="Portfolio">
                        <Globe size={16} />
                      </a>
                    )}
                  </div>
                </div>
              ))}
            </div>
          </Reveal>
        </section>

        {/* ================= CONTACT SECTION ================= */}
        <section id="contact" className="public-section">
          <Reveal>
            <div className="public-section-head">
              <div className="public-kicker">
                <Mail size={14} />
                {brand.contact_kicker || "Direct support"}
              </div>
              <h2>{brand.contact_title || "Talk to us"}</h2>
              <p>{brand.contact_intro || "Questions about migrations, dedicated servers or custom limits? Write to us."}</p>
            </div>
          </Reveal>

          <Reveal className="card card-pad contact-grid">
            <div>
              <div className="contact-detail">
                <div className="public-feature-icon">
                  <Mail size={16} />
                </div>
                <div>
                  <h4>Email Support</h4>
                  <p>{brand.support_email || "support@runcify.com"}</p>
                </div>
              </div>
              <div className="contact-detail">
                <div className="public-feature-icon">
                  <Clock size={16} />
                </div>
                <div>
                  <h4>Response Time</h4>
                  <p>{brand.contact_response_text || "We answer by email and in your support tickets."}</p>
                </div>
              </div>
              <div className="contact-detail">
                <div className="public-feature-icon">
                  <ServerCog size={16} />
                </div>
                <div>
                  <h4>{brand.contact_enterprise_title || "Enterprise and dedicated servers"}</h4>
                  <p>{brand.contact_enterprise_text || "Ask us about a server of your own and where it should run."}</p>
                </div>
              </div>
            </div>

            <div>
              {contactSent ? (
                <div className="contact-success">
                  <CheckCircle2 size={36} className="text-success" />
                  <h3>Message Received</h3>
                  <p className="muted">Our engineering team has received your message and will follow up shortly.</p>
                </div>
              ) : (
                <form onSubmit={onContactSubmit}>
                  <div className="form-field">
                    <label>Full Name</label>
                    <input
                      className="input"
                      placeholder="e.g. Alex Morgan"
                      value={contactName}
                      onChange={(e) => setContactName(e.target.value)}
                      required
                    />
                  </div>
                  <div className="form-field">
                    <label>Work Email</label>
                    <input
                      className="input"
                      type="email"
                      placeholder="alex@company.com"
                      value={contactEmail}
                      onChange={(e) => setContactEmail(e.target.value)}
                      required
                    />
                  </div>
                  <div className="form-field">
                    <label>Message or Architecture Requirements</label>
                    <textarea
                      className="input"
                      rows={4}
                      placeholder="Tell us about your stack, version, or current hosting challenges..."
                      value={contactMessage}
                      onChange={(e) => setContactMessage(e.target.value)}
                      required
                    />
                  </div>
                  {contactError && <p className="error-text">{contactError}</p>}
                  <button
                    className="btn btn-primary-glow"
                    type="submit"
                    disabled={contactSending}
                    style={{ width: "100%", justifyContent: "center" }}
                  >
                    {contactSending ? "Sending message..." : "Send Message"}
                  </button>
                </form>
              )}
            </div>
          </Reveal>
        </section>
      </main>

      {/* ================= MODERN FOOTER ================= */}
      <footer className="public-footer">
        <div className="footer-inner">
          <div className="footer-brand">
            <Link to="/" className="public-brand">
              {brand.logo_url ? (
                <img src={brand.logo_url} alt={productName} />
              ) : (
                <div className="brand-logo-icon">
                  <Rocket size={18} />
                </div>
              )}
              <span className="brand-name-text">{productName}</span>
            </Link>
            <p>
              {brand.footer_tagline || (
                <>Hosting for <strong>Odoo (Community and Enterprise)</strong>, <strong>Node.js</strong>, <strong>Django, Flask and FastAPI</strong>, and any <strong>Dockerfile</strong>. Push to deploy, safe staging copies, backups and a web terminal.</>
              )}
            </p>
          </div>

          {brand.footer_links && brand.footer_links.length > 0 ? (
            Object.entries(
              brand.footer_links.reduce<Record<string, typeof brand.footer_links>>((acc, l) => {
                (acc[l.group] ||= []).push(l);
                return acc;
              }, {})
            ).map(([group, links]) => (
              <div className="footer-col" key={group}>
                <h4>{group}</h4>
                {links.map((l) =>
                  l.url.startsWith("/") ? (
                    <Link key={l.label + l.url} to={l.url}>{l.label}</Link>
                  ) : (
                    <a key={l.label + l.url} href={l.url} {...(l.new_tab || l.url.startsWith("http") ? { target: "_blank", rel: "noreferrer" } : {})}>{l.label}</a>
                  )
                )}
              </div>
            ))
          ) : (
            <>
          <div className="footer-col">
            <h4>Product</h4>
            <a href="#how-it-works">How It Works</a>
            <a href="#stacks">Supported Stacks</a>
            <a href="#odoo-editions">Odoo Editions</a>
            <a href="#staging-refresh">Staging Refresh</a>
            {brand.comparison.rows.length > 0 && <a href="#comparison">Platform Comparison</a>}
            <a href="#pricing">Pricing &amp; Calculator</a>
            <Link to="/signup">Start Free Trial</Link>
          </div>

          <div className="footer-col">
            <h4>Developer</h4>
            <a href="#features">Platform Features</a>
            <a href="#own-stack">Your stack</a>
            <a href="#faq">Technical FAQ</a>
            <Link to="/login">Customer Dashboard</Link>
          </div>

          <div className="footer-col">
            <h4>Legal &amp; Trust</h4>
            <Link to="/help">Help</Link>
            <Link to="/terms">Terms of Service</Link>
            <Link to="/privacy">Privacy Policy</Link>
            <a href="#contact">Contact Support</a>
          </div>
            </>
          )}

          {brand.social_links && brand.social_links.length > 0 && (
            <div className="footer-col">
              <h4>Follow</h4>
              {brand.social_links.map((link) => (
                <a key={link.platform + link.url} href={link.url} target="_blank" rel="noreferrer" className="flex-link">
                  <Link2 size={13} /> {link.label || link.platform}
                </a>
              ))}
            </div>
          )}
        </div>

        <div className="footer-bottom">
          <span>© {new Date().getFullYear()} {brand.copyright_name || productName}. All rights reserved.</span>
        </div>
      </footer>
    </div>
  );
}

export default HomePage;

