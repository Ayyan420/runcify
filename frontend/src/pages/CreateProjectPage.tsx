// docs/user/03-deploying-a-project.md flow. The real GitHub App
// install/OAuth redirect (docs/user/02-connecting-github.md) IS wired up
// here (Connect GitHub -> install-url -> repo picker) -- but in *this*
// environment GITHUB_APP_ID isn't set (docs/install/07-secrets-and-
// integrations.md), so the backend honestly returns "not configured"
// rather than pretending. The UI reflects that state rather than hiding
// it, with a manual fallback so the rest of the pipeline (plan
// validation, environment provisioning, first deploy) stays testable.
import { planCents } from "../api/price";
import { Note } from "../components/Guide";
import { Check, ChevronDown, Cloud, Database, GitBranch, Plus, Server } from "lucide-react";
import { useEffect, useRef, useState, type FormEvent } from "react";
import { useNavigate } from "react-router-dom";
import { billing, branding, github, infrastructure, projects as projectsApi } from "../api/endpoints";
import type { DatabaseOption, DeploymentRegion, Plan, ProjectRuntimeConfig, Stack, StackConfig } from "../api/types";
import { ApiError } from "../api/client";
import { AsyncButton } from "../components/AsyncButton";
import { Breadcrumbs } from "../components/Breadcrumbs";
import { StackIcon, stackLabel } from "../components/StackIcon";
import { useBranding } from "../context/BrandingContext";
import { useToast } from "../context/ToastContext";

const STACKS: Stack[] = ["node", "odoo", "python_django", "python_fastapi", "python_flask", "dockerfile"];
const STACK_SUBTITLES: Record<Stack, string> = {
  node: "Any modern JS app",
  odoo: "Community & Enterprise (17 · 18 · 19 · 20)",
  python_django: "Python web framework",
  python_fastapi: "Python async API",
  python_flask: "Python microframework",
  dockerfile: "Bring your own image",
};

interface VersionOption {
  value: string;
  label: string;
  available: boolean;
  note?: string;
}
// docs/dev/06-odoo-pipeline.md: one supported Odoo version at launch --
// the others are shown, not hidden, so the roadmap is visible, but can't
// be selected until that pipeline work is done.
const VERSION_OPTIONS: Partial<Record<Stack, VersionOption[]>> = {
  odoo: [
    { value: "17", label: "17.0", available: true },
    { value: "18", label: "18.0", available: true },
    { value: "19", label: "19.0", available: true },
    { value: "20", label: "20.0", available: true },
  ],
  node: [
    { value: "22", label: "22 (LTS)", available: true },
    { value: "20", label: "20 (LTS)", available: true },
    { value: "18", label: "18", available: true },
  ],
  python_django: [
    { value: "5.2", label: "5.2", available: true },
    { value: "5.1", label: "5.1", available: true },
    { value: "5.0", label: "5.0", available: true },
    { value: "4.2", label: "4.2 (LTS)", available: true },
  ],
  python_fastapi: [
    { value: "python-3.13", label: "Python 3.13", available: true },
    { value: "python-3.12", label: "Python 3.12", available: true },
  ],
  python_flask: [
    { value: "python-3.13", label: "Python 3.13", available: true },
    { value: "python-3.12", label: "Python 3.12", available: true },
  ],
};

function formatPrice(cents: number, currency = "USD") {
  return new Intl.NumberFormat(undefined, {
    style: "currency",
    currency,
    maximumFractionDigits: 0,
  }).format(cents / 100);
}

function versionOptionsFor(stack: Stack, stackCatalog: StackConfig[]): VersionOption[] {
  const config = stackCatalog.find((item) => item.stack === stack);
  if (config && config.versions && config.versions.length > 0) {
    return config.versions.map((version) => ({
      value: version,
      label: stack === "odoo" ? (version.includes(".") ? version : `${version}.0`) : version,
      available: true,
    }));
  }
  return VERSION_OPTIONS[stack] ?? [];
}

function defaultVersionFor(stack: Stack, stackCatalog: StackConfig[] = []) {
  return versionOptionsFor(stack, stackCatalog).find((o) => o.available)?.value ?? "";
}

function stackConfigFor(stack: Stack, stackCatalog: StackConfig[]) {
  return stackCatalog.find((item) => item.stack === stack);
}

function databaseOptionsFor(stack: Stack, stackCatalog: StackConfig[], databaseCatalog: DatabaseOption[]) {
  const config = stackConfigFor(stack, stackCatalog);
  const allowed = config?.allowed_database_keys ?? [];
  if (allowed.length > 0) {
    return databaseCatalog.filter((db) => allowed.includes(db.key));
  }
  return databaseCatalog.filter((db) => !db.supported_stacks.length || db.supported_stacks.includes(stack));
}

type RepoMode = "import" | "create";

// `onConnectGithub`/`onAuthorizeRepoCreation` do a full `window.location.href`
// navigation out to github.com and back -- a real page reload, which wipes
// every bit of React state. Without this, anything the customer had already
// typed (project name, runtime config, staging branches, ...) was silently
// gone the moment they came back from connecting GitHub, forcing them to
// start the whole form over. Only surfaced by actually clicking through the
// real GitHub App install flow, not by unit-testing the form in isolation.
const DRAFT_STORAGE_KEY = "runcify:create-project-draft";

interface ProjectDraft {
  name: string;
  stack: Stack;
  version: string;
  database: DatabaseOption["key"];
  runtimeConfig: ProjectRuntimeConfig;
  repoMode: RepoMode;
  repoFullName: string;
  newRepoName: string;
  defaultBranch: string;
  region: string;
  stagingCount: number;
  stagingBranches: string[];
  billingPeriod: "monthly" | "annual";
  planId: string;
}


type RuntimeKey = keyof ProjectRuntimeConfig;
const FIELD_META: Record<string, { label: string; placeholder?: string; number?: boolean }> = {
  root_directory: { label: "Root directory", placeholder: "apps/web, or blank for the repository root" },
  install_command: { label: "Install command" },
  build_command: { label: "Build command", placeholder: "optional" },
  start_command: { label: "Start command", placeholder: "blank for a static site" },
  output_directory: { label: "Output directory", placeholder: "dist or build, for a static site" },
  migration_command: { label: "Migration command", placeholder: "optional" },
  worker_command: { label: "Worker command", placeholder: "optional, for example a Celery worker" },
  scheduler_command: { label: "Scheduler command", placeholder: "optional, for example Celery beat" },
  app_port: { label: "App port", number: true },
  health_check_path: { label: "Health check path" },
  dockerfile_path: { label: "Dockerfile path" },
  build_context: { label: "Build context" },
};

// What each stack shows. "basic" is always visible, "advanced" sits behind a fold. Odoo has its own block further down.
const STACK_PROFILES: Partial<Record<Stack, { title: string; intro: string; basic: RuntimeKey[]; advanced: RuntimeKey[] }>> = {
  node: { title: "Node.js settings", intro: "Pick a framework to fill in the commands, or edit them. With an output directory and no start command the site is built once and served as static files.", basic: ["install_command", "build_command", "start_command", "output_directory"], advanced: ["root_directory", "app_port", "health_check_path", "worker_command"] },
  python_django: { title: "Django settings", intro: "Gunicorn serves the app and migrations run on every deploy. Add a worker and scheduler if you use Celery.", basic: ["install_command", "build_command", "start_command", "migration_command", "worker_command", "scheduler_command"], advanced: ["root_directory", "app_port", "health_check_path"] },
  python_fastapi: { title: "FastAPI settings", intro: "Uvicorn serves the app. Set a worker command for background jobs.", basic: ["install_command", "start_command"], advanced: ["build_command", "root_directory", "app_port", "health_check_path", "worker_command"] },
  python_flask: { title: "Flask settings", intro: "Gunicorn serves the app. Set a worker command for background jobs.", basic: ["install_command", "start_command"], advanced: ["build_command", "migration_command", "root_directory", "app_port", "health_check_path", "worker_command"] },
  dockerfile: { title: "Docker settings", intro: "Your Dockerfile builds the image. We only need to know where it is and which port it listens on. A persistent /data volume survives every deploy.", basic: ["dockerfile_path", "build_context", "app_port", "health_check_path"], advanced: ["root_directory"] },
  odoo: { title: "Odoo settings", intro: "The Odoo image runs your addons. Choose the edition, where your addons live and how modules are updated.", basic: [], advanced: ["root_directory", "health_check_path"] },
};

type Preset = { id: string; label: string; note: string; config: Partial<ProjectRuntimeConfig> };
const PRESETS: Partial<Record<Stack, Preset[]>> = {
  node: [
    { id: "next", label: "Next.js", note: "Server-rendered React", config: { install_command: "npm install", build_command: "npm run build", start_command: "npm start", output_directory: "", app_port: 3000 } },
    { id: "nest", label: "NestJS", note: "Typed Node API", config: { install_command: "npm install", build_command: "npm run build", start_command: "node dist/main", output_directory: "", app_port: 3000 } },
    { id: "react", label: "React (Vite)", note: "Static site", config: { install_command: "npm install", build_command: "npm run build", start_command: "", output_directory: "dist" } },
    { id: "vue", label: "Vue (Vite)", note: "Static site", config: { install_command: "npm install", build_command: "npm run build", start_command: "", output_directory: "dist" } },
    { id: "angular", label: "Angular", note: "Static site", config: { install_command: "npm install", build_command: "npm run build", start_command: "", output_directory: "dist" } },
    { id: "nuxt", label: "Nuxt", note: "Server-rendered Vue", config: { install_command: "npm install", build_command: "npm run build", start_command: "node .output/server/index.mjs", output_directory: "", app_port: 3000 } },
    { id: "svelte", label: "SvelteKit", note: "Node adapter", config: { install_command: "npm install", build_command: "npm run build", start_command: "node build", output_directory: "", app_port: 3000 } },
    { id: "express", label: "Express / API", note: "Plain Node server", config: { install_command: "npm install", build_command: "", start_command: "npm start", output_directory: "", app_port: 3000 } },
  ],
  python_django: [
    { id: "gunicorn", label: "Django + Gunicorn", note: "The usual setup", config: { start_command: "gunicorn config.wsgi:application --bind 0.0.0.0:$PORT", migration_command: "python manage.py migrate", worker_command: "", scheduler_command: "" } },
    { id: "celery", label: "Django + Celery", note: "Worker and beat", config: { start_command: "gunicorn config.wsgi:application --bind 0.0.0.0:$PORT", migration_command: "python manage.py migrate", worker_command: "celery -A config worker -l info", scheduler_command: "celery -A config beat -l info" } },
    { id: "channels", label: "Django Channels", note: "ASGI, websockets", config: { start_command: "daphne -b 0.0.0.0 -p $PORT config.asgi:application", migration_command: "python manage.py migrate" } },
    { id: "static", label: "With collectstatic", note: "Collect static files", config: { build_command: "python manage.py collectstatic --noinput" } },
  ],
  python_fastapi: [
    { id: "uvicorn", label: "Uvicorn", note: "Simple", config: { start_command: "uvicorn main:app --host 0.0.0.0 --port $PORT" } },
    { id: "gunicorn", label: "Gunicorn + Uvicorn", note: "Several workers", config: { start_command: "gunicorn main:app -k uvicorn.workers.UvicornWorker --bind 0.0.0.0:$PORT" } },
    { id: "celery", label: "With Celery", note: "Background jobs", config: { worker_command: "celery -A app.worker worker -l info" } },
  ],
  python_flask: [
    { id: "gunicorn", label: "Gunicorn", note: "The usual setup", config: { start_command: "gunicorn app:app --bind 0.0.0.0:$PORT" } },
    { id: "factory", label: "App factory", note: "create_app()", config: { start_command: "gunicorn 'app:create_app()' --bind 0.0.0.0:$PORT" } },
    { id: "celery", label: "With Celery", note: "Background jobs", config: { worker_command: "celery -A app.celery worker -l info" } },
  ],
};

function runtimeDefaults(stack: Stack): ProjectRuntimeConfig {
  const base: ProjectRuntimeConfig = {
    root_directory: "",
    install_command: "",
    build_command: "",
    start_command: "",
    output_directory: "",
    app_port: 8000,
    health_check_path: "/",
    migration_command: "",
    worker_command: "",
    scheduler_command: "",
    dockerfile_path: "Dockerfile",
    build_context: ".",
    odoo_addons_paths: [],
    odoo_filestore_path: "/var/lib/odoo/filestore",
    odoo_update_policy: "changed_modules",
    odoo_modules: [],
  };
  if (stack === "node") return { ...base, install_command: "npm install", build_command: "npm run build", start_command: "npm start", app_port: 3000 };
  if (stack === "python_django") return { ...base, install_command: "pip install -r requirements.txt", start_command: "gunicorn config.wsgi:application --bind 0.0.0.0:$PORT", migration_command: "python manage.py migrate" };
  if (stack === "python_fastapi") return { ...base, install_command: "pip install -r requirements.txt", start_command: "uvicorn main:app --host 0.0.0.0 --port $PORT" };
  if (stack === "python_flask") return { ...base, install_command: "pip install -r requirements.txt", start_command: "gunicorn app:app --bind 0.0.0.0:$PORT" };
  if (stack === "odoo") return { ...base, app_port: 8069, health_check_path: "/web/health", odoo_addons_paths: ["addons"] };
  return base;
}

function readDraft(): ProjectDraft | null {
  try {
    const raw = sessionStorage.getItem(DRAFT_STORAGE_KEY);
    return raw ? (JSON.parse(raw) as ProjectDraft) : null;
  } catch {
    return null;
  }
}

export function CreateProjectPage() {
  const navigate = useNavigate();
  const toast = useToast();
  const brand = useBranding();
  // Read once on mount -- a stray GitHub redirect round trip must restore
  // whatever was typed before the page navigated away, not the defaults.
  const [draft] = useState(() => readDraft());
  const [name, setName] = useState(draft?.name ?? "");
  const [stackCatalog, setStackCatalog] = useState<StackConfig[]>([]);
  const [databaseCatalog, setDatabaseCatalog] = useState<DatabaseOption[]>([]);
  const [stack, setStack] = useState<Stack>(draft?.stack ?? "node");
  const [version, setVersion] = useState(draft?.version ?? defaultVersionFor("node"));
  const [edition, setEdition] = useState<"community" | "enterprise">("community");
  const [presetId, setPresetId] = useState("");
  const [eeConfirmed, setEeConfirmed] = useState(false);
  const [eeAvail, setEeAvail] = useState<{ platform: boolean; own_allowed: boolean } | null>(null);
  const [eeOwn, setEeOwn] = useState({ repo: "", branch: "", token: "" });
  const [database, setDatabase] = useState<DatabaseOption["key"]>(draft?.database ?? "none");
  const [runtimeConfig, setRuntimeConfig] = useState<ProjectRuntimeConfig>(() => draft?.runtimeConfig ?? runtimeDefaults("node"));
  const [repoMode, setRepoMode] = useState<RepoMode>(draft?.repoMode ?? "import");
  const [githubStatus, setGithubStatus] = useState<"unchecked" | "not_configured" | "connected">("unchecked");
  const [installationId, setInstallationId] = useState<string | null>(null);
  const [manualInstallationId] = useState(() => `manual-${crypto.randomUUID()}`);
  const [repos, setRepos] = useState<{ full_name: string; default_branch: string }[]>([]);
  const [templates, setTemplates] = useState<{ stack: string; template_repo: string }[]>([]);
  const [repoFind, setRepoFind] = useState("");
  const [repoFullName, setRepoFullName] = useState(draft?.repoFullName ?? "");
  const [newRepoName, setNewRepoName] = useState(draft?.newRepoName ?? "");
  const [defaultBranch, setDefaultBranch] = useState(draft?.defaultBranch ?? "main");
  const [regions, setRegions] = useState<DeploymentRegion[]>([]);
  const [region, setRegion] = useState(draft?.region ?? "");
  const [stagingCount, setStagingCount] = useState(draft?.stagingCount ?? 1);
  const [stagingBranches, setStagingBranches] = useState(draft?.stagingBranches ?? ["staging"]);
  const [billingPeriod, setBillingPeriod] = useState<"monthly" | "annual">(draft?.billingPeriod ?? "monthly");
  const [plans, setPlans] = useState<Plan[]>([]);
  const [planId, setPlanId] = useState(draft?.planId ?? "");
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [autoDetectedNotice, setAutoDetectedNotice] = useState<string | null>(null);

  const persistDraft = () => {
    const snapshot: ProjectDraft = {
      name, stack, version, database, runtimeConfig, repoMode, repoFullName,
      newRepoName, defaultBranch, region, stagingCount, stagingBranches, billingPeriod, planId,
    };
    try {
      sessionStorage.setItem(DRAFT_STORAGE_KEY, JSON.stringify(snapshot));
    } catch {
      // best-effort -- a full sessionStorage or a private-browsing block
      // just means the old "form goes empty" behavior, not a crash.
    }
  };

  const setRequestedStagingCount = (count: number) => {
    setStagingCount(count);
    setStagingBranches((current) => {
      const next = [...current];
      while (next.length < count) next.push(next.length === 0 ? "staging" : `staging-${next.length + 1}`);
      return next.slice(0, Math.max(count, 1));
    });
  };

  useEffect(() => {
    branding
      .stacks()
      .then((res) => {
        setStackCatalog(res.results);
        const first = res.results[0]?.stack;
        if (first) {
          setStack(first);
          setVersion(defaultVersionFor(first, res.results));
        }
      })
      .catch(() => {});
    branding.databases().then((res) => setDatabaseCatalog(res.results)).catch(() => {});
  }, []);

  // A restored draft's planId/runtimeConfig is already correct for `stack`
  // (that's what was saved) -- these two effects otherwise unconditionally
  // reset both to that stack's first plan / bare defaults on every mount,
  // which would silently throw the restored draft away right after
  // readDraft() just restored it.
  const isFirstPlansRun = useRef(true);
  const isFirstRuntimeRun = useRef(true);

  useEffect(() => {
    billing
      .listPlans(stack.startsWith("source:") ? "dockerfile" : stack)
      .then((res) => {
        setPlans(res.results);
        if (isFirstPlansRun.current && res.results.some((p) => p.id === planId)) {
          isFirstPlansRun.current = false;
          return;
        }
        isFirstPlansRun.current = false;
        setPlanId(res.results[0]?.id ?? "");
      })
      .catch(() => setError("Could not load plans."));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [stack]);

  useEffect(() => {
    if (isFirstRuntimeRun.current) {
      isFirstRuntimeRun.current = false;
      return;
    }
    setPresetId("");
    setRuntimeConfig((current) => ({ ...runtimeDefaults(stack), root_directory: current.root_directory }));
  }, [stack]);

  useEffect(() => {
    setDatabase((current) => {
      const config = stackConfigFor(stack, stackCatalog);
      const available = databaseOptionsFor(stack, stackCatalog, databaseCatalog);
      if (available.some((db) => db.key === current)) return current;
      return config?.default_database_key || available.find((db) => db.key === "none")?.key || available[0]?.key || "none";
    });
  }, [stack, stackCatalog, databaseCatalog]);

  useEffect(() => {
    infrastructure
      .regions()
      .then((res) => {
        setRegions(res.results);
        setRegion((current) => current || res.results[0]?.code || "");
      })
      .catch(() => {});
  }, []);

  useEffect(() => {
    const rawRepo = repoMode === "import" ? repoFullName : newRepoName;
    const combined = `${rawRepo} ${defaultBranch} ${name}`.trim();
    if (!combined) return;

    const timer = setTimeout(async () => {
      const lower = combined.toLowerCase();
      let matchedOdooVersion: string | null = null;

      for (const v of ["20", "19", "18", "17"]) {
        const pattern = new RegExp(`(?:odoo[-_\\s]?)?${v}(?:\\.0)?`, "i");
        if (
          pattern.test(lower) ||
          lower.includes(`odoo${v}`) ||
          lower.includes(`odoo-${v}`) ||
          lower.includes(`odoo_${v}`) ||
          defaultBranch.trim() === `${v}.0` ||
          defaultBranch.trim() === v
        ) {
          matchedOdooVersion = v;
          break;
        }
      }

      if (matchedOdooVersion) {
        setStack("odoo");
        setVersion(matchedOdooVersion);
        setDatabase("postgres");
        setAutoDetectedNotice(`✨ Auto-detected Odoo ${matchedOdooVersion}.0 · Python runtime bundled · PostgreSQL required`);
        return;
      }

      if (lower.includes("odoo")) {
        setStack("odoo");
        setVersion("17");
        setDatabase("postgres");
        setAutoDetectedNotice("✨ Auto-detected Odoo 17.0 · Python 3.11 · PostgreSQL 16");
        return;
      }

      if (lower.includes("django")) {
        setStack("python_django");
        setVersion("5.2");
        setDatabase("postgres");
        setAutoDetectedNotice("✨ Auto-detected Django application · Python 3.12 · PostgreSQL");
        return;
      }

      if (lower.includes("fastapi")) {
        setStack("python_fastapi");
        setVersion("python-3.13");
        setDatabase("postgres");
        setAutoDetectedNotice("✨ Auto-detected FastAPI application · Python 3.13 · PostgreSQL");
        return;
      }

      if (lower.includes("flask")) {
        setStack("python_flask");
        setVersion("python-3.13");
        setDatabase("postgres");
        setAutoDetectedNotice("✨ Auto-detected Flask application · Python 3.13 · PostgreSQL");
        return;
      }

      if (["node", "react", "next", "express", "nest", "vue", "svelte"].some((k) => lower.includes(k))) {
        setStack("node");
        setVersion("22");
        setAutoDetectedNotice("✨ Auto-detected Node.js project · Node 22 LTS");
        return;
      }

      if (lower.includes("docker")) {
        setStack("dockerfile");
        setVersion("");
        setAutoDetectedNotice("✨ Auto-detected Dockerfile project");
        return;
      }

      if (rawRepo.includes("/")) {
        try {
          const res = await github.detectStack({
            repo_full_name: rawRepo,
            branch: defaultBranch,
            installation_id: installationId || undefined,
          });
          if (res && res.detected && res.stack) {
            setStack(res.stack);
            if (res.version) setVersion(res.version);
            if (res.detected_database) setDatabase(res.detected_database);
            if (res.reason) setAutoDetectedNotice(`✨ ${res.reason}`);
          }
        } catch {
          // fallback
        }
      }
    }, 300);

    return () => clearTimeout(timer);
  }, [repoFullName, newRepoName, defaultBranch, repoMode, name, installationId]);

  // Two steps at GitHub: install the App (which repositories it may see), then sign in, so that GitHub itself tells us which of them are yours.
  const [accounts, setAccounts] = useState<{ id: string; account: string }[]>([]);
  const [owners, setOwners] = useState<{ owners: string[]; handle: string } | null>(null);
  const [owner, setOwner] = useState("");
  const goToGithub = async (where: "install" | "sign-in") => {
    try {
      const url = where === "install" ? (await github.installUrl()).install_url : (await github.oauthUrl()).oauth_url;
      persistDraft();
      window.location.href = url;
    } catch (err) {
      if (githubStatus !== "connected") setGithubStatus("not_configured");
      if (!(err instanceof ApiError && err.code === "github_not_configured")) toast(err instanceof ApiError ? err.message : "Could not start the GitHub connection.", "error");
    }
  };
  const showAccounts = (found: { id: string; account: string }[]) => {
    setAccounts(found);
    if (!found.length) return;
    setInstallationId((now) => (found.some((a) => a.id === now) ? now : found[0].id));
    setGithubStatus("connected");
  };

  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    const code = params.get("code");
    const state = params.get("state");
    const installed = params.has("installation_id");
    if (code || installed) window.history.replaceState({}, "", window.location.pathname);
    if (code && state) {
      github
        .connect(code, state)
        .then((r) => {
          setOwners(r);
          setOwner(r.owners[0] ?? "");
          showAccounts(r.installations);
          if (!r.installations.length) toast("You are signed in at GitHub, but the App is not installed on any account you can use. Press Connect GitHub to install it.", "info");
        })
        .catch((err) => toast(err instanceof ApiError ? err.message : "Could not read your GitHub account.", "error"));
      return;
    }
    if (installed) {
      void goToGithub("sign-in");
      return;
    }
    // Connected on an earlier project: no need to go through github.com again.
    github.installations().then((r) => showAccounts(r.installations)).catch(() => {});
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    if (githubStatus !== "connected" || !installationId) return;
    github.repos(installationId).then((res) => setRepos(res.repos)).catch(() => {});
  }, [githubStatus, installationId]);

  useEffect(() => {
    github.templates().then((res) => setTemplates(res.templates)).catch(() => {});
  }, []);

  const onSubmit = async (e: FormEvent) => {
    e.preventDefault();
    setError(null);
    setSubmitting(true);
    try {
      let finalRepoFullName = repoMode === "import" ? repoFullName : `pending/${newRepoName}`;
      let finalDefaultBranch = defaultBranch;
      let newInstallationId = "";
      if (repoMode === "create") {
        const template = templates.find((item) => item.stack === stack)?.template_repo;
        if (!owners || !template) {
          throw new ApiError(400, "Authorize GitHub repo creation first, and configure a template for this stack.", "github_repo_creation_not_ready");
        }
        const repo = await github.createRepo({ handle: owners.handle, owner: owner === owners.owners[0] ? "" : owner, template_repo: template, repo_name: newRepoName, private: true });
        if (!repo.installation_id) {
          setRepoMode("import");
          throw new ApiError(409, `Your repository ${repo.full_name} is made. Now give the GitHub App access to it ("Connect GitHub" or "Add another account or repository"), then choose it from the list.`, "app_not_installed");
        }
        newInstallationId = repo.installation_id;
        finalRepoFullName = repo.full_name;
        finalDefaultBranch = repo.default_branch || defaultBranch;
      }
      const project = await projectsApi.create({
        name,
        stack,
        stack_version: version || undefined,
        database,
        plan_id: planId,
        billing_period: billingPeriod,
        start_trial: selectedPlan?.allow_trial !== false,
        installation_id: newInstallationId ? newInstallationId : githubStatus === "connected" && installationId ? installationId : manualInstallationId,
        repo_full_name: finalRepoFullName,
        default_branch: finalDefaultBranch,
        region,
        staging_branch: stagingBranches[0] ?? "",
        staging_branches: stagingBranches.slice(0, effectiveStagingCount).filter(Boolean),
        repo_source: repoMode === "import" ? "imported" : "generated",
        runtime_config: runtimeConfig,
        ...(stack === "odoo" && edition === "enterprise"
          ? { edition, enterprise_confirmed: eeConfirmed, enterprise_repo: eeOwn.repo.trim(), enterprise_branch: eeOwn.branch.trim(), enterprise_token: eeOwn.token.trim() }
          : {}),
      });
      try {
        sessionStorage.removeItem(DRAFT_STORAGE_KEY);
      } catch {
        // best-effort cleanup only
      }
      toast(project.subscription?.status === "awaiting_payment" ? `${project.name} is ready. It starts as soon as you pay.` : `${project.name} is provisioning`, "success");
      navigate(`/projects/${project.id}`);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not create project.");
    } finally {
      setSubmitting(false);
    }
  };

  const visibleStacks = stackCatalog.length > 0 ? stackCatalog.map((item) => item.stack) : STACKS;
  const databaseOptions = databaseOptionsFor(stack, stackCatalog, databaseCatalog);
  const versionOptions = versionOptionsFor(stack, stackCatalog);
  const selectedPlan = plans.find((p) => p.id === planId);
  const currency = selectedPlan?.currency_code ?? "USD";
  const stackRegions = stackConfigFor(stack, stackCatalog)?.regions ?? [];
  const allowedRegions = stackRegions.length ? regions.filter((r) => stackRegions.includes(r.code)) : regions;
  useEffect(() => {
    if (allowedRegions.length && !allowedRegions.some((r) => r.code === region)) setRegion(allowedRegions[0].code);
  }, [allowedRegions, region]);
  const selectedRegion = regions.find((r) => r.code === region);
  const includedStagingCount = selectedPlan?.included_staging_count ?? 0;
  const maxStagingCount = includedStagingCount + 3;
  const effectiveStagingCount = Math.min(stagingCount, maxStagingCount);
  const extraStagingCount = Math.max(0, effectiveStagingCount - includedStagingCount);
  const baseCents = selectedPlan ? (billingPeriod === "monthly" ? selectedPlan.price_monthly_cents : selectedPlan.price_annual_cents) : 0;
  const extraStagingCents = selectedPlan
    ? extraStagingCount * (billingPeriod === "monthly" ? selectedPlan.extra_staging_monthly_cents : selectedPlan.extra_staging_annual_cents)
    : 0;
  const regionCents = selectedPlan ? planCents(selectedPlan, billingPeriod === "annual", region, selectedRegion?.monthly_adjustment_cents) - baseCents : 0;
  const totalCents = baseCents + extraStagingCents + regionCents;

  const setStagingBranchAt = (index: number, value: string) => {
    setStagingBranches((current) => {
      const next = [...current];
      next[index] = value;
      return next;
    });
  };

  return (
    <div className="page create-page">
      <Breadcrumbs items={[{ label: "Projects", to: "/dashboard" }, { label: "Deploy a project" }]} />
      <h1 style={{ marginBottom: 4 }}>Deploy a project</h1>
      <p className="muted" style={{ marginBottom: 26 }}>
        Production and staging are provisioned automatically{selectedPlan?.allow_trial === false ? ". This plan has no free trial: your project starts when it is paid." : `, with a ${brand.trial_days}-day free trial.`}
      </p>

      <div className="create-layout">
      <form onSubmit={onSubmit}>
        <div className="card card-pad" style={{ marginBottom: 16 }}>
          <h2 style={{ marginBottom: 14 }}>1. Project</h2>
          <div className="form-field">
            <label>Project name</label>
            <input className="input" required value={name} onChange={(e) => setName(e.target.value)} placeholder="acme-erp" />
          </div>

          <div className="form-field">
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 6 }}>
              <label style={{ margin: 0 }}>Stack</label>
              {autoDetectedNotice && (
                <span
                  style={{
                    fontSize: "0.78rem",
                    color: "var(--color-success, #10b981)",
                    background: "rgba(16, 185, 129, 0.12)",
                    border: "1px solid rgba(16, 185, 129, 0.25)",
                    padding: "2px 8px",
                    borderRadius: 999,
                    fontWeight: 600,
                  }}
                >
                  {autoDetectedNotice}
                </span>
              )}
            </div>
            <div className="option-grid">
              {visibleStacks.map((s) => {
                const config = stackCatalog.find((item) => item.stack === s);
                const subtitle =
                  s === "odoo"
                    ? config?.subtitle && !config.subtitle.includes("17")
                      ? `${config.subtitle} (17 · 18 · 19 · 20)`
                      : config?.subtitle || STACK_SUBTITLES[s]
                    : config?.subtitle ?? STACK_SUBTITLES[s];
                return (
                <div
                  key={s}
                  className={`option-card ${stack === s ? "selected" : ""}`}
                  onClick={() => {
                    setAutoDetectedNotice(null);
                    setStack(s);
                    setVersion(defaultVersionFor(s, stackCatalog));
                  }}
                >
                  <div className="option-icon">
                    {config?.logo_url ? <img src={config.logo_url} alt="" width={20} height={20} style={{ objectFit: "contain" }} /> : <StackIcon stack={s} size={16} />}
                  </div>
                  <div className="option-title">{config?.label ?? stackLabel(s)}{config?.staff_only && <span className="faint"> (staff only)</span>}</div>
                  <div className="option-sub">{subtitle}</div>
                </div>
                );
              })}
            </div>
          </div>

          {versionOptions.length > 0 && (
            <div className="form-field">
              <label>Version</label>
              <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
                {versionOptions.map((v) => (
                  <button
                    type="button"
                    key={v.value}
                    disabled={!v.available}
                    onClick={() => setVersion(v.value)}
                    className={`segmented-option ${version === v.value ? "active" : ""}`}
                    style={{ border: "1px solid var(--border)", opacity: v.available ? 1 : 0.5, cursor: v.available ? "pointer" : "not-allowed" }}
                    title={v.note}
                  >
                    {v.label}
                    {v.note ? ` · ${v.note}` : ""}
                  </button>
                ))}
              </div>
            </div>
          )}

          {!stack.startsWith("source:") && <div className="form-field">
            <label>Database</label>
            <span className="hint" style={{ display: "block", marginBottom: 8 }}>
              Each database runs in its own container with its own storage and its own backups, next to your app. The connection details reach your app as environment variables. Pick "No database" for a front-end only site, or if you bring your own database.
            </span>
            <div className="option-grid database-option-grid">
              {databaseOptions.map((db) => {
                const selected = database === db.key;
                const forced = stack === "odoo" && db.key === "postgres";
                return (
                  <button
                    type="button"
                    key={db.key}
                    disabled={stack === "odoo" && db.key !== "postgres"}
                    className={`option-card db-option-card ${selected ? "selected" : ""}`}
                    onClick={() => {
                      if (stack !== "odoo" || db.key === "postgres") setDatabase(db.key);
                    }}
                  >
                    <div className="option-icon">
                      {selected ? <Check size={15} /> : <Database size={15} />}
                    </div>
                    <div className="option-title">{db.label}</div>
                    <div className="option-sub">{forced ? "Required for Odoo" : db.description}</div>
                  </button>
                );
              })}
            </div>
            <span className="hint">
              Firestore and other managed-only databases are connected through environment variables after project creation.
            </span>
          </div>}

          <div className="form-field" style={{ marginTop: 4 }}>
            <label>GitHub repository</label>

            <div className="segmented" style={{ marginBottom: 10 }}>
              <button type="button" className={`segmented-option ${repoMode === "import" ? "active" : ""}`} onClick={() => setRepoMode("import")}>
                Import existing repository
              </button>
              <button type="button" className={`segmented-option ${repoMode === "create" ? "active" : ""}`} onClick={() => setRepoMode("create")}>
                Create a new repository
              </button>
            </div>

            {githubStatus !== "connected" && (
              <div className="card card-pad" style={{ marginBottom: 10 }}>
                <div style={{ display: "flex", justifyContent: "space-between", gap: 12, alignItems: "center", flexWrap: "wrap" }}>
                  <div style={{ flex: "1 1 240px" }}>
                    <div style={{ fontWeight: 700, marginBottom: 3 }}>GitHub App connection</div>
                    <p className="muted">Choose at GitHub which repositories may be deployed here. You then pick one from a list. Nothing else on your account can be read.</p>
                  </div>
                  <AsyncButton type="button" className="btn btn-secondary btn-sm" onClick={() => goToGithub("install")} pendingLabel="Connecting…">
                    <GitBranch size={14} />
                    Connect GitHub
                  </AsyncButton>
                </div>
                {githubStatus === "not_configured" && (
                  <p className="muted" style={{ marginTop: 8 }}>
                    GitHub App credentials are not set on this local machine yet. Add the app credentials in deployment
                    secrets, then this becomes the real repository picker.
                  </p>
                )}
              </div>
            )}

            {repoMode === "import" ? (
              <>
                {githubStatus === "connected" && (
                  <div className="deploy-tools">
                    {accounts.length > 1 && (
                      <select className="input" aria-label="GitHub account" value={installationId ?? ""} onChange={(e) => { setInstallationId(e.target.value); setRepoFullName(""); }}>
                        {accounts.map((a) => <option key={a.id} value={a.id}>{a.account}</option>)}
                      </select>
                    )}
                    <button type="button" className="btn-ghost btn-sm" onClick={() => goToGithub("sign-in")}>Refresh from GitHub</button>
                    <button type="button" className="btn-ghost btn-sm" onClick={() => goToGithub("install")}>Add another account or repository</button>
                  </div>
                )}
                {githubStatus === "connected" && repos.length > 0 ? (
                  <div style={{ position: "relative" }}>
                    {repos.length > 15 && <input className="input" type="search" aria-label="Find a repository" placeholder={`Find in ${repos.length} repositories`} value={repoFind} onChange={(e) => setRepoFind(e.target.value)} style={{ marginBottom: 6 }} />}
                    <select
                      className="input"
                      value={repoFullName}
                      onChange={(e) => {
                        setRepoFullName(e.target.value);
                        const selected = repos.find((r) => r.full_name === e.target.value);
                        if (selected) setDefaultBranch(selected.default_branch);
                      }}
                      required
                    >
                      <option value="">Select a repository…</option>
                      {repos.filter((r) => r.full_name === repoFullName || r.full_name.toLowerCase().includes(repoFind.trim().toLowerCase())).map((r) => (
                        <option key={r.full_name} value={r.full_name}>
                          {r.full_name}
                        </option>
                      ))}
                    </select>
                    <ChevronDown size={14} style={{ position: "absolute", right: 10, bottom: 11, pointerEvents: "none", color: "var(--text-faint)" }} />
                  </div>
                ) : (
                  <div>
                    <div className="repo-picker-placeholder">
                      <GitBranch size={15} />
                      {githubStatus === "connected" ? "No repository found. Give the App access to one at GitHub, then refresh." : "Your repositories appear here after you connect GitHub."}
                    </div>
                    <input
                      className="input"
                      required
                      placeholder="owner/repository"
                      value={repoFullName}
                      onChange={(e) => setRepoFullName(e.target.value)}
                    />
                  </div>
                )}
              </>
            ) : (
              <div>
                <input
                  className="input"
                  required
                  placeholder="my-new-repo"
                  value={newRepoName}
                  onChange={(e) => setNewRepoName(e.target.value)}
                />
                <p className="hint" style={{ marginTop: 6 }}>
                  In production this creates a GitHub repository from your selected stack template, then connects it to this project.
                </p>
                {owners ? (
                  <div style={{ marginTop: 8 }}>
                    <label htmlFor="repo-owner">Create it in</label>
                    <select id="repo-owner" className="input" value={owner} onChange={(e) => setOwner(e.target.value)}>
                      {owners.owners.map((o, i) => <option key={o} value={o}>{o}{i === 0 ? " (your account)" : ""}</option>)}
                    </select>
                    <p className="hint">Install the GitHub App on that account too, or pushes will not deploy.</p>
                  </div>
                ) : (
                  <AsyncButton type="button" className="btn btn-secondary btn-sm" style={{ marginTop: 8 }} onClick={() => goToGithub("sign-in")} pendingLabel="Connecting…">
                    <GitBranch size={13} />
                    Authorize GitHub repo creation
                  </AsyncButton>
                )}
              </div>
            )}
          </div>

          {STACK_PROFILES[stack] && stack !== "odoo" && (
            <div className="stack-settings">
              <h3>{STACK_PROFILES[stack]!.title}</h3>
              <p className="muted">{STACK_PROFILES[stack]!.intro}</p>
              {(PRESETS[stack]?.length ?? 0) > 0 && (
                <div className="preset-row" role="group" aria-label="Quick presets">
                  {PRESETS[stack]!.map((pr) => (
                    <button key={pr.id} type="button" className={`preset-chip${presetId === pr.id ? " active" : ""}`} aria-pressed={presetId === pr.id} onClick={() => { setPresetId(pr.id); setRuntimeConfig((c) => ({ ...c, ...pr.config })); }}>
                      <strong>{pr.label}</strong><span>{pr.note}</span>
                    </button>
                  ))}
                </div>
              )}
              {STACK_PROFILES[stack]!.basic.length > 0 && (
                <div className="runtime-grid">
                  {STACK_PROFILES[stack]!.basic.map((key) => (
                    <div className="form-field" key={key}>
                      <label>{FIELD_META[key].label}</label>
                      <input className="input mono" type={FIELD_META[key].number ? "number" : "text"} value={String(runtimeConfig[key] ?? "")} placeholder={FIELD_META[key].placeholder}
                        onChange={(e) => setRuntimeConfig({ ...runtimeConfig, [key]: FIELD_META[key].number ? Number(e.target.value) : e.target.value })} />
                    </div>
                  ))}
                </div>
              )}
              {STACK_PROFILES[stack]!.advanced.length > 0 && (
                <details className="advanced-fold">
                  <summary>Advanced</summary>
                  <div className="runtime-grid">
                    {STACK_PROFILES[stack]!.advanced.map((key) => (
                      <div className="form-field" key={key}>
                        <label>{FIELD_META[key].label}</label>
                        <input className="input mono" type={FIELD_META[key].number ? "number" : "text"} value={String(runtimeConfig[key] ?? "")} placeholder={FIELD_META[key].placeholder}
                          onChange={(e) => setRuntimeConfig({ ...runtimeConfig, [key]: FIELD_META[key].number ? Number(e.target.value) : e.target.value })} />
                      </div>
                    ))}
                  </div>
                </details>
              )}
            </div>
          )}

          {stack === "odoo" && (
            <div className="form-field edition-picker">
              <label>Odoo edition</label>
              <div className="edition-options" role="radiogroup" aria-label="Odoo edition">
                {(["community", "enterprise"] as const).map((ed) => (
                  <button
                    key={ed}
                    type="button"
                    role="radio"
                    aria-checked={edition === ed}
                    className={`edition-option${edition === ed ? " active" : ""}`}
                    onClick={() => {
                      setEdition(ed);
                      if (ed === "enterprise" && !eeAvail) projectsApi.enterpriseAvailability().then(setEeAvail).catch(() => setEeAvail({ platform: false, own_allowed: false }));
                    }}
                  >
                    <strong>{ed === "community" ? "Community" : "Enterprise"}</strong>
                    <span>{ed === "community" ? "Free, open source modules." : "Adds the Enterprise addons when your app is built. Needs your Odoo subscription."}</span>
                  </button>
                ))}
              </div>
              {edition === "enterprise" && (
                <div className="edition-detail">
                  {eeAvail && !eeAvail.platform && !eeAvail.own_allowed && <p className="error-text">Odoo Enterprise is not set up on this platform yet. Ask the operator, or choose Community.</p>}
                  {eeAvail && eeAvail.platform && <p className="hint">The Enterprise addons for your Odoo version are added for you.</p>}
                  {eeAvail?.own_allowed && (
                    <div className="runtime-grid">
                      <div className="form-field"><label>Your Enterprise repository{eeAvail.platform ? " (optional)" : ""}</label><input className="input mono" placeholder="owner/name" value={eeOwn.repo} onChange={(e) => setEeOwn({ ...eeOwn, repo: e.target.value })} /></div>
                      <div className="form-field"><label>Branch (blank = the Odoo version)</label><input className="input mono" placeholder="18.0" value={eeOwn.branch} onChange={(e) => setEeOwn({ ...eeOwn, branch: e.target.value })} /></div>
                      <div className="form-field"><label>Read-only access token</label><input className="input mono" type="password" autoComplete="off" value={eeOwn.token} onChange={(e) => setEeOwn({ ...eeOwn, token: e.target.value })} /></div>
                    </div>
                  )}
                  <label className="check-row"><input type="checkbox" checked={eeConfirmed} onChange={(e) => setEeConfirmed(e.target.checked)} /> I hold an Odoo Enterprise subscription for this project.</label>
                </div>
              )}
            </div>
          )}

          {stack === "odoo" && (
            <details className="advanced-fold">
              <summary>Advanced Odoo options <span className="muted">(the defaults are fine; you can change them later in Settings)</span></summary>
            <div className="runtime-grid">
              <div className="form-field">
                <label>Addons paths</label>
                <input className="input mono" value={runtimeConfig.odoo_addons_paths.join(", ")} onChange={(e) => setRuntimeConfig({ ...runtimeConfig, odoo_addons_paths: e.target.value.split(",").map((item) => item.trim()).filter(Boolean) })} />
              </div>
              <div className="form-field">
                <label>Filestore path</label>
                <input className="input mono" value={runtimeConfig.odoo_filestore_path} onChange={(e) => setRuntimeConfig({ ...runtimeConfig, odoo_filestore_path: e.target.value })} />
              </div>
              <div className="form-field">
                <label>Module update policy</label>
                <select className="input" value={runtimeConfig.odoo_update_policy} onChange={(e) => setRuntimeConfig({ ...runtimeConfig, odoo_update_policy: e.target.value as ProjectRuntimeConfig["odoo_update_policy"] })}>
                  <option value="changed_modules">Changed modules only</option>
                  <option value="manual">Manual list</option>
                  <option value="none">No module update</option>
                </select>
              </div>
              <div className="form-field">
                <label>Manual modules</label>
                <input className="input mono" value={runtimeConfig.odoo_modules.join(", ")} onChange={(e) => setRuntimeConfig({ ...runtimeConfig, odoo_modules: e.target.value.split(",").map((item) => item.trim()).filter(Boolean) })} placeholder="sale, account" />
              </div>
            </div>
            </details>
          )}

          <div style={{ display: "flex", gap: 12 }}>
            <div className="form-field" style={{ flex: 1 }}>
              <label>Production branch</label>
              <input className="input" required value={defaultBranch} onChange={(e) => setDefaultBranch(e.target.value)} />
              <span className="hint">Pushing to this branch deploys your live site.</span>
            </div>
            <div className="form-field" style={{ flex: 1 }}>
              <label>Staging environments</label>
              <select className="input" value={effectiveStagingCount} onChange={(e) => setRequestedStagingCount(Number(e.target.value))}>
                {Array.from({ length: maxStagingCount + 1 }, (_, count) => (
                  <option key={count} value={count}>
                    {count === 0 ? "No staging" : `${count} staging ${count === 1 ? "environment" : "environments"}${count > includedStagingCount ? " · paid add-on" : ""}`}
                  </option>
                ))}
              </select>
              {selectedPlan && (
                <span className="hint">
                  {includedStagingCount} included. Extra staging: {formatPrice(selectedPlan.extra_staging_monthly_cents, currency)}/mo each. A staging is a private copy of your site on its own branch, with a copy of production data and emails switched off, for trying changes safely.
                </span>
              )}
            </div>
          </div>

          <div className="form-field">
            <label>Region / provider</label>
            <span className="hint" style={{ display: "block", marginBottom: 8 }}>Where your app runs. Pick the one closest to your users.{selectedPlan?.requires_dedicated_server ? " This plan runs on its own server." : ""}</span>
            {regions.length > 0 ? (
              <div className="region-grid">
                {allowedRegions.map((r) => (
                  <button
                    type="button"
                    key={r.code}
                    className={`region-card ${region === r.code ? "selected" : ""}`}
                    onClick={() => setRegion(r.code)}
                  >
                    <Cloud size={16} />
                    <span>
                      <strong>{r.label}</strong>
                      <small>
                        {r.provider || "provider"} · {r.provider_region || r.code}{selectedPlan?.requires_dedicated_server ? "" : ` · ${r.available_capacity.servers} server(s)`}
                      </small>
                    </span>
                    {r.monthly_adjustment_cents !== 0 && <em>{formatPrice(r.monthly_adjustment_cents, currency)}/mo</em>}
                  </button>
                ))}
              </div>
            ) : (
              <div className="repo-picker-placeholder">
                <Server size={15} />
                No active deployment regions configured yet. Add provider accounts, regions, and servers in Django admin.
              </div>
            )}
          </div>

          {effectiveStagingCount > 0 && (
            <div className="staging-branches-grid">
              {Array.from({ length: effectiveStagingCount }, (_, index) => (
                <div className="form-field" key={index}>
                  <label>{index === 0 ? "Staging branch" : `Staging ${index + 1} branch`}</label>
                  <input
                    className="input"
                    required
                    value={stagingBranches[index] ?? ""}
                    onChange={(e) => setStagingBranchAt(index, e.target.value)}
                    placeholder={index === 0 ? "staging" : `staging-${index + 1}`}
                  />
                </div>
              ))}
            </div>
          )}
        </div>

        <div className="card card-pad" style={{ marginBottom: 16 }}>
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 14 }}>
            <h2>2. Plan</h2>
            <div className="segmented">
              {(["monthly", "annual"] as const).map((period) => (
                <button
                  type="button"
                  key={period}
                  onClick={() => setBillingPeriod(period)}
                  className={`segmented-option ${billingPeriod === period ? "active" : ""}`}
                >
                  {period === "monthly" ? "Monthly" : "Annual"}
                </button>
              ))}
            </div>
          </div>

          <Note title="How the plan works">
            The plan sets production CPU, RAM and storage, how many staging copies are included, and how often backups run. You can change it at any time and add RAM, storage or staging later. Prices are per project. Plans that offer a free trial give you everything during it, and you only pay if you keep the project after it ends.
          </Note>

          {plans.length === 0 && <p className="muted">No plans available for this stack yet.</p>}

          <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
            {plans.filter((p) => !p.region_codes?.length || !region || p.region_codes.includes(region)).map((p) => {
              const cents = planCents(p, billingPeriod === "annual", region, selectedRegion?.monthly_adjustment_cents);
              const selected = planId === p.id;
              return (
                <div
                  key={p.id}
                  className={`option-card ${selected ? "selected" : ""}`}
                  style={{ flexDirection: "row", alignItems: "center", justifyContent: "space-between", cursor: "pointer" }}
                  onClick={() => setPlanId(p.id)}
                >
                  <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
                    <div className="option-icon">{selected ? <Check size={15} /> : null}</div>
                    <div>
                      <div className="option-title">{p.name}</div>
                      <div className="option-sub">
                        {p.production_cpu} vCPU · {(p.production_ram_mb / 1024).toFixed(1)}GB RAM · {p.storage_gb}GB storage
                        {` · ${p.included_staging_count} staging included`}
                      </div>
                    </div>
                  </div>
                  <div style={{ fontWeight: 700 }}>
                    {formatPrice(cents, p.currency_code)}
                    <span className="faint">/{billingPeriod === "monthly" ? "mo" : "yr"}</span>
                  </div>
                </div>
              );
            })}
          </div>

          {selectedPlan && (
            <div className="quote-card">
              <div>
                <strong>Project quote</strong>
                <p className="muted">
                  Base plan + selected region + paid staging add-ons. RAM and storage add-ons are stored per subscription and can be exposed in billing next.
                </p>
              </div>
              <div className="quote-total">
                {formatPrice(totalCents, currency)}
                <span>/{billingPeriod === "monthly" ? "mo" : "yr"}</span>
              </div>
            </div>
          )}

          <p className="muted" style={{ marginTop: 14 }}>
            {selectedPlan?.allow_trial === false ? "This plan has no free trial. Your project starts when the first payment has arrived." : `You start with a ${brand.trial_days}-day free trial and pay only if you keep the project.`}
          </p>
        </div>

        {error && <p className="error-text" style={{ marginBottom: 14 }}>{error}</p>}

        <button className="btn" type="submit" disabled={submitting || !planId} style={{ width: "100%", justifyContent: "center", padding: "11px" }}>
          <Plus size={15} />
          {submitting ? "Provisioning…" : "Deploy project"}
        </button>
      </form>

      <aside className="create-summary" aria-label="Summary of your project">
        <div className="card card-pad">
          <h2 style={{ marginTop: 0 }}>Your project</h2>
          <dl className="summary-list">
            <div><dt>Name</dt><dd>{name || <span className="faint">not set yet</span>}</dd></div>
            <div><dt>Stack</dt><dd>{stackConfigFor(stack, stackCatalog)?.label ?? stackLabel(stack)}{version ? ` ${version}` : ""}{stack === "odoo" ? ` · ${edition === "enterprise" ? "Enterprise" : "Community"}` : ""}</dd></div>
            <div><dt>Database</dt><dd>{databaseOptions.find((d) => d.key === database)?.label ?? database}</dd></div>
            <div><dt>Repository</dt><dd>{(repoMode === "import" ? repoFullName : newRepoName) || <span className="faint">choose one below</span>}</dd></div>
            <div><dt>Region</dt><dd>{selectedRegion?.label ?? region ?? "Default"}</dd></div>
            <div><dt>Plan</dt><dd>{selectedPlan?.name ?? <span className="faint">choose a plan</span>}</dd></div>
          </dl>
          {selectedPlan && (
            <div className="summary-sizes">
              <div><strong>{selectedPlan.production_cpu}</strong><span>CPU (production)</span></div>
              <div><strong>{Math.round(selectedPlan.production_ram_mb / 1024 * 10) / 10} GB</strong><span>RAM (production)</span></div>
              <div><strong>{selectedPlan.storage_gb} GB</strong><span>storage</span></div>
              <div><strong>{effectiveStagingCount}</strong><span>staging env.</span></div>
            </div>
          )}
          <div className="summary-total">
            <span>{billingPeriod === "monthly" ? "Per month" : "Per year"}</span>
            <strong>{selectedPlan ? formatPrice(totalCents, currency).replace("/mo", "") : "—"}</strong>
          </div>
          <p className="faint" style={{ margin: "6px 0 0" }}>{brand.trial_days}-day free trial. Nothing is charged today.</p>
        </div>

        <div className="card card-pad">
          <h3 style={{ marginTop: 0 }}>What happens next</h3>
          <ol className="next-steps">
            <li><span>1</span> We create production and {Math.max(effectiveStagingCount, 1)} staging environment{effectiveStagingCount === 1 ? "" : "s"}.</li>
            <li><span>2</span> Your code is cloned from GitHub and built in its own container.</li>
            <li><span>3</span> A new version must pass its health check before it goes live.</li>
            <li><span>4</span> You get a free address with HTTPS right away.</li>
          </ol>
          <ul className="ready-list">
            <li className={name ? "done" : ""}>Project named</li>
            <li className={(repoMode === "import" ? repoFullName : newRepoName) ? "done" : ""}>Repository chosen</li>
            <li className={planId ? "done" : ""}>Plan chosen</li>
          </ul>
        </div>
      </aside>
      </div>
    </div>
  );
}
