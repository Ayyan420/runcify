import {
  Activity,
  AlertCircle,
  AlertTriangle,
  Archive,
  CheckCircle2,
  Clock,
  Cpu,
  Database,
  ExternalLink,
  FileText,
  Gauge,
  GitBranch,
  ChevronDown,
  Copy,
  Globe,
  HardDrive,
  History,
  Info,
  ListChecks,
  LogIn,
  Network,
  Pause,
  Play,
  Plus,
  RefreshCw,
  Rocket,
  Server,
  Settings,
  ShieldAlert,
  ShieldCheck,
  Terminal,
  Trash2,
  Upload,
  Users,
  X,
} from "lucide-react";
import { useCallback, useEffect, useRef, useState, type FormEvent } from "react";
import { createPortal } from "react-dom";
import { useNavigate, useParams } from "react-router-dom";
import { billing, environments as environmentsApi, projects as projectsApi, support as supportApi } from "../api/endpoints";
import type { Webhook } from "../api/endpoints";
import type { CustomRole, EnterpriseInfo } from "../api/types";
import type {
  Backup,
  DateRange,
  Deployment,
  DeploymentStatus,
  Domain,
  Environment,
  EnvironmentMetrics,
  EnvironmentSecret,
  InspectImportResponse,
  LogLine as LogLineType,
  MetricPoint,
  Plan,
  Project,
  ProjectInvitation,
  ProjectMember,
  ProjectRuntimeConfig,
  ShellConnectInfo,
  SlowRoute,
} from "../api/types";
import { ApiError } from "../api/client";
import { BarChart } from "../components/BarChart";
import { Breadcrumbs } from "../components/Breadcrumbs";
import { DateRangeSelector } from "../components/DateRangeSelector";
import { BackupAccessCard } from "../components/BackupAccessCard";
import { EmbeddedTerminal } from "../components/EmbeddedTerminal";
import { EmptyState } from "../components/EmptyState";
import { AsyncButton } from "../components/AsyncButton";
import { ConfirmDialog } from "../components/ConfirmDialog";
import { Skeleton } from "../components/Skeleton";
import { StackIcon, stackLabel } from "../components/StackIcon";
import { StatusPill } from "../components/StatusPill";
import { UptimeCard } from "../components/UptimeCard";
import { DangerZone } from "../components/DangerZone";
import { BuildLogPanel } from "../components/BuildLogPanel";
import { CloneDialog } from "../components/CloneDialog";
import { useToast } from "../context/ToastContext";
import { Guide, Note } from "../components/Guide";

type Tab = "overview" | "monitor" | "deployments" | "logs" | "shell" | "backups" | "domains" | "settings" | "team" | "features";

function timeAgo(iso: string) {
  const diffMs = Date.now() - new Date(iso).getTime();
  const mins = Math.round(diffMs / 60000);
  if (mins < 1) return "just now";
  if (mins < 60) return `${mins}m ago`;
  const hrs = Math.round(mins / 60);
  if (hrs < 24) return `${hrs}h ago`;
  return `${Math.round(hrs / 24)}d ago`;
}

function primaryDomain(env: Environment) {
  return env.domains.find((d) => d.kind === "default_subdomain") ?? env.domains[0] ?? null;
}

function OverviewTab({
  env,
  onRedeploy,
  deploying,
  onRefreshStaging,
  refreshingStaging,
  onChanged,
  onGo,
}: {
  env: Environment;
  onChanged: () => void;
  onGo?: (tab: Tab) => void;
  onRedeploy: () => void;
  deploying: boolean;
  onRefreshStaging: () => void;
  refreshingStaging: boolean;
}) {
  const domain = primaryDomain(env);
  const toast = useToast();
  const [confirmRefresh, setConfirmRefresh] = useState(false);
  const [powerBusy, setPowerBusy] = useState(false);
  const [latest, setLatest] = useState<Deployment | null | undefined>(undefined);
  const [awake, setAwake] = useState(!!env.keep_awake);
  useEffect(() => { setAwake(!!env.keep_awake); }, [env.id, env.keep_awake]);
  useEffect(() => {
    setLatest(undefined);
    environmentsApi.deployments(env.id).then((r) => setLatest(r.results[0] ?? null)).catch(() => setLatest(null));
  }, [env.id, env.status]);
  const projectIdFromRoute = useParams<{ id: string }>().id;
  const [branchNames, setBranchNames] = useState<string[]>([]);
  const loadBranches = () => {
    if (branchNames.length) return;
    projectsApi.branches(projectIdFromRoute ?? "").then((d) => setBranchNames(d.branches)).catch(() => {});
  };
  const power = async (action: "sleep" | "wake" | "restart") => {
    setPowerBusy(true);
    try {
      await environmentsApi[action](env.id);
      toast(action === "wake" ? "Environment is starting." : action === "restart" ? "Environment restarted." : "Environment is asleep.", "success");
      onChanged();
    } catch (err) {
      toast(err instanceof ApiError ? err.message : `Could not ${action} the environment.`, "error");
    } finally {
      setPowerBusy(false);
    }
  };

  return (
    <div className="card card-pad">
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "flex-start", flexWrap: "wrap", gap: 12, marginBottom: 18 }}>
        <div>
          <div style={{ display: "flex", alignItems: "center", gap: 8, marginBottom: 4 }}>
            <StatusPill status={env.status} />
            <span className="muted" style={{ whiteSpace: "nowrap" }}>branch: {env.branch}</span>
          </div>
          {domain && (
            <a href={`https://${domain.hostname}`} target="_blank" rel="noreferrer" style={{ display: "inline-flex", alignItems: "center", gap: 5, fontWeight: 600 }}>
              {domain.hostname}
              <ExternalLink size={13} />
            </a>
          )}
        </div>
        <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
      {env.kind === "staging" && (
            <button
              className="btn btn-secondary"
              onClick={() => {
                if (!confirmRefresh) {
                  setConfirmRefresh(true);
                  setTimeout(() => setConfirmRefresh(false), 4000);
                  return;
                }
                setConfirmRefresh(false);
                onRefreshStaging();
              }}
              disabled={refreshingStaging}
            >
              <RefreshCw size={14} className={refreshingStaging ? "spin" : ""} />
              {refreshingStaging ? "Rebuilding…" : confirmRefresh ? "Confirm rebuild?" : "Refresh from production"}
            </button>
          )}
          {env.status === "sleeping" && (
            <button className="btn" onClick={() => power("wake")} disabled={powerBusy}>
              {powerBusy ? "Waking…" : "Wake"}
            </button>
          )}
          {env.status === "running" && (
            <button className="btn btn-secondary" onClick={() => power("restart")} disabled={powerBusy} title="Stop and start the container again without building. Takes a few seconds.">
              {powerBusy ? "Working…" : "Restart"}
            </button>
          )}
          {env.kind !== "production" && env.status === "running" && (
            <button className="btn btn-secondary" onClick={() => power("sleep")} disabled={powerBusy} title="Stop it to save resources. Data is kept.">
              Sleep
            </button>
          )}
          <button className="btn btn-secondary" onClick={onRedeploy} disabled={deploying}>
            <RefreshCw size={14} className={deploying ? "spin" : ""} />
            {deploying ? "Deploying…" : "Redeploy"}
          </button>
        </div>
      </div>

      {env.kind !== "production" && (
        <div className="env-controls">
          <label className="check-row"><input type="checkbox" checked={awake} onChange={async (e) => { const v = e.target.checked; setAwake(v); try { await environmentsApi.keepAwake(env.id, v); toast(v ? "It will not be put to sleep." : "It may sleep when idle again.", "success"); onChanged(); } catch (err) { setAwake(!v); toast(err instanceof Error ? err.message : "Could not change it", "error"); } }} /> Never put this to sleep</label>
          <form className="branch-form" onSubmit={async (e) => { e.preventDefault(); const v = String(new FormData(e.currentTarget).get("branch") || "").trim(); if (!v) return; try { const r = await environmentsApi.changeBranch(env.id, v); toast(r.message, "success"); onChanged(); } catch (err) { toast(err instanceof Error ? err.message : "Could not change the branch", "error"); } }}>
            <input className="input mono" name="branch" list={`branches-${env.id}`} placeholder={`Use another branch (now ${env.branch})`} aria-label="Another branch" onFocus={loadBranches} autoComplete="off" />
            <datalist id={`branches-${env.id}`}>{branchNames.map((b) => <option key={b} value={b} />)}</datalist>
            <button className="btn btn-secondary btn-sm">Switch branch</button>
          </form>
        </div>
      )}

      <p className="muted" style={{ margin: "0 0 16px", maxWidth: "70ch" }}>
        {env.kind === "production"
          ? "This is your live site. It is deployed when you push to its branch or press Redeploy, with a safety backup first. Only owners and admins can change it, and it never goes to sleep."
          : env.kind === "development"
            ? "A development environment starts empty: no production data is copied in. It is for trying a branch on its own, and it goes to sleep when nobody uses it. Wake it with one click."
            : null}
      </p>

      {env.kind === "staging" && (
        <p className="muted" style={{ marginBottom: 16 }}>
          Rebuilds this environment from production's latest backup and neutralizes outbound
          integrations (mail, cron jobs, payment keys, webhooks) so nothing fires for real. Staging
          goes to sleep after a quiet period to save resources; press Wake to start it again.
        </p>
      )}

      <div className="meta-tiles">
        <div className="meta-tile"><Globe size={16} /><div><div className="faint">Region</div><strong>{env.region ?? "—"}</strong></div></div>
        <div className="meta-tile"><ShieldCheck size={16} /><div><div className="faint">SSL</div><strong style={{ textTransform: "capitalize" }}>{domain?.ssl_status ?? "—"}</strong></div></div>
        <div className="meta-tile"><History size={16} /><div><div className="faint">Created</div><strong>{timeAgo(env.created_at)}</strong></div></div>
        {domain?.hostname && (
          <button type="button" className="meta-tile meta-copy" title="Copy the address" onClick={() => { navigator.clipboard?.writeText(`https://${domain.hostname}`); }}>
            <Copy size={16} /><div><div className="faint">Address</div><strong>Copy link</strong></div>
          </button>
        )}
      </div>
      <div className="overview-grid">
        <div className="card card-pad">
          <h3 style={{ marginTop: 0 }}>Latest deployment</h3>
          {latest === undefined && <p className="faint">Loading…</p>}
          {latest === null && <p className="muted">Nothing has been deployed here yet. Press Redeploy, or push to the {env.branch} branch.</p>}
          {latest && (
            <div className="latest-deploy">
              <StatusPill status={latest.status} />
              <div>
                <div style={{ fontWeight: 700 }}>{latest.commit_message || "Manual deploy"}</div>
                <div className="faint">{latest.git_commit_sha.slice(0, 7)} · {latest.triggered_by}{latest.commit_author ? ` · ${latest.commit_author}` : ""} · {timeAgo(latest.created_at)}</div>
              </div>
              <button type="button" className="btn btn-secondary btn-sm" onClick={() => onGo?.("deployments")}>History</button>
            </div>
          )}
        </div>
        <div className="quick-grid" aria-label="Jump to">
          {([["logs", FileText, "Read the logs"], ["backups", Archive, "Backups"], ["shell", Terminal, "Open a shell"], ["domains", Globe, "Domains"]] as const).map(([k, Icon, label]) => (
            <button key={k} type="button" className="quick-tile" onClick={() => onGo?.(k as Tab)}><Icon size={18} /><span>{label}</span></button>
          ))}
        </div>
      </div>
    </div>
  );
}

function StatTile({ label, value, sub, tone }: { label: string; value: string; sub?: string; tone?: "danger" | "warning" }) {
  return (
    <div className="card stat-tile">
      <div className="stat-tile-label">{label}</div>
      <div className="stat-tile-value" style={{ color: tone === "danger" ? "var(--danger)" : tone === "warning" ? "var(--warning)" : "var(--text)" }}>
        {value}
      </div>
      {sub && <div className="stat-tile-sub">{sub}</div>}
    </div>
  );
}

function formatUptime(seconds: number) {
  if (seconds <= 0) return "—";
  const days = Math.floor(seconds / 86400);
  const hours = Math.floor((seconds % 86400) / 3600);
  if (days > 0) return `${days}d ${hours}h`;
  return `${hours}h`;
}

function percent(used: number, limit: number) {
  return limit ? Math.round((used / limit) * 100) : 0;
}

function MeterCard({ label, used, limit, unit, format }: { label: string; used: number; limit: number; unit: string; format: (n: number) => string }) {
  const usedPercent = percent(used, limit);
  const tone = usedPercent > 90 ? "danger" : usedPercent > 75 ? "warn" : "";
  return (
    <div className="card card-pad">
      <div style={{ display: "flex", justifyContent: "space-between", marginBottom: 8 }}>
        <span className="faint">{label}</span>
        <span className="muted">
          {format(used)} / {format(limit)} {unit} ({usedPercent}%)
        </span>
      </div>
      <div className="meter-track">
        <div className={`meter-fill ${tone}`} style={{ width: `${Math.min(usedPercent, 100)}%` }} />
      </div>
    </div>
  );
}

function ChartCard({ title, points, formatTooltip }: { title: string; points: number[]; formatTooltip?: (v: number, i: number) => string }) {
  return (
    <div className="card card-pad">
      <div className="faint" style={{ marginBottom: 10 }}>{title}</div>
      {points.length > 0 ? <BarChart points={points} formatTooltip={formatTooltip} /> : <Skeleton height={90} />}
    </div>
  );
}

function MonitorTab({ environmentId, status }: { environmentId: string; status: string }) {
  const toast = useToast();
  const [metrics, setMetrics] = useState<EnvironmentMetrics | null>(null);
  const [history, setHistory] = useState<MetricPoint[] | null>(null);
  const [slowRoutes, setSlowRoutes] = useState<SlowRoute[] | null>(null);
  const [error, setError] = useState("");
  const [range, setRange] = useState<DateRange>("24h");

  const load = useCallback(() => {
    setError("");
    return Promise.all([
      environmentsApi.metrics(environmentId).then(setMetrics).catch((err) => {
        const message = err instanceof ApiError ? err.message : "Metrics are not available yet.";
        setError(message);
        toast(message, "error");
      }),
      environmentsApi.metricsHistory(environmentId, range).then((res) => setHistory(res.points)).catch(() => setHistory([])),
      environmentsApi.slowRoutes(environmentId, range).then((res) => setSlowRoutes(res.routes)).catch(() => setSlowRoutes([])),
    ]);
  }, [environmentId, range, toast]);

  useEffect(() => {
    load();
  }, [load]);

  if (error) {
    return (
      <div>
        <Note title="What you are looking at">
          Live CPU, memory, disk and network of the running app, plus its uptime history. A site with a domain is checked every 5 minutes, and you are told in the notification bell when it goes down and when it recovers.
        </Note>
        <EmptyState icon={Activity} title="Metrics unavailable" description={error} />
      </div>
    );
  }

  if (!metrics) return <Skeleton height={200} />;

  if (status !== "running") {
    return (
      <EmptyState
        icon={Activity}
        title="No metrics yet"
        description="Metrics appear once this environment is running."
      />
    );
  }

  const memoryPercent = percent(metrics.ram_used_mb, metrics.ram_limit_mb);
  const diskPercent = percent(metrics.disk_used_gb, metrics.disk_limit_gb);
  const healthChecks = [
    { label: "HTTP health", value: metrics.error_rate_percent < 2 ? "Healthy" : "Needs attention", ok: metrics.error_rate_percent < 2 },
    { label: "CPU pressure", value: metrics.cpu_percent < 85 ? "Normal" : "High", ok: metrics.cpu_percent < 85 },
    { label: "Memory pressure", value: memoryPercent < 85 ? "Normal" : "High", ok: memoryPercent < 85 },
    { label: "Disk pressure", value: diskPercent < 85 ? "Normal" : "High", ok: diskPercent < 85 },
  ];

  return (
    <div>
      <Note title="What you are looking at">
        Live CPU, memory, disk and network of the running app, refreshed every few seconds, plus its uptime history. A site with a domain is checked every 5 minutes; you are told in the notification bell when it goes down and again when it recovers. Set your own thresholds under <em>Alerts</em> below.
      </Note>
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 14 }}>
        <DateRangeSelector value={range} onChange={setRange} />
        <AsyncButton className="btn btn-secondary btn-sm" onClick={load}>
          <RefreshCw size={13} />
          Refresh
        </AsyncButton>
      </div>

      <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(150px, 1fr))", gap: 12, marginBottom: 12 }}>
        <StatTile label="CPU" value={`${metrics.cpu_percent}%`} sub="container usage" tone={metrics.cpu_percent > 85 ? "danger" : undefined} />
        <StatTile label="Memory" value={`${memoryPercent}%`} sub={`${(metrics.ram_used_mb / 1024).toFixed(2)} GB used`} tone={memoryPercent > 85 ? "warning" : undefined} />
        <StatTile label="Disk" value={`${diskPercent}%`} sub={`${metrics.disk_used_gb.toFixed(1)} GB used`} tone={diskPercent > 85 ? "warning" : undefined} />
        <StatTile label="Requests" value={`${metrics.requests_per_minute}/min`} />
        <StatTile label="Avg response" value={`${metrics.avg_response_ms} ms`} />
        <StatTile label="Error rate" value={`${metrics.error_rate_percent}%`} tone={metrics.error_rate_percent > 2 ? "danger" : undefined} />
        <StatTile label="Uptime" value={formatUptime(metrics.uptime_seconds)} />
      </div>

      <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 12, marginBottom: 12 }}>
        <ChartCard
          title={`CPU trend (${range})`}
          points={history?.map((p) => p.cpu_percent) ?? []}
          formatTooltip={(v, i) => (history ? `${new Date(history[i].timestamp).toLocaleString()}: ${v}%` : "")}
        />
        <ChartCard
          title={`Requests trend (${range})`}
          points={history?.map((p) => p.requests_per_minute) ?? []}
          formatTooltip={(v, i) => (history ? `${new Date(history[i].timestamp).toLocaleString()}: ${v}/min` : "")}
        />
      </div>

      <div className="card card-pad" style={{ marginBottom: 12 }}>
        <div className="faint" style={{ marginBottom: 10 }}>Disk I/O ({range})</div>
        {history && history.length > 0 ? (
          <div style={{ display: "flex", gap: 16 }}>
            <div style={{ flex: 1 }}>
              <div className="muted" style={{ marginBottom: 6 }}>Read (KB/s)</div>
              <BarChart points={history.map((p) => p.disk_read_kbps)} />
            </div>
            <div style={{ flex: 1 }}>
              <div className="muted" style={{ marginBottom: 6 }}>Write (KB/s)</div>
              <BarChart points={history.map((p) => p.disk_write_kbps)} />
            </div>
          </div>
        ) : (
          <Skeleton height={90} />
        )}
      </div>

      <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 12, marginBottom: 12 }}>
        <MeterCard label="Memory" used={metrics.ram_used_mb / 1024} limit={metrics.ram_limit_mb / 1024} unit="GB" format={(n) => n.toFixed(2)} />
        <MeterCard label="Disk" used={metrics.disk_used_gb} limit={metrics.disk_limit_gb} unit="GB" format={(n) => n.toFixed(1)} />
      </div>

      <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 12, marginBottom: 12 }}>
        <div className="card card-pad">
          <div className="faint" style={{ marginBottom: 10 }}>Health checks</div>
          <div style={{ display: "grid", gap: 8 }}>
            {healthChecks.map((check) => (
              <div key={check.label} style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                <span style={{ display: "inline-flex", alignItems: "center", gap: 7 }}>
                  <ShieldCheck size={14} color={check.ok ? "var(--success)" : "var(--warning)"} />
                  {check.label}
                </span>
                <span className={check.ok ? "muted" : "error-text"}>{check.value}</span>
              </div>
            ))}
          </div>
        </div>
        <div className="card card-pad">
          <div className="faint" style={{ marginBottom: 10 }}>Capacity summary</div>
          <div className="monitor-grid">
            <span><Cpu size={14} /> CPU {metrics.cpu_percent}%</span>
            <span><Database size={14} /> RAM {(metrics.ram_limit_mb / 1024).toFixed(1)} GB</span>
            <span><HardDrive size={14} /> Disk {metrics.disk_limit_gb} GB</span>
            <span><Network size={14} /> {metrics.requests_per_minute}/min</span>
            <span><Gauge size={14} /> {metrics.avg_response_ms} ms</span>
            <span><Server size={14} /> Uptime {formatUptime(metrics.uptime_seconds)}</span>
          </div>
        </div>
      </div>

      <div className="card card-pad" style={{ marginBottom: 12 }}>
        <div className="faint" style={{ marginBottom: 10 }}>Log activity (last 24h)</div>
        <div style={{ display: "flex", gap: 24 }}>
          <div>
            <div style={{ display: "flex", alignItems: "center", gap: 6, fontWeight: 700, fontSize: "1.1rem", color: metrics.log_error_count_24h > 0 ? "var(--danger)" : "var(--text)" }}>
              <AlertCircle size={15} />
              {metrics.log_error_count_24h}
            </div>
            <div className="faint">errors</div>
          </div>
          <div>
            <div style={{ display: "flex", alignItems: "center", gap: 6, fontWeight: 700, fontSize: "1.1rem", color: metrics.log_warning_count_24h > 0 ? "var(--warning)" : "var(--text)" }}>
              <AlertTriangle size={15} />
              {metrics.log_warning_count_24h}
            </div>
            <div className="faint">warnings</div>
          </div>
        </div>
      </div>

      <div className="card card-pad">
        <div className="faint" style={{ marginBottom: 10 }}>Slowest routes ({range})</div>
        {!slowRoutes ? (
          <Skeleton height={100} />
        ) : (
          <table>
            <thead>
              <tr>
                <th>Route</th>
                <th>Avg response</th>
                <th>Calls</th>
              </tr>
            </thead>
            <tbody>
              {slowRoutes.map((r) => (
                <tr key={r.path}>
                  <td className="mono">{r.path}</td>
                  <td className={r.avg_ms > 1000 ? "error-text" : "muted"}>{r.avg_ms} ms</td>
                  <td className="muted">{r.call_count.toLocaleString()}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
    </div>
  );
}

function DeploymentsTab({ environmentId }: { environmentId: string }) {
  const toast = useToast();
  const [deployments, setDeployments] = useState<Deployment[] | null>(null);
  const [connecting, setConnecting] = useState<string | null>(null);

  useEffect(() => {
    environmentsApi.deployments(environmentId).then((res) => setDeployments(res.results));
  }, [environmentId]);

  const onConnect = async (deploymentId: string) => {
    setConnecting(deploymentId);
    try {
      const res = await environmentsApi.connect(environmentId);
      window.open(res.url, "_blank", "noopener,noreferrer");
      if (!res.sso) {
        toast("Opened the app — direct admin sign-in isn't available for this stack yet", "info");
      }
    } catch (err) {
      toast(err instanceof ApiError ? err.message : "Could not connect.", "error");
    } finally {
      setConnecting(null);
    }
  };

  if (!deployments) return <Skeleton height={120} />;
  if (deployments.length === 0) {
    return (
      <>
        <BuildLogPanel environmentId={environmentId} />
        <EmptyState icon={History} title="No deployments yet" description="Push a commit or trigger a redeploy to see history here." />
      </>
    );
  }

  return (
    <>
      <Note title="How a deploy works">
        Every push to this environment's branch builds a new version in its own container. The new version must pass its health check before traffic moves to it, and if the build or the check fails the version that was running keeps running. You can also deploy by hand with <em>Redeploy</em> on the Overview. Open a row to read its build log.
      </Note>
    <BuildLogPanel environmentId={environmentId} />
    <div className="card">
      <table>
        <thead>
          <tr>
            <th>Commit</th>
            <th>Status</th>
            <th>Trigger</th>
            <th>When</th>
            <th></th>
          </tr>
        </thead>
        <tbody>
          {deployments.map((d) => (
            <tr key={d.id}>
              <td>
                {d.commit_url ? (
                  <a className="mono" href={d.commit_url} target="_blank" rel="noreferrer">
                    {d.git_commit_sha.slice(0, 7)}
                  </a>
                ) : (
                  <span className="mono">{d.git_commit_sha.slice(0, 7)}</span>
                )}
                {d.commit_message && <div className="faint commit-message">{d.commit_message}</div>}
                {d.commit_author && <div className="faint">by {d.commit_author}</div>}
              </td>
              <td><StatusPill status={d.status} /></td>
              <td style={{ textTransform: "capitalize" }}>{d.triggered_by}</td>
              <td className="muted">{timeAgo(d.created_at)}</td>
              <td>
                {d.status === "succeeded" && (
                  <button className="btn-ghost btn-sm" onClick={() => onConnect(d.id)} disabled={connecting === d.id}>
                    <LogIn size={13} />
                    {connecting === d.id ? "Connecting…" : "Connect"}
                  </button>
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
    </>
  );
}

const LOG_LEVEL_ICON = { info: Info, warning: AlertTriangle, error: AlertCircle };
const LOG_RANGE_ORDER: DateRange[] = ["1h", "24h", "2d", "7d", "14d", "30d"];

function LogsTab({ environmentId }: { environmentId: string }) {
  const [lines, setLines] = useState<LogLineType[] | null>(null);
  const [range, setRange] = useState<DateRange>("24h");
  const [level, setLevel] = useState<string | undefined>(undefined);
  const [live, setLive] = useState(false);
  const [logError, setLogError] = useState("");
  const scrollRef = useRef<HTMLDivElement>(null);
  const userScrolledUpRef = useRef(false);

  const load = useCallback(
    (preserveScroll = false) => {
      const el = scrollRef.current;
      const wasNearBottom = el ? el.scrollHeight - el.scrollTop - el.clientHeight < 40 : true;
      return environmentsApi.logs(environmentId, range, level).then((res) => {
        setLogError("");
        const sorted = [...res.lines].sort((a, b) => new Date(a.timestamp).getTime() - new Date(b.timestamp).getTime());
        setLines(sorted);
        // docs from the user's report: a live-updating log view that
        // always snaps to the bottom makes it impossible to scroll up
        // into history. Only auto-scroll when the user was already at
        // (or near) the bottom -- if they've scrolled up to read older
        // lines, leave the view exactly where they left it.
        requestAnimationFrame(() => {
          if (el && (!preserveScroll || (wasNearBottom && !userScrolledUpRef.current))) {
            el.scrollTop = el.scrollHeight;
          }
        });
      }).catch((err) => setLogError(err instanceof Error ? err.message : "Logs are not available right now."));
    },
    [environmentId, range, level]
  );

  useEffect(() => {
    userScrolledUpRef.current = false;
    load(false);
  }, [load]);

  useEffect(() => {
    if (!live) return;
    const interval = setInterval(() => load(true), 4000);
    return () => clearInterval(interval);
  }, [live, load]);

  const onScroll = () => {
    const el = scrollRef.current;
    if (!el) return;
    userScrolledUpRef.current = el.scrollHeight - el.scrollTop - el.clientHeight > 60;
  };

  const canLoadOlder = LOG_RANGE_ORDER.indexOf(range) < LOG_RANGE_ORDER.length - 1;
  const logErrorNote = logError ? <p className="muted" role="status">{logError}</p> : null;
  const onLoadOlder = () => {
    const next = LOG_RANGE_ORDER[LOG_RANGE_ORDER.indexOf(range) + 1];
    if (next) setRange(next);
  };

  return (
    <div>
      <Note title="Reading the logs">
        Build and app output, oldest at the top. Pick how far back to look, switch on <em>Live</em> to follow new lines, or show warnings and errors only. Scroll up to read history and the view stays where you left it. Secrets and passwords are blanked out of logs automatically.
      </Note>
      {logErrorNote}
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 10, flexWrap: "wrap", gap: 8 }}>
        <div style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}>
          <DateRangeSelector value={range} onChange={setRange} />
          <div className="segmented">
            {(["", "warning", "error"] as const).map((lvl) => (
              <button
                key={lvl}
                type="button"
                className={`segmented-option ${level === (lvl || undefined) ? "active" : ""}`}
                onClick={() => setLevel(lvl || undefined)}
              >
                {lvl === "" ? "All" : lvl === "warning" ? "Warnings" : "Errors"}
              </button>
            ))}
          </div>
        </div>
        <div style={{ display: "flex", gap: 8 }}>
          <button className="btn btn-secondary btn-sm" onClick={onLoadOlder} disabled={!canLoadOlder}>
            <Clock size={13} />
            Load older
          </button>
          <button
            className={`btn btn-sm ${live ? "" : "btn-secondary"}`}
            onClick={() => setLive((v) => !v)}
            title={live ? "Pause live tail" : "Resume live tail"}
          >
            {live ? <Pause size={13} /> : <Play size={13} />}
            {live ? "Live" : "Paused"}
          </button>
          <AsyncButton className="btn btn-secondary btn-sm" onClick={() => load(false)}>
            <RefreshCw size={13} />
            Refresh
          </AsyncButton>
        </div>
      </div>
      {!lines ? (
        <Skeleton height={200} />
      ) : lines.length === 0 ? (
        <EmptyState icon={FileText} title="No logs in this range" description="Try a wider date range, or check back once the environment sees traffic." />
      ) : (
        <div className="log-viewer" ref={scrollRef} onScroll={onScroll} aria-label="Environment logs">
          {lines.map((l, i) => {
            const Icon = LOG_LEVEL_ICON[l.level];
            return (
              <div key={i} style={{ display: "flex", alignItems: "flex-start", gap: 6 }}>
                <span className="log-line-time">{new Date(l.timestamp).toLocaleString()}</span>
                <span className={`log-line-level ${l.level}`}>
                  <Icon size={11} style={{ verticalAlign: -1, marginRight: 3 }} />
                  {l.level}
                </span>
                <span>{l.text}</span>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}

function ShellTab({ environmentId }: { environmentId: string }) {
  const [info, setInfo] = useState<ShellConnectInfo | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [terminalTabs, setTerminalTabs] = useState<number[]>([1]);
  const [activeTerminal, setActiveTerminal] = useState(1);
  const nextTerminalId = useRef(2);

  useEffect(() => {
    setInfo(null);
    setError(null);
    setTerminalTabs([1]);
    setActiveTerminal(1);
    nextTerminalId.current = 2;
    environmentsApi
      .shellConnect(environmentId)
      .then(setInfo)
      .catch((err) => setError(err instanceof ApiError ? err.message : "Could not load shell access."));
  }, [environmentId]);

  if (error) {
    return (
      <div className="card card-pad">
        <p className="error-text">{error}</p>
      </div>
    );
  }

  if (!info) {
    return <Skeleton height={320} />;
  }

  if (!info.authorized) {
    return (
      <EmptyState
        icon={ShieldCheck}
        title="Shell access not available"
        description={info.reason ?? "You don't have shell access to this environment."}
      />
    );
  }

  const addTerminal = () => {
    const id = nextTerminalId.current++;
    setTerminalTabs((tabs) => [...tabs, id]);
    setActiveTerminal(id);
  };

  const closeTerminal = (id: number) => {
    setTerminalTabs((tabs) => {
      const remaining = tabs.filter((t) => t !== id);
      if (remaining.length === 0) {
        const freshId = nextTerminalId.current++;
        setActiveTerminal(freshId);
        return [freshId];
      }
      if (activeTerminal === id) setActiveTerminal(remaining[remaining.length - 1]);
      return remaining;
    });
  };

  return (
    <div>
      <Note title="About this shell">
        A restricted shell inside your running app, as a normal user (not root). Everything is recorded in the audit log. Files you create outside the persistent <code>/data</code> folder are lost on the next deploy, so keep anything that must stay in <code>/data</code>. Production needs an owner or admin; developers can use staging and development.
      </Note>
      <div className="card" style={{ padding: 0, marginBottom: 16, overflow: "hidden" }}>
        <div className="terminal-tab-strip">
          {terminalTabs.map((id) => (
            <div
              key={id}
              className={`terminal-tab ${id === activeTerminal ? "active" : ""}`}
              onClick={() => setActiveTerminal(id)}
            >
              <Terminal size={12} />
              Terminal {id}
              {terminalTabs.length > 1 && (
                <button
                  className="terminal-tab-close"
                  onClick={(e) => {
                    e.stopPropagation();
                    closeTerminal(id);
                  }}
                  title="Close terminal"
                >
                  <X size={11} />
                </button>
              )}
            </div>
          ))}
          <button className="terminal-tab-add" onClick={addTerminal} title="New terminal">
            <Plus size={13} />
          </button>
        </div>
        <div className="terminal-tab-body">
          {terminalTabs.map((id) => (
            <div key={id} style={{ display: id === activeTerminal ? "block" : "none", height: "100%" }}>
              <EmbeddedTerminal environmentId={environmentId} />
            </div>
          ))}
        </div>
      </div>

      <div className="card card-pad">
        <h3 style={{ fontSize: "0.95rem", marginBottom: 12 }}>Recent sessions</h3>
        {info.recent_sessions.length === 0 ? (
          <p className="muted">No shell sessions yet for this environment.</p>
        ) : (
          <table>
            <thead>
              <tr>
                <th>User</th>
                <th>IP</th>
                <th>Started</th>
                <th>Duration</th>
              </tr>
            </thead>
            <tbody>
              {info.recent_sessions.map((s, i) => (
                <tr key={i}>
                  <td>{s.user_email}</td>
                  <td className="muted mono">{s.ip || "—"}</td>
                  <td className="muted">{new Date(s.started_at).toLocaleString()}</td>
                  <td className="muted">{s.duration_seconds.toFixed(1)}s</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
    </div>
  );
}

function BackupsTab({
  projectId,
  environmentId,
  isProduction,
  canManageBackups,
  stagingEnvironments,
  productionEnvironments = [],
  allEnvironments = [],
  onRestored,
}: {
  projectId: string;
  environmentId: string;
  isProduction: boolean;
  canManageBackups: boolean;
  stagingEnvironments: Environment[];
  productionEnvironments?: Environment[];
  allEnvironments?: Environment[];
  onRestored: () => void;
}) {
  const toast = useToast();
  const [backups, setBackups] = useState<Backup[] | null>(null);
  const [accessLevel, setAccessLevel] = useState("all");
  const [creating, setCreating] = useState(false);

  // Staging Restore Confirmation Modal State
  const [stagingRestoreTarget, setStagingRestoreTarget] = useState<{ backup: Backup; target: Environment } | null>(null);
  const [stagingRestoreBusy, setStagingRestoreBusy] = useState(false);

  // Production Restore OTP Modal State
  const [prodRestoreBackup, setProdRestoreBackup] = useState<Backup | null>(null);
  const [prodRestoreStep, setProdRestoreStep] = useState<"request" | "confirm">("request");
  const [prodRestoreCode, setProdRestoreCode] = useState("");
  const [prodRestoreSentTo, setProdRestoreSentTo] = useState("");
  const [prodRestoreBusy, setProdRestoreBusy] = useState(false);
  const [prodRestoreConfirmed, setProdRestoreConfirmed] = useState(false);
  const [prodRestoreError, setProdRestoreError] = useState<string | null>(null);

  // Database Import Modal State
  const [showImportModal, setShowImportModal] = useState(false);
  const [importTargetEnvId, setImportTargetEnvId] = useState<string>(environmentId);
  const [importFile, setImportFile] = useState<File | null>(null);
  const [inspecting, setInspecting] = useState(false);
  const [uploadFraction, setUploadFraction] = useState(0);
  const [inspectResult, setInspectResult] = useState<InspectImportResponse | null>(null);
  const [importStep, setImportStep] = useState<"upload" | "otp">("upload");
  const [importOtpCode, setImportOtpCode] = useState("");
  const [importOtpSentTo, setImportOtpSentTo] = useState("");
  const [importOtpBusy, setImportOtpBusy] = useState(false);
  const [importConfirmed, setImportConfirmed] = useState(false);
  const [importBusy, setImportBusy] = useState(false);
  const [importError, setImportError] = useState<string | null>(null);
  const [isDragOver, setIsDragOver] = useState(false);
  const fileInputRef = useRef<HTMLInputElement>(null);

  const load = useCallback(() => {
    environmentsApi.backups(environmentId).then((res) => setBackups(res.results));
  }, [environmentId]);

  useEffect(() => {
    load();
  }, [load]);

  const onCreate = async () => {
    setCreating(true);
    try {
      const res = await environmentsApi.createBackup(environmentId);
      toast(res.started ? res.message! : "Backup ready", "success");
      load();
    } catch (err) {
      toast(err instanceof ApiError ? err.message : "Could not start backup", "error");
    } finally {
      setCreating(false);
    }
  };

  const onDownload = async (backup: Backup) => {
    try {
      toast("Preparing the download…", "info");
      await environmentsApi.downloadBackup(backup.id);
    } catch (err) {
      toast(err instanceof ApiError ? err.message : "Backup file is not available yet.", "error");
    }
  };

  const onOpenStagingRestore = (backup: Backup) => {
    const target = stagingEnvironments[0];
    if (!target) {
      toast("Create a staging environment before restoring a backup.", "error");
      return;
    }
    setStagingRestoreTarget({ backup, target });
  };

  const onConfirmStagingRestore = async () => {
    if (!stagingRestoreTarget) return;
    setStagingRestoreBusy(true);
    try {
      const res = await environmentsApi.restoreBackupToStaging(stagingRestoreTarget.backup.id, stagingRestoreTarget.target.id);
      toast(res.started ? res.message! : `Backup restored into ${stagingRestoreTarget.target.branch}`, "success");
      setStagingRestoreTarget(null);
      onRestored();
    } catch (err) {
      toast(err instanceof ApiError ? err.message : "Could not restore backup.", "error");
    } finally {
      setStagingRestoreBusy(false);
    }
  };

  const openProductionRestore = (backup: Backup) => {
    setProdRestoreBackup(backup);
    setProdRestoreStep("request");
    setProdRestoreCode("");
    setProdRestoreConfirmed(false);
    setProdRestoreError(null);
  };

  const onRequestProductionRestore = async () => {
    if (!prodRestoreBackup) return;
    setProdRestoreBusy(true);
    setProdRestoreError(null);
    try {
      const res = await environmentsApi.requestRestoreToProduction(prodRestoreBackup.id, environmentId);
      setProdRestoreSentTo(res.sent_to);
      setProdRestoreStep("confirm");
    } catch (err) {
      setProdRestoreError(err instanceof ApiError ? err.message : "Could not send the confirmation code.");
    } finally {
      setProdRestoreBusy(false);
    }
  };

  const onConfirmProductionRestore = async () => {
    if (!prodRestoreBackup) return;
    if (!prodRestoreConfirmed) {
      setProdRestoreError("Please check the confirmation checkbox to proceed.");
      return;
    }
    setProdRestoreBusy(true);
    setProdRestoreError(null);
    try {
      const res = await environmentsApi.confirmRestoreToProduction(prodRestoreBackup.id, environmentId, prodRestoreCode.trim());
      toast(res.started ? res.message! : "Production restored", "success");
      setProdRestoreBackup(null);
      onRestored();
    } catch (err) {
      setProdRestoreError(err instanceof ApiError ? err.message : "That code is invalid or has expired.");
    } finally {
      setProdRestoreBusy(false);
    }
  };

  // --- Database Import Handlers ---
  const handleOpenImportModal = () => {
    setShowImportModal(true);
    setImportTargetEnvId(environmentId);
    setImportFile(null);
    setInspectResult(null);
    setImportError(null);
    setImportStep("upload");
    setImportOtpCode("");
    setImportConfirmed(false);
  };

  const handleFileSelect = async (file: File) => {
    setImportFile(file);
    setInspecting(true);
    setImportError(null);
    setInspectResult(null);
    setImportStep("upload");
    setImportOtpCode("");
    setImportConfirmed(false);
    setUploadFraction(0);
    try {
      const res = await environmentsApi.uploadDatabaseImport(environmentId, file, importTargetEnvId, setUploadFraction);
      setInspectResult(res);
    } catch (err) {
      setImportError(
        err instanceof ApiError
          ? err.message
          : "Failed to analyze the database file. Supported formats: Odoo backup ZIP, PostgreSQL dump (.dump), or Plain SQL (.sql)."
      );
    } finally {
      setInspecting(false);
    }
  };

  const targetEnv = allEnvironments.find((e) => e.id === importTargetEnvId) || (isProduction ? productionEnvironments[0] : stagingEnvironments[0]);
  const targetIsProduction = targetEnv?.kind === "production";

  const handleRequestImportOtp = async () => {
    if (!inspectResult) return;
    setImportOtpBusy(true);
    setImportError(null);
    try {
      const res = await environmentsApi.requestImportToProduction(environmentId, inspectResult.import_token, importTargetEnvId);
      setImportOtpSentTo(res.sent_to);
      setImportStep("otp");
      toast("Confirmation code sent to workspace owner email", "success");
    } catch (err) {
      setImportError(err instanceof ApiError ? err.message : "Could not send confirmation code. Please try again.");
    } finally {
      setImportOtpBusy(false);
    }
  };

  const handleExecuteImport = async () => {
    if (!inspectResult) return;
    if (targetIsProduction && (!importConfirmed || importOtpCode.length !== 6)) {
      setImportError("Please enter the 6-digit confirmation code and confirm the checkbox.");
      return;
    }
    setImportBusy(true);
    setImportError(null);
    try {
      const res = await environmentsApi.executeDatabaseImport(
        environmentId,
        inspectResult.import_token,
        importTargetEnvId,
        targetIsProduction ? importOtpCode.trim() : undefined
      );
      toast(res.started ? res.message! : `Database imported into ${targetEnv?.branch || "target"} successfully!`, "success");
      setShowImportModal(false);
      load();
      onRestored();
    } catch (err) {
      setImportError(err instanceof ApiError ? err.message : "Database import failed. Please verify the target database state.");
    } finally {
      setImportBusy(false);
    }
  };

  return (
    <div>
      <Guide title="How backups work" summary="what is in one, when they run, how to restore" defaultOpen={false}>
        <ul>
          <li><strong>What a backup contains:</strong> the database and your data files (for Odoo, the filestore too). Backups are encrypted and checked for corruption before any restore.</li>
          <li><strong>When they run:</strong> production is backed up automatically on the schedule of your plan, and the oldest are removed by the plan's retention rules. You can also press <em>Create backup</em> at any time, for example before a risky change.</li>
          <li><strong>Where they are kept:</strong> in the storage your platform operator set up, not on the app's own server, so a lost server does not lose its backups.</li>
          <li><strong>Restore to staging:</strong> safe and always allowed. It copies the data into staging and switches off emails and scheduled jobs there. A fresh safety backup of the target is taken first.</li>
          <li><strong>Restore to production:</strong> replaces live data, so it needs a code emailed to the workspace owner and a typed confirmation. A safety backup of production is taken first.</li>
          <li><strong>Import your own database:</strong> upload a <code>.sql</code>, a <code>.gz</code> or an Odoo backup <code>.zip</code>. It is inspected first and you see what it holds before anything is replaced.</li>
          <li><strong>Odoo editions:</strong> data from an Enterprise database can only go into an Enterprise project, and Community data into a Community project.</li>
          <li><strong>Download</strong> a backup to keep your own copy. Treat the file like a password: it holds all your data.</li>
        </ul>
      </Guide>
      {accessLevel === "all" && (
      <div style={{ display: "flex", justifyContent: "flex-end", gap: 8, marginBottom: 12 }}>
        <button className="btn btn-secondary btn-sm" onClick={onCreate} disabled={creating}>
          <Archive size={13} />
          {creating ? "Starting…" : "Create backup"}
        </button>
        <button className="btn btn-primary btn-sm" onClick={handleOpenImportModal}>
          <Upload size={13} />
          Import database
        </button>
      </div>
      )}

      <BackupAccessCard projectId={projectId} onChange={(l) => setAccessLevel(l)} />

      {!backups ? (
        <Skeleton height={120} />
      ) : backups.length === 0 && accessLevel !== "all" ? null : backups.length === 0 ? (
        <EmptyState
          icon={Archive}
          title="No backups yet"
          description="Trigger a manual backup, wait for the next scheduled one, or import an external database."
        />
      ) : (
        <div className="card">
          <table>
            <thead>
              <tr>
                <th>Kind</th>
                <th>Size</th>
                <th>Restore tested</th>
                <th>When</th>
                <th></th>
              </tr>
            </thead>
            <tbody>
              {backups.map((b) => (
                <tr key={b.id}>
                  <td>
                    <span
                      style={{
                        display: "inline-block",
                        padding: "2px 8px",
                        borderRadius: 6,
                        fontSize: "0.75rem",
                        fontWeight: 600,
                        textTransform: "capitalize",
                        background:
                          b.kind === "imported"
                            ? "rgba(16, 185, 129, 0.15)"
                            : b.kind === "manual"
                            ? "rgba(59, 130, 246, 0.15)"
                            : b.kind === "pre_migration"
                            ? "rgba(168, 85, 247, 0.15)"
                            : "rgba(255, 255, 255, 0.08)",
                        color:
                          b.kind === "imported"
                            ? "#34d399"
                            : b.kind === "manual"
                            ? "#60a5fa"
                            : b.kind === "pre_migration"
                            ? "#c084fc"
                            : "var(--text-muted)",
                      }}
                    >
                      {b.kind === "imported" ? "Imported" : b.kind.replace("_", " ")}
                    </span>
                  </td>
                  <td className="muted">{b.size_bytes ? `${(b.size_bytes / 1e6).toFixed(1)} MB` : "—"}</td>
                  <td className="muted">{b.verified_restored_at ? timeAgo(b.verified_restored_at) : "Not yet"}</td>
                  <td className="muted">{timeAgo(b.created_at)}</td>
                  <td>
                    <div style={{ display: "flex", justifyContent: "flex-end", gap: 6 }}>
                      <AsyncButton className="btn-ghost btn-sm" onClick={() => onDownload(b)} pendingLabel="Downloading…">
                        Download
                      </AsyncButton>
                      <button className="btn-ghost btn-sm" onClick={() => onOpenStagingRestore(b)}>
                        Restore to staging
                      </button>
                      {isProduction && canManageBackups && (
                        <button
                          className="btn-ghost btn-sm"
                          onClick={() => openProductionRestore(b)}
                          title="Requires OTP confirmation sent to the workspace owner"
                          style={{ color: "var(--warning)" }}
                        >
                          Restore to production
                        </button>
                      )}
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {/* --- STAGING RESTORE CONFIRMATION MODAL --- */}
      {stagingRestoreTarget && (
        <div className="modal-backdrop" role="presentation" onMouseDown={() => setStagingRestoreTarget(null)}>
          <div className="confirm-dialog" role="dialog" aria-modal="true" onMouseDown={(e) => e.stopPropagation()} style={{ maxWidth: 500 }}>
            <button className="modal-close" type="button" onClick={() => setStagingRestoreTarget(null)} title="Close">
              <X size={16} />
            </button>
            <div style={{ display: "flex", alignItems: "center", gap: 10, marginBottom: 12 }}>
              <div style={{ padding: 8, borderRadius: 8, background: "rgba(59, 130, 246, 0.15)", color: "#60a5fa" }}>
                <Database size={20} />
              </div>
              <div>
                <h4 style={{ margin: 0 }}>Restore to Staging</h4>
                <p className="muted" style={{ margin: 0, fontSize: "0.82rem" }}>
                  Deploy commit and restore database snapshot
                </p>
              </div>
            </div>

            <div className="card card-pad" style={{ background: "var(--surface-sunken)", marginBottom: 14 }}>
              <div style={{ display: "flex", justifyContent: "space-between", marginBottom: 6, fontSize: "0.85rem" }}>
                <span className="muted">Backup Date:</span>
                <strong>{new Date(stagingRestoreTarget.backup.created_at).toLocaleString()}</strong>
              </div>
              <div style={{ display: "flex", justifyContent: "space-between", marginBottom: 6, fontSize: "0.85rem" }}>
                <span className="muted">Backup Size:</span>
                <span>{(stagingRestoreTarget.backup.size_bytes / 1e6).toFixed(1)} MB</span>
              </div>
              <div style={{ display: "flex", justifyContent: "space-between", fontSize: "0.85rem" }}>
                <span className="muted">Target Staging:</span>
                <span className="badge">{stagingRestoreTarget.target.branch}</span>
              </div>
            </div>

            <p className="muted" style={{ fontSize: "0.85rem", marginBottom: 16 }}>
              Restoring into staging will deploy the backup's source commit and overwrite the staging database.
              Automatic staging neutralization / scrub SQL will be executed.
            </p>

            <div style={{ display: "flex", justifyContent: "flex-end", gap: 8 }}>
              <button className="btn-ghost" onClick={() => setStagingRestoreTarget(null)} disabled={stagingRestoreBusy}>
                Cancel
              </button>
              <button className="btn btn-primary" onClick={onConfirmStagingRestore} disabled={stagingRestoreBusy}>
                {stagingRestoreBusy ? "Restoring…" : "Confirm Restore"}
              </button>
            </div>
          </div>
        </div>
      )}

      {/* --- PRODUCTION RESTORE OTP MODAL --- */}
      {prodRestoreBackup && (
        <div className="modal-backdrop" role="presentation" onMouseDown={() => setProdRestoreBackup(null)}>
          <div className="confirm-dialog" role="dialog" aria-modal="true" onMouseDown={(e) => e.stopPropagation()} style={{ maxWidth: 520, borderColor: "var(--danger)" }}>
            <button className="modal-close" type="button" onClick={() => setProdRestoreBackup(null)} title="Close">
              <X size={16} />
            </button>
            <div style={{ display: "flex", alignItems: "center", gap: 10, marginBottom: 12 }}>
              <div style={{ padding: 8, borderRadius: 8, background: "rgba(239, 68, 68, 0.15)", color: "var(--danger)" }}>
                <ShieldAlert size={22} />
              </div>
              <div>
                <h4 style={{ margin: 0, color: "var(--danger)" }}>Restore Production Database</h4>
                <p className="muted" style={{ margin: 0, fontSize: "0.82rem" }}>
                  Requires workspace owner OTP verification
                </p>
              </div>
            </div>

            {prodRestoreStep === "request" ? (
              <>
                <div className="card card-pad" style={{ background: "rgba(239, 68, 68, 0.08)", borderColor: "rgba(239, 68, 68, 0.3)", marginBottom: 14 }}>
                  <p style={{ margin: 0, fontSize: "0.88rem", color: "var(--text)" }}>
                    <strong>Warning:</strong> This will overwrite the live production database. Any data created since this backup ({new Date(prodRestoreBackup.created_at).toLocaleDateString()}) will be permanently lost.
                  </p>
                </div>
                <p className="muted" style={{ fontSize: "0.85rem", marginBottom: 16 }}>
                  To proceed, a one-time 6-digit confirmation code must be emailed to the workspace owner.
                </p>
                {prodRestoreError && <p className="error-text" style={{ marginBottom: 12 }}>{prodRestoreError}</p>}
                <div style={{ display: "flex", justifyContent: "flex-end", gap: 8 }}>
                  <button className="btn-ghost" onClick={() => setProdRestoreBackup(null)}>Cancel</button>
                  <button className="btn btn-primary" onClick={onRequestProductionRestore} disabled={prodRestoreBusy}>
                    {prodRestoreBusy ? "Sending code…" : "Send Confirmation Code"}
                  </button>
                </div>
              </>
            ) : (
              <>
                <p className="muted" style={{ marginBottom: 14, fontSize: "0.88rem" }}>
                  A confirmation code has been emailed to <strong>{prodRestoreSentTo}</strong>. Enter it below to authorize this production restore:
                </p>
                <div className="form-field" style={{ marginBottom: 14 }}>
                  <label>6-digit Confirmation Code</label>
                  <input
                    className="input"
                    inputMode="numeric"
                    pattern="[0-9]{6}"
                    maxLength={6}
                    value={prodRestoreCode}
                    onChange={(e) => setProdRestoreCode(e.target.value.replace(/\D/g, ""))}
                    placeholder="123456"
                    autoFocus
                    style={{ fontSize: "1.2rem", letterSpacing: "4px", textAlign: "center", maxWidth: 220 }}
                  />
                </div>
                <label style={{ display: "flex", alignItems: "flex-start", gap: 8, cursor: "pointer", marginBottom: 14, fontSize: "0.85rem" }}>
                  <input
                    type="checkbox"
                    checked={prodRestoreConfirmed}
                    onChange={(e) => setProdRestoreConfirmed(e.target.checked)}
                    style={{ marginTop: 2 }}
                  />
                  <span>I understand and confirm that I want to overwrite the live production database.</span>
                </label>
                {prodRestoreError && <p className="error-text" style={{ marginBottom: 12 }}>{prodRestoreError}</p>}
                <div style={{ display: "flex", justifyContent: "flex-end", gap: 8 }}>
                  <button className="btn-ghost" onClick={() => setProdRestoreBackup(null)}>Cancel</button>
                  <button
                    className="btn btn-primary"
                    style={{ background: "var(--danger)" }}
                    onClick={onConfirmProductionRestore}
                    disabled={prodRestoreBusy || prodRestoreCode.length !== 6 || !prodRestoreConfirmed}
                  >
                    {prodRestoreBusy ? "Restoring production…" : "Confirm Production Restore"}
                  </button>
                </div>
              </>
            )}
          </div>
        </div>
      )}

      {/* --- DATABASE IMPORT MODAL --- */}
      {showImportModal && (
        <div className="modal-backdrop" role="presentation" onMouseDown={() => setShowImportModal(false)}>
          <div className="confirm-dialog" role="dialog" aria-modal="true" onMouseDown={(e) => e.stopPropagation()} style={{ maxWidth: 560 }}>
            <button className="modal-close" type="button" onClick={() => setShowImportModal(false)} title="Close">
              <X size={16} />
            </button>

            <div style={{ display: "flex", alignItems: "center", gap: 10, marginBottom: 14 }}>
              <div style={{ padding: 8, borderRadius: 8, background: "rgba(16, 185, 129, 0.15)", color: "#34d399" }}>
                <Upload size={22} />
              </div>
              <div>
                <h4 style={{ margin: 0 }}>Import Database Archive or Dump</h4>
                <p className="muted" style={{ margin: 0, fontSize: "0.82rem" }}>
                  Upload an external database backup to restore into your project
                </p>
              </div>
            </div>

            {/* Target Environment Selector */}
            <div className="form-field" style={{ marginBottom: 14 }}>
              <label>Target Environment</label>
              <select
                className="input"
                value={importTargetEnvId}
                onChange={(e) => {
                  setImportTargetEnvId(e.target.value);
                  setImportStep("upload");
                  setImportOtpCode("");
                  setImportConfirmed(false);
                }}
              >
                {allEnvironments.map((env) => (
                  <option key={env.id} value={env.id}>
                    {env.branch} ({env.kind === "production" ? "🛡️ Production - OTP Protected" : env.kind === "staging" ? "🧪 Staging" : "Dev"})
                  </option>
                ))}
              </select>
            </div>

            {/* File Upload Dropzone */}
            <div
              style={{
                border: isDragOver ? "2px dashed #34d399" : "2px dashed var(--border)",
                borderRadius: 10,
                padding: "24px 16px",
                textAlign: "center",
                background: isDragOver ? "rgba(16, 185, 129, 0.05)" : "var(--surface-sunken)",
                cursor: "pointer",
                transition: "border 0.15s ease, background 0.15s ease",
                marginBottom: 14,
              }}
              onDragOver={(e) => {
                e.preventDefault();
                setIsDragOver(true);
              }}
              onDragLeave={() => setIsDragOver(false)}
              onDrop={(e) => {
                e.preventDefault();
                setIsDragOver(false);
                if (e.dataTransfer.files?.[0]) {
                  handleFileSelect(e.dataTransfer.files[0]);
                }
              }}
              onClick={() => fileInputRef.current?.click()}
            >
              <input
                ref={fileInputRef}
                type="file"
                style={{ display: "none" }}
                accept=".zip,.dump,.pgdump,.sql,.sql.gz,.dump.gz,.tar"
                onChange={(e) => {
                  if (e.target.files?.[0]) {
                    handleFileSelect(e.target.files[0]);
                  }
                }}
              />
              <Upload size={28} style={{ color: "var(--brand)", marginBottom: 8 }} />
              <p style={{ margin: "0 0 4px", fontWeight: 600 }}>
                {importFile ? importFile.name : "Drag & drop database file here, or click to browse"}
              </p>
              <p className="muted" style={{ margin: 0, fontSize: "0.78rem" }}>
                Supports Odoo ZIP (.zip with dump.sql & filestore), PostgreSQL binary (.dump), Plain SQL (.sql), and Gzipped SQL (.sql.gz)
              </p>
            </div>

            {/* Analyzing Spinner */}
            {inspecting && (
              <div style={{ textAlign: "center", padding: "12px 0", color: "var(--brand)" }}>
                <RefreshCw size={18} className="spin" style={{ display: "inline-block", verticalAlign: "middle", marginRight: 8 }} />
                <span style={{ fontSize: "0.85rem" }}>
                  {uploadFraction < 1
                    ? `Uploading ${Math.round(uploadFraction * 100)}% — you can keep this page open, a dropped piece is retried`
                    : "Analyzing archive structure, database engine & table signatures…"}
                </span>
                {uploadFraction < 1 && (
                  <div className="progress-bar" style={{ marginTop: 8 }}>
                    <div style={{ width: `${Math.round(uploadFraction * 100)}%`, height: 6, background: "var(--brand)", borderRadius: 3, transition: "width .2s" }} />
                  </div>
                )}
              </div>
            )}

            {/* Inspection Results Card */}
            {inspectResult?.inspection && (
              <div className="card card-pad" style={{ background: "rgba(16, 185, 129, 0.08)", borderColor: "rgba(16, 185, 129, 0.3)", marginBottom: 14 }}>
                <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", marginBottom: 8 }}>
                  <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
                    <CheckCircle2 size={16} style={{ color: "#34d399" }} />
                    <strong style={{ fontSize: "0.9rem" }}>{inspectResult.inspection.detected_type_label}</strong>
                  </div>
                  <span className="badge" style={{ textTransform: "uppercase" }}>{inspectResult.inspection.database}</span>
                </div>
                <div style={{ fontSize: "0.82rem", display: "grid", gridTemplateColumns: "1fr 1fr", gap: 6, marginBottom: 8 }}>
                  <div><span className="muted">Size:</span> {(inspectResult.inspection.size_bytes / 1e6).toFixed(1)} MB</div>
                  <div>
                    <span className="muted">Filestore:</span>{" "}
                    {inspectResult.inspection.has_filestore ? `${inspectResult.inspection.filestore_file_count} attachments` : "Database only"}
                  </div>
                </div>
                {inspectResult.inspection.sample_tables?.length > 0 && (
                  <div style={{ marginTop: 6 }}>
                    <span className="muted" style={{ fontSize: "0.75rem", display: "block", marginBottom: 4 }}>Detected tables:</span>
                    <div style={{ display: "flex", flexWrap: "wrap", gap: 4 }}>
                      {inspectResult.inspection.sample_tables.slice(0, 6).map((tbl) => (
                        <span key={tbl} style={{ fontSize: "0.72rem", background: "var(--surface)", padding: "1px 6px", borderRadius: 4, border: "1px solid var(--border)" }}>
                          {tbl}
                        </span>
                      ))}
                    </div>
                  </div>
                )}
                {inspectResult.inspection.compatibility_warning && (
                  <div style={{ marginTop: 8, fontSize: "0.8rem", color: "var(--warning)" }}>
                    <AlertTriangle size={13} style={{ display: "inline-block", verticalAlign: "middle", marginRight: 4 }} />
                    {inspectResult.inspection.compatibility_warning}
                  </div>
                )}
              </div>
            )}

            {/* Error Message */}
            {importError && (
              <div className="card card-pad" style={{ background: "rgba(239, 68, 68, 0.08)", borderColor: "rgba(239, 68, 68, 0.3)", marginBottom: 14 }}>
                <p className="error-text" style={{ margin: 0, fontSize: "0.85rem" }}>
                  <AlertCircle size={14} style={{ display: "inline-block", verticalAlign: "middle", marginRight: 4 }} />
                  {importError}
                </p>
              </div>
            )}

            {/* Target is Production -> OTP Flow */}
            {inspectResult?.inspection && targetIsProduction && (
              <div style={{ marginBottom: 14 }}>
                {importStep === "upload" ? (
                  <div className="card card-pad" style={{ background: "rgba(239, 68, 68, 0.08)", borderColor: "rgba(239, 68, 68, 0.3)" }}>
                    <p style={{ margin: "0 0 8px", fontSize: "0.85rem", color: "var(--text)" }}>
                      <strong>🛡️ Production Protection:</strong> Overwriting the live production database requires workspace owner authorization.
                    </p>
                    <button className="btn btn-primary btn-sm" onClick={handleRequestImportOtp} disabled={importOtpBusy}>
                      {importOtpBusy ? "Sending code…" : "Send Confirmation Code to Owner"}
                    </button>
                  </div>
                ) : (
                  <div className="card card-pad" style={{ background: "rgba(239, 68, 68, 0.08)", borderColor: "rgba(239, 68, 68, 0.3)" }}>
                    <p className="muted" style={{ margin: "0 0 10px", fontSize: "0.85rem" }}>
                      Confirmation code sent to <strong>{importOtpSentTo}</strong>. Enter the 6-digit code:
                    </p>
                    <div className="form-field" style={{ marginBottom: 10 }}>
                      <input
                        className="input"
                        inputMode="numeric"
                        pattern="[0-9]{6}"
                        maxLength={6}
                        value={importOtpCode}
                        onChange={(e) => setImportOtpCode(e.target.value.replace(/\D/g, ""))}
                        placeholder="123456"
                        autoFocus
                        style={{ fontSize: "1.1rem", letterSpacing: "3px", textAlign: "center", maxWidth: 200 }}
                      />
                    </div>
                    <label style={{ display: "flex", alignItems: "flex-start", gap: 8, cursor: "pointer", fontSize: "0.82rem" }}>
                      <input
                        type="checkbox"
                        checked={importConfirmed}
                        onChange={(e) => setImportConfirmed(e.target.checked)}
                        style={{ marginTop: 2 }}
                      />
                      <span>I confirm that I want to overwrite the production database with this imported file.</span>
                    </label>
                  </div>
                )}
              </div>
            )}

            {/* Target is Staging -> Informational Note */}
            {inspectResult?.inspection && !targetIsProduction && (
              <p className="muted" style={{ fontSize: "0.82rem", marginBottom: 14 }}>
                This imported database will overwrite your staging database. Data neutralization / staging scrub SQL will be executed automatically.
              </p>
            )}

            {/* Modal Actions */}
            <div style={{ display: "flex", justifyContent: "flex-end", gap: 8 }}>
              <button className="btn-ghost" onClick={() => setShowImportModal(false)} disabled={importBusy}>
                Cancel
              </button>
              {inspectResult?.inspection && (
                <button
                  className="btn btn-primary"
                  onClick={handleExecuteImport}
                  disabled={
                    importBusy ||
                    inspecting ||
                    (targetIsProduction && (importStep !== "otp" || importOtpCode.length !== 6 || !importConfirmed))
                  }
                  style={targetIsProduction ? { background: "var(--danger)" } : {}}
                >
                  {importBusy ? "Importing database…" : targetIsProduction ? "Confirm & Import to Production" : "Import to Staging"}
                </button>
              )}
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

function DomainsTab({ environmentId, project, env, onChanged }: { environmentId: string; project: Project; env: Environment; onChanged: () => void }) {
  const toast = useToast();
  const [domains, setDomains] = useState<Domain[] | null>(null);
  const [dns, setDns] = useState<{ target: string; server_ip: string } | null>(null);
  const [word, setWord] = useState("");
  const [example, setExample] = useState("");
  const [savingWord, setSavingWord] = useState(false);
  useEffect(() => { environmentsApi.dnsInfo(environmentId).then(setDns).catch(() => setDns(null)); }, [environmentId]);
  useEffect(() => { projectsApi.stagingPrefix(project.id).then((r) => { setWord(r.prefix); setExample(r.example); }).catch(() => {}); }, [project.id]);
  const copy = (text: string) => { navigator.clipboard?.writeText(text); toast("Copied", "success"); };
  const [newHostname, setNewHostname] = useState("");
  const [adding, setAdding] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [sslDomain, setSslDomain] = useState<Domain | null>(null);
  const [certPem, setCertPem] = useState("");
  const [keyPem, setKeyPem] = useState("");
  const [sslBusy, setSslBusy] = useState(false);
  const [sslError, setSslError] = useState<string | null>(null);
  const [removeTarget, setRemoveTarget] = useState<Domain | null>(null);
  const [removing, setRemoving] = useState(false);

  const load = useCallback(() => {
    environmentsApi.domains(environmentId).then((res) => setDomains(res.results));
  }, [environmentId]);

  useEffect(() => {
    load();
  }, [load]);

  const openSslUpload = (domain: Domain) => {
    setSslDomain(domain);
    setCertPem("");
    setKeyPem("");
    setSslError(null);
  };

  const onUploadSsl = async (e: FormEvent) => {
    e.preventDefault();
    if (!sslDomain) return;
    setSslBusy(true);
    setSslError(null);
    try {
      await environmentsApi.uploadDomainSSL(environmentId, sslDomain.id, { certificate_pem: certPem, private_key_pem: keyPem });
      toast(`Custom SSL certificate active for ${sslDomain.hostname}`, "success");
      setSslDomain(null);
      load();
    } catch (err) {
      setSslError(err instanceof ApiError ? err.message : "Could not upload this certificate.");
    } finally {
      setSslBusy(false);
    }
  };

  const onResetSsl = async (domain: Domain) => {
    try {
      await environmentsApi.resetDomainSSL(environmentId, domain.id);
      toast(`${domain.hostname} switched back to automatic SSL`, "success");
      load();
    } catch (err) {
      toast(err instanceof ApiError ? err.message : "Could not reset SSL.", "error");
    }
  };

  const onAdd = async (e: FormEvent) => {
    e.preventDefault();
    setError(null);
    setAdding(true);
    try {
      await environmentsApi.addDomain(environmentId, newHostname.trim());
      setNewHostname("");
      toast("Domain added — point a CNAME at your default subdomain to activate it", "success");
      load();
      onChanged();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not add domain.");
    } finally {
      setAdding(false);
    }
  };

  const onRemove = async () => {
    if (!removeTarget) return;
    setRemoving(true);
    try {
      await environmentsApi.removeDomain(environmentId, removeTarget.id);
      toast(`${removeTarget.hostname} removed`, "success");
      setRemoveTarget(null);
      load();
      onChanged();
    } catch (err) {
      toast(err instanceof ApiError ? err.message : "Could not remove domain.", "error");
    } finally {
      setRemoving(false);
    }
  };

  return (
    <div>
      <h3 style={{ margin: "0 0 8px" }}>Domains · {env.kind === "production" ? "Production" : env.kind === "staging" ? "Staging" : "Development"} – {env.branch}</h3>
      <p className="muted" style={{ marginTop: 0, marginBottom: 24, lineHeight: 1.55 }}>Your app is always reachable on its free address. Add your own domain, point it here, and we verify the DNS before sending any traffic.</p>

      <div className="card card-pad" style={{ marginBottom: 24, padding: "24px 28px" }}>
        <h3 style={{ marginTop: 0, marginBottom: 12 }}>Addresses of your environments</h3>
        <p className="muted">Every environment gets a free address made of the project name and its <strong>branch name</strong>: production <code>{example ? example.replace(/-[^.]*\./, ".") : "my-shop.apps.example.com"}</code>, and a staging <code>{example || "my-shop-staging.apps.example.com"}</code>. The address of an environment that already exists does not change when you rename a branch.</p>
        <div className="form-field">
          <label>Word at the end of a staging address</label>
          <input className="input mono" maxLength={20} value={word} onChange={(e) => setWord(e.target.value.toLowerCase())} placeholder="staging" disabled={project.current_user_role !== "owner" && project.current_user_role !== "admin"} />
          <span className="hint">Leave empty to use "staging". Lowercase letters, numbers and dashes, up to 20 characters, for example <code>uat</code> or <code>test</code>. Changing it gives every staging its new address at once, and the old address stops working. Redeploy staging to serve the new one.</span>
        </div>
        <button className="btn btn-sm" disabled={savingWord || (project.current_user_role !== "owner" && project.current_user_role !== "admin")} onClick={async () => { setSavingWord(true); try { const r = await projectsApi.setStagingPrefix(project.id, word); setExample(r.example); toast(r.message, "success"); onChanged(); load(); } catch (e) { toast(e instanceof Error ? e.message : "Could not change it", "error"); } finally { setSavingWord(false); } }}>Change the staging word</button>
      </div>

      <div className="card card-pad" style={{ marginBottom: 16 }}>
        <h3 style={{ marginTop: 0 }}>Where your app is reachable</h3>
        {(domains ?? []).filter((d) => d.kind === "default_subdomain").map((d) => (
          <div key={d.id}>
            <a className="free-address" href={`https://${d.hostname}`} target="_blank" rel="noreferrer">{d.hostname}</a>
            <div className="faint">Free address · HTTPS, certificate {d.ssl_status === "active" ? "issued automatically" : "being issued"}</div>
          </div>
        ))}
        {(domains ?? []).filter((d) => d.kind === "default_subdomain").length === 0 && <p className="muted">This environment has no free address yet. It appears here after its first deploy.</p>}
      </div>

      <Guide title="How to connect your own domain" summary="4 steps, about 5 minutes" defaultOpen={(domains?.filter((d) => d.kind === "custom").length ?? 0) === 0}>
        <ol>
          <li><strong>Add the domain</strong> in the box below, for example <code>app.yourcompany.com</code>.</li>
          <li><strong>Open your DNS settings</strong> where you bought the domain (Cloudflare, GoDaddy, Namecheap, Route 53, your hosting panel). Look for <em>DNS</em>, <em>DNS records</em> or <em>Manage DNS</em>, then <em>Add record</em>.</li>
          <li><strong>Create one record</strong>, depending on the kind of name:
            <div className="rec-cards">
              <div className="rec-card">
                <div className="rec-head"><span className="tag">Subdomain</span> app.yourcompany.com, www.yourcompany.com</div>
                <dl>
                  <div><dt>Type</dt><dd>CNAME</dd></div>
                  <div><dt>Name / Host</dt><dd>app <span className="faint">(only the first part)</span></dd></div>
                  <div><dt>Value / Target</dt><dd><code>{dns?.target || "your free address"}</code> {dns?.target && <button type="button" className="btn btn-ghost btn-sm" onClick={() => copy(dns.target)}><Copy size={12} /> Copy</button>}</dd></div>
                  <div><dt>TTL</dt><dd>Auto, or 300</dd></div>
                </dl>
              </div>
              <div className="rec-card">
                <div className="rec-head"><span className="tag">Root domain</span> yourcompany.com <span className="faint">(no prefix)</span></div>
                <dl>
                  <div><dt>Type</dt><dd>A</dd></div>
                  <div><dt>Name / Host</dt><dd>@ <span className="faint">(or leave empty)</span></dd></div>
                  <div><dt>Value / Target</dt><dd>{dns?.server_ip ? <><code>{dns.server_ip}</code> <button type="button" className="btn btn-ghost btn-sm" onClick={() => copy(dns.server_ip)}><Copy size={12} /> Copy</button></> : <span className="faint">Ask the platform operator for the server address, or use a subdomain such as www.</span>}</dd></div>
                  <div><dt>TTL</dt><dd>Auto, or 300</dd></div>
                </dl>
              </div>
            </div>
            <span className="faint">A root domain cannot use a CNAME, which is why it needs an A record.</span>
          </li>
          <li><strong>Press Verify DNS</strong> next to the domain in the table below. When it turns <span className="pill pill-success">DNS verified</span> the certificate is requested for you, free, and renews by itself.</li>
        </ol>
        <h4>If it says "Waiting for DNS"</h4>
        <ul>
          <li>DNS changes take a few minutes, sometimes up to a few hours. Wait, then press Verify again.</li>
          <li>On <strong>Cloudflare</strong>, set the record to <strong>DNS only</strong> (grey cloud), not Proxied, until it is verified.</li>
          <li>A name can have only <strong>one</strong> CNAME, and it cannot sit next to an A or AAAA record for the same name. Delete the old record first.</li>
          <li>Check what the world sees: <code>dig +short app.yourcompany.com</code> (or any online DNS lookup). It must show {dns?.target ? <code>{dns.target}</code> : "the value above"}{dns?.server_ip ? <> or <code>{dns.server_ip}</code></> : null}.</li>
          <li>A <strong>CAA</strong> record on your domain can block the free certificate. Allow <code>letsencrypt.org</code> or remove it.</li>
          <li>The server's ports 80 and 443 must be reachable from the internet. They are used to issue the certificate.</li>
        </ul>
        <p className="faint">You can also upload your own certificate for a domain, from the row's menu, if your company requires it.</p>
      </Guide>
      <form onSubmit={onAdd} className="card card-pad" style={{ marginBottom: 14, display: "flex", gap: 10, alignItems: "flex-end" }}>
        <div className="form-field" style={{ flex: 1, marginBottom: 0 }}>
          <label>Add a custom domain</label>
          <input
            className="input"
            placeholder="app.yourcompany.com"
            value={newHostname}
            onChange={(e) => setNewHostname(e.target.value)}
            required
          />
        </div>
        <button className="btn" type="submit" disabled={adding}>
          <Plus size={14} />
          {adding ? "Adding…" : "Add domain"}
        </button>
      </form>
      {error && <p className="error-text" style={{ marginBottom: 12 }}>{error}</p>}

      {!domains ? (
        <Skeleton height={100} />
      ) : (
        <div className="card">
          <table>
            <thead>
              <tr>
                <th>Hostname</th>
                <th>Type</th>
                <th>SSL</th>
                <th></th>
              </tr>
            </thead>
            <tbody>
              {domains.map((d) => (
                <tr key={d.id}>
                  <td>{d.hostname}</td>
                  <td className="muted" style={{ textTransform: "capitalize" }}>{d.kind.replace("_", " ")}</td>
                  <td>
                    <StatusPill status={d.ssl_status === "active" ? "succeeded" : "queued"} label={d.ssl_status} />
                    {d.ssl_source === "custom" && <span className="faint" style={{ marginLeft: 6 }}>uploaded</span>}
                    {d.kind === "custom" && (
                      <div className="faint" style={{ marginTop: 4 }}>
                        {d.dns_checked_at ? (
                          <><span className={`pill pill-${d.dns_ok ? "success" : "warning"}`}>{d.dns_ok ? "DNS verified" : "Waiting for DNS"}</span> <span title={d.dns_message}>{(d.dns_message || "").slice(0, 80)}</span></>
                        ) : "DNS not checked yet"}
                      </div>
                    )}
                  </td>
                  <td>
                    <div style={{ display: "flex", justifyContent: "flex-end", gap: 6 }}>
                      {d.kind === "custom" && (
                        <AsyncButton className="btn btn-secondary btn-sm" pendingLabel="Checking…" onClick={async () => { try { const r = await environmentsApi.verifyDomain(environmentId, d.id); toast(r.dns_ok ? "DNS is right. The certificate is requested automatically." : (r.dns_message || "DNS does not point here yet."), r.dns_ok ? "success" : "error"); load(); } catch (e) { toast(e instanceof Error ? e.message : "Could not check", "error"); } }}>
                          Verify DNS
                        </AsyncButton>
                      )}
                      {d.kind === "custom" && d.ssl_source === "auto" && (
                        <button className="btn-ghost btn-sm" onClick={() => openSslUpload(d)}>
                          Upload your own SSL
                        </button>
                      )}
                      {d.kind === "custom" && d.ssl_source === "custom" && (
                        <AsyncButton className="btn-ghost btn-sm" onClick={() => onResetSsl(d)} pendingLabel="Switching…">
                          Use automatic SSL
                        </AsyncButton>
                      )}
                      {d.kind === "custom" && (
                        <button className="btn-ghost btn-sm" onClick={() => setRemoveTarget(d)} title="Remove domain">
                          <Trash2 size={14} />
                        </button>
                      )}
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {sslDomain && (
        <form onSubmit={onUploadSsl} className="card card-pad" style={{ marginTop: 14 }}>
          <h4 style={{ marginBottom: 6 }}>Upload a certificate for {sslDomain.hostname}</h4>
          <p className="muted" style={{ marginBottom: 12 }}>
            Paste a PEM-encoded certificate (including any intermediate chain) and its matching private key.
          </p>
          <div className="form-field">
            <label>Certificate (PEM)</label>
            <textarea
              className="input"
              rows={5}
              required
              placeholder="-----BEGIN CERTIFICATE-----"
              value={certPem}
              onChange={(e) => setCertPem(e.target.value)}
              style={{ fontFamily: "var(--font-mono)", fontSize: "0.75rem", resize: "vertical" }}
            />
          </div>
          <div className="form-field">
            <label>Private key (PEM)</label>
            <textarea
              className="input"
              rows={5}
              required
              placeholder="-----BEGIN PRIVATE KEY-----"
              value={keyPem}
              onChange={(e) => setKeyPem(e.target.value)}
              style={{ fontFamily: "var(--font-mono)", fontSize: "0.75rem", resize: "vertical" }}
            />
          </div>
          {sslError && <p className="error-text" style={{ marginBottom: 10 }}>{sslError}</p>}
          <div style={{ display: "flex", gap: 8 }}>
            <button className="btn" type="submit" disabled={sslBusy}>
              {sslBusy ? "Uploading…" : "Activate certificate"}
            </button>
            <button className="btn-ghost" type="button" onClick={() => setSslDomain(null)}>Cancel</button>
          </div>
        </form>
      )}
      <ConfirmDialog
        open={Boolean(removeTarget)}
        title="Remove domain?"
        description={
          removeTarget
            ? `"${removeTarget.hostname}" will stop routing to this environment immediately. This can't be undone.`
            : ""
        }
        confirmLabel="Remove domain"
        tone="danger"
        busy={removing}
        onCancel={() => {
          if (!removing) setRemoveTarget(null);
        }}
        onConfirm={onRemove}
      />
    </div>
  );
}

/** Parses "KEY=VALUE" lines for bulk env-var paste -- blank lines and
 * "#"-comments are skipped, values may contain "=" (only the first one
 * splits), surrounding quotes on the value are stripped like a .env file. */
function parseEnvLines(text: string): { key: string; value: string }[] {
  return text
    .split("\n")
    .map((line) => line.trim())
    .filter((line) => line && !line.startsWith("#"))
    .map((line) => {
      const idx = line.indexOf("=");
      if (idx === -1) return { key: line, value: "" };
      let key = line.slice(0, idx).trim();
      let value = line.slice(idx + 1).trim();
      if (key.toLowerCase().startsWith("export ")) key = key.slice(7).trim();
      if ((value.startsWith('"') && value.endsWith('"')) || (value.startsWith("'") && value.endsWith("'"))) {
        value = value.slice(1, -1);
      }
      return { key, value };
    });
}

function EnvironmentSettingsTab({ env }: { env: Environment }) {
  const toast = useToast();
  const [secrets, setSecrets] = useState<EnvironmentSecret[] | null>(null);
  const [keyName, setKeyName] = useState("");
  const [value, setValue] = useState("");
  const [saving, setSaving] = useState(false);
  const [removingId, setRemovingId] = useState<string | null>(null);
  const [bulkMode, setBulkMode] = useState(false);
  const [bulkText, setBulkText] = useState("");
  const [bulkSaving, setBulkSaving] = useState(false);
  const [removeTarget, setRemoveTarget] = useState<EnvironmentSecret | null>(null);

  const load = useCallback(() => {
    environmentsApi.secrets(env.id).then((res) => setSecrets(res.results));
  }, [env.id]);

  useEffect(() => {
    load();
  }, [load]);

  const onSave = async (e: FormEvent) => {
    e.preventDefault();
    setSaving(true);
    try {
      await environmentsApi.setSecret(env.id, { key: keyName.trim(), value });
      setKeyName("");
      setValue("");
      toast("Environment variable saved", "success");
      load();
    } catch (err) {
      toast(err instanceof ApiError ? err.message : "Could not save environment variable.", "error");
    } finally {
      setSaving(false);
    }
  };

  const onBulkSave = async (e: FormEvent) => {
    e.preventDefault();
    const rows = parseEnvLines(bulkText);
    if (rows.length === 0) return;
    setBulkSaving(true);
    const failed: string[] = [];
    for (const row of rows) {
      try {
        await environmentsApi.setSecret(env.id, row);
      } catch {
        failed.push(row.key);
      }
    }
    setBulkSaving(false);
    load();
    if (failed.length === 0) {
      toast(`${rows.length} variable${rows.length === 1 ? "" : "s"} saved`, "success");
      setBulkText("");
      setBulkMode(false);
    } else {
      toast(`${rows.length - failed.length} saved, ${failed.length} failed: ${failed.join(", ")}`, "error");
      setBulkText(failed.map((k) => `${k}=`).join("\n"));
    }
  };

  const onRemove = async () => {
    if (!removeTarget) return;
    setRemovingId(removeTarget.id);
    try {
      await environmentsApi.removeSecret(env.id, removeTarget.id);
      toast(`${removeTarget.key} removed`, "success");
      setRemoveTarget(null);
      load();
    } catch (err) {
      toast(err instanceof ApiError ? err.message : "Could not remove environment variable.", "error");
    } finally {
      setRemovingId(null);
    }
  };

  return (
    <div>
      <Note title="Environment variables and secrets">
        They are passed to your app as environment variables and apply from the next deploy, or when you press <strong>Restart</strong> on the Overview. Secret values are write-only: once saved they cannot be read back, only replaced. Names that front-end frameworks put into the built files (for example <code>NEXT_PUBLIC_</code> or <code>VITE_</code>) are readable by anyone who opens the site, so never put a secret under such a name.
      </Note>
      <Note tone="warn" title="Staging is not a sandbox for real keys">
        Odoo's mail servers and scheduled jobs are switched off in a staging copy. Any other app sends e-mail and calls services exactly as it does in production: give it test keys here, or let it check <code>RUNCIFY_ENVIRONMENT_KIND</code>.
      </Note>
      {bulkMode ? (
        <form onSubmit={onBulkSave} className="card card-pad">
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "flex-start", marginBottom: 10 }}>
            <div>
              <h2>Paste multiple variables</h2>
              <p className="muted">One per line, as KEY=VALUE. Any number, any names. Values are encrypted.</p>
            </div>
            <button type="button" className="btn-ghost btn-sm" onClick={() => setBulkMode(false)}>
              Add one at a time
            </button>
          </div>
          <textarea
            className="input mono"
            rows={8}
            placeholder={"DATABASE_URL=postgres://...\nAPI_KEY=sk_live_...\nFEATURE_FLAG_X=true"}
            value={bulkText}
            onChange={(e) => setBulkText(e.target.value)}
            style={{ resize: "vertical", marginBottom: 10 }}
            autoFocus
          />
          <button className="btn" type="submit" disabled={bulkSaving || parseEnvLines(bulkText).length === 0}>
            <ShieldCheck size={14} />
            {bulkSaving ? "Saving..." : `Save ${parseEnvLines(bulkText).length || ""} variable${parseEnvLines(bulkText).length === 1 ? "" : "s"}`}
          </button>
        </form>
      ) : (
        <form onSubmit={onSave} className="card card-pad env-var-form">
          <div>
            <h2>Environment variables</h2>
            <p className="muted">Values are encrypted and never shown again after saving.</p>
          </div>
          <input className="input mono" placeholder="DATABASE_URL" value={keyName} onChange={(e) => setKeyName(e.target.value)} required />
          <input className="input mono" placeholder="Value" value={value} onChange={(e) => setValue(e.target.value)} required />
          <button className="btn" type="submit" disabled={saving}>
            <ShieldCheck size={14} />
            {saving ? "Saving..." : "Save variable"}
          </button>
          <button type="button" className="btn-ghost btn-sm" onClick={() => setBulkMode(true)} style={{ gridColumn: "1 / -1", justifySelf: "start" }}>
            Paste multiple at once
          </button>
        </form>
      )}

      {!secrets ? (
        <Skeleton height={100} />
      ) : secrets.length === 0 ? (
        <EmptyState icon={Settings} title="No variables yet" description="Add the runtime settings this environment needs." />
      ) : (
        <div className="card">
          <table>
            <thead>
              <tr>
                <th>Name</th>
                <th>Added</th>
                <th></th>
              </tr>
            </thead>
            <tbody>
              {secrets.map((secret) => (
                <tr key={secret.id}>
                  <td className="mono">{secret.key}</td>
                  <td className="muted">{timeAgo(secret.created_at)}</td>
                  <td>
                    <button className="btn-ghost btn-sm" onClick={() => setRemoveTarget(secret)} disabled={removingId === secret.id} title="Remove variable">
                      <Trash2 size={14} />
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <ConfirmDialog
        open={Boolean(removeTarget)}
        title="Remove environment variable?"
        description={
          removeTarget
            ? `"${removeTarget.key}" will be removed and unset on the next deploy. This can't be undone.`
            : ""
        }
        confirmLabel="Remove variable"
        tone="danger"
        busy={removingId === removeTarget?.id}
        onCancel={() => {
          if (!removingId) setRemoveTarget(null);
        }}
        onConfirm={onRemove}
      />
    </div>
  );
}

function listToText(value: string[]) {
  return value.join("\n");
}

function textToList(value: string) {
  return value
    .split(/\r?\n|,/)
    .map((item) => item.trim())
    .filter(Boolean);
}

function ProjectRuntimeSettings({ project }: { project: Project }) {
  const toast = useToast();
  const [config, setConfig] = useState<ProjectRuntimeConfig | null>(project.runtime_config);
  const [saving, setSaving] = useState(false);
  const [addonsText, setAddonsText] = useState(listToText(project.runtime_config?.odoo_addons_paths ?? []));
  const [modulesText, setModulesText] = useState(listToText(project.runtime_config?.odoo_modules ?? []));

  useEffect(() => {
    let alive = true;
    projectsApi
      .runtimeConfig(project.id)
      .then((res) => {
        if (!alive) return;
        setConfig(res);
        setAddonsText(listToText(res.odoo_addons_paths));
        setModulesText(listToText(res.odoo_modules));
      })
      .catch((err) => toast(err instanceof ApiError ? err.message : "Could not load runtime settings.", "error"));
    return () => {
      alive = false;
    };
  }, [project.id, toast]);

  const patch = <K extends keyof ProjectRuntimeConfig>(key: K, value: ProjectRuntimeConfig[K]) => {
    setConfig((current) => (current ? { ...current, [key]: value } : current));
  };

  const onSave = async (e: FormEvent) => {
    e.preventDefault();
    if (!config) return;
    setSaving(true);
    try {
      const updated = await projectsApi.updateRuntimeConfig(project.id, {
        ...config,
        odoo_addons_paths: textToList(addonsText),
        odoo_modules: textToList(modulesText),
      });
      setConfig(updated);
      setAddonsText(listToText(updated.odoo_addons_paths));
      setModulesText(listToText(updated.odoo_modules));
      toast("Project runtime settings saved", "success");
    } catch (err) {
      toast(err instanceof ApiError ? err.message : "Could not save runtime settings.", "error");
    } finally {
      setSaving(false);
    }
  };

  if (!config) return <Skeleton height={220} />;

  return (
    <>
      <Note title="Runtime settings">
        How your app is built and started. A change applies from the <strong>next deploy</strong>. The root directory is for monorepos (the folder your app lives in). The health check path is asked after every deploy: if it does not answer with a success code, the new version is not switched on. Worker and scheduler commands start extra processes next to the app, for example Celery.
      </Note>
    <form onSubmit={onSave} className="card card-pad" style={{ marginBottom: 14 }}>
      <div style={{ display: "flex", justifyContent: "space-between", gap: 12, alignItems: "flex-start", marginBottom: 14 }}>
        <div>
          <h2>Project runtime</h2>
          <p className="muted">Build commands, ports, health checks, and stack-specific deploy settings.</p>
        </div>
        <button className="btn" type="submit" disabled={saving}>
          <Settings size={14} />
          {saving ? "Saving..." : "Save runtime"}
        </button>
      </div>

      <div className="runtime-grid">
        <label>
          <span className="field-label">Root directory</span>
          <input className="input mono" value={config.root_directory} onChange={(e) => patch("root_directory", e.target.value)} placeholder="." />
        </label>
        <label>
          <span className="field-label">App port</span>
          <input className="input mono" type="number" min={1} max={65535} value={config.app_port} onChange={(e) => patch("app_port", Number(e.target.value))} />
        </label>
        <label>
          <span className="field-label">Health check path</span>
          <input className="input mono" value={config.health_check_path} onChange={(e) => patch("health_check_path", e.target.value)} placeholder="/" />
        </label>
      </div>

      {project.stack === "dockerfile" ? (
        <div className="runtime-grid" style={{ marginTop: 12 }}>
          <label>
            <span className="field-label">Dockerfile path</span>
            <input className="input mono" value={config.dockerfile_path} onChange={(e) => patch("dockerfile_path", e.target.value)} />
          </label>
          <label>
            <span className="field-label">Build context</span>
            <input className="input mono" value={config.build_context} onChange={(e) => patch("build_context", e.target.value)} />
          </label>
        </div>
      ) : project.stack === "odoo" ? (
        <div className="runtime-grid" style={{ marginTop: 12 }}>
          <label>
            <span className="field-label">Addon paths</span>
            <textarea className="input mono" rows={3} value={addonsText} onChange={(e) => setAddonsText(e.target.value)} placeholder="addons" />
          </label>
          <label>
            <span className="field-label">Filestore path</span>
            <input className="input mono" value={config.odoo_filestore_path} onChange={(e) => patch("odoo_filestore_path", e.target.value)} />
          </label>
          <label>
            <span className="field-label">Update policy</span>
            <select className="input" value={config.odoo_update_policy} onChange={(e) => patch("odoo_update_policy", e.target.value as ProjectRuntimeConfig["odoo_update_policy"])}>
              <option value="changed_modules">Changed modules</option>
              <option value="manual">Manual module list</option>
              <option value="none">No module updates</option>
            </select>
          </label>
          <label>
            <span className="field-label">Manual modules</span>
            <textarea className="input mono" rows={3} value={modulesText} onChange={(e) => setModulesText(e.target.value)} placeholder="sale, stock" />
          </label>
        </div>
      ) : (
        <>
          <div className="runtime-grid" style={{ marginTop: 12 }}>
            <label>
              <span className="field-label">Install command</span>
              <input className="input mono" value={config.install_command} onChange={(e) => patch("install_command", e.target.value)} />
            </label>
            <label>
              <span className="field-label">Build command</span>
              <input className="input mono" value={config.build_command} onChange={(e) => patch("build_command", e.target.value)} />
            </label>
            <label>
              <span className="field-label">Start command</span>
              <input className="input mono" value={config.start_command} onChange={(e) => patch("start_command", e.target.value)} />
            </label>
          </div>
          <div className="runtime-grid" style={{ marginTop: 12 }}>
            <label>
              <span className="field-label">Output directory</span>
              <input className="input mono" value={config.output_directory} onChange={(e) => patch("output_directory", e.target.value)} placeholder="dist" />
            </label>
            <label>
              <span className="field-label">Migration command</span>
              <input className="input mono" value={config.migration_command} onChange={(e) => patch("migration_command", e.target.value)} />
            </label>
            <label>
              <span className="field-label">Worker command</span>
              <input className="input mono" value={config.worker_command} onChange={(e) => patch("worker_command", e.target.value)} />
            </label>
            <label>
              <span className="field-label">Scheduler command</span>
              <input className="input mono" value={config.scheduler_command} onChange={(e) => patch("scheduler_command", e.target.value)} />
            </label>
          </div>
        </>
      )}
    </form>
    </>
  );
}

function EnterpriseCard({ project }: { project: Project }) {
  const toast = useToast();
  const [info, setInfo] = useState<EnterpriseInfo | null>(null);
  const [form, setForm] = useState({ repo: "", branch: "", token: "" });
  const [saving, setSaving] = useState(false);
  useEffect(() => {
    projectsApi.enterprise(project.id).then((d) => { setInfo(d); setForm({ repo: d.repo, branch: d.branch, token: "" }); }).catch(() => setInfo(null));
  }, [project.id]);
  if (!info) return null;
  const canEdit = project.current_user_role === "owner" || project.current_user_role === "admin";
  return (
    <div className="card card-pad" style={{ marginBottom: 18 }}>
      <h3 style={{ marginTop: 0 }}>Odoo Enterprise</h3>
      <p className="muted">The Enterprise addons for your Odoo version are added to your app each time it is built. The subscription is yours to hold with Odoo.</p>
      <p>{info.platform_source ? "The platform provides the Enterprise addons." : "The platform does not provide the addons."}{info.repo ? ` Building from ${info.repo}${info.branch ? ` (${info.branch})` : ""}.` : ""}</p>
      {info.own_source_allowed ? (
        <form
          onSubmit={async (e) => {
            e.preventDefault();
            setSaving(true);
            try {
              const d = await projectsApi.saveEnterprise(project.id, { enterprise_repo: form.repo.trim(), enterprise_branch: form.branch.trim(), ...(form.token.trim() ? { enterprise_token: form.token.trim() } : {}) });
              setInfo(d);
              setForm({ repo: d.repo, branch: d.branch, token: "" });
              toast("Enterprise settings saved. They apply from the next deploy.", "success");
            } catch (err) {
              toast(err instanceof Error ? err.message : "Could not save", "error");
            } finally {
              setSaving(false);
            }
          }}
        >
          <div className="runtime-grid">
            <div className="form-field"><label>Your Enterprise repository</label><input className="input mono" disabled={!canEdit} placeholder="owner/name (empty = the platform's)" value={form.repo} onChange={(e) => setForm({ ...form, repo: e.target.value })} /></div>
            <div className="form-field"><label>Branch</label><input className="input mono" disabled={!canEdit} placeholder="blank = Odoo version" value={form.branch} onChange={(e) => setForm({ ...form, branch: e.target.value })} /></div>
            <div className="form-field"><label>Access token {info.has_token ? "(saved, type to replace)" : ""}</label><input className="input mono" type="password" autoComplete="off" disabled={!canEdit} value={form.token} onChange={(e) => setForm({ ...form, token: e.target.value })} /></div>
          </div>
          {canEdit && <button className="btn btn-sm" disabled={saving}>{saving ? "Saving…" : "Save Enterprise settings"}</button>}
        </form>
      ) : null}
    </div>
  );
}

function ProjectAdvancedCard({ project, env }: { project: Project; env: Environment }) {
  const toast = useToast();
  const [ver, setVer] = useState<{ options: string[]; version: string; locked: string } | null>(null);
  const [pick, setPick] = useState("");
  const [label, setLabel] = useState("");
  const [gh, setGh] = useState<Awaited<ReturnType<typeof projectsApi.githubStatus>> | null>(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    projectsApi.versionInfo(project.id).then((v) => { setVer(v); setPick(v.version); }).catch(() => {});
    projectsApi.githubStatus(project.id).then(setGh).catch(() => {});
  }, [project.id]);
  const act = async (fn: () => Promise<{ message: string }>) => {
    setBusy(true);
    try { toast((await fn()).message, "success"); } catch (e) { toast(e instanceof Error ? e.message : "Could not save", "error"); } finally { setBusy(false); }
  };
  return (
    <div className="card card-pad" style={{ marginBottom: 18 }}>
      <h3 style={{ marginTop: 0 }}>Version, address and GitHub</h3>
      <div className="runtime-grid">
        <div className="form-field">
          <label>{project.stack === "odoo" ? "Odoo" : "Runtime"} version</label>
          {ver?.locked ? <p className="muted">{ver.locked}</p> : (
            <div style={{ display: "flex", gap: 8 }}>
              <select className="input" value={pick} onChange={(e) => setPick(e.target.value)}>{(ver?.options.length ? ver.options : [ver?.version ?? ""]).map((o) => <option key={o}>{o}</option>)}</select>
              <button className="btn btn-sm" disabled={busy || !ver || pick === ver.version} onClick={() => act(() => projectsApi.setVersion(project.id, pick))}>Save</button>
            </div>
          )}
        </div>
        <div className="form-field">
          <label>Public address (the part before the platform domain)</label>
          <div style={{ display: "flex", gap: 8 }}>
            <input className="input mono" placeholder="my-shop" value={label} onChange={(e) => setLabel(e.target.value.toLowerCase())} />
            <button className="btn btn-sm" disabled={busy || label.length < 3} onClick={() => act(() => projectsApi.setAddress(project.id, env.id, label))}>Rename</button>
          </div>
          <span className="faint">Live in a moment, no redeploy needed. Your own domains are under Domains.</span>
        </div>
        <div className="form-field">
          <label>GitHub connection</label>
          {!gh ? <span className="faint">Checking…</span> : !gh.connected ? <span className="muted">Not connected.</span> : (
            <div>
              <div><span className={`pill pill-${gh.access === "ok" ? "success" : gh.access === "failed" ? "danger" : "neutral"}`}>{gh.access === "ok" ? "Repository reachable" : gh.access === "failed" ? "Cannot reach it" : "Manual connection"}</span> {gh.repo}</div>
              {gh.detail && <div className="faint">{gh.detail}</div>}
              <div className="faint">{gh.last_webhook_at ? `GitHub last pushed us an event ${new Date(gh.last_webhook_at).toLocaleString()}.` : "No push event from GitHub received yet."}</div>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}

function MigrationCard({ project }: { project: Project }) {
  const toast = useToast();
  const [target, setTarget] = useState("");
  const [notes, setNotes] = useState("");
  const [busy, setBusy] = useState(false);
  const [options, setOptions] = useState<string[]>([]);
  useEffect(() => { projectsApi.versionInfo(project.id).then((v) => setOptions(v.options.filter((o) => o !== project.stack_version))).catch(() => {}); }, [project.id, project.stack_version]);
  return (
    <form className="card card-pad" style={{ marginBottom: 18 }} onSubmit={async (e) => {
      e.preventDefault();
      setBusy(true);
      try {
        await supportApi.open({ subject: `Migrate ${project.name} from Odoo ${project.stack_version} to Odoo ${target}`, message: `Please migrate the database of ${project.name} (Odoo ${project.edition === "enterprise" ? "Enterprise" : "Community"} ${project.stack_version}) to Odoo ${target}.\n\n${notes}`, priority: "normal", category: "migration", project: project.id });
        toast("Migration request sent. We will reply in your support tickets.", "success"); setNotes("");
      } catch (err) { toast(err instanceof Error ? err.message : "Could not send the request", "error"); } finally { setBusy(false); }
    }}>
      <h3 style={{ marginTop: 0 }}>Move to another Odoo version</h3>
      <p className="muted">An Odoo database cannot simply change major version: it has to be migrated, and your custom modules checked. Send a migration request and we will plan it with you. Take a backup first, and try it on staging.</p>
      <div className="runtime-grid">
        <div className="form-field"><label>Move to Odoo</label>
          <select className="input" required value={target} onChange={(e) => setTarget(e.target.value)}><option value="">Choose…</option>{options.map((o) => <option key={o} value={o}>{o}</option>)}</select></div>
        <div className="form-field" style={{ gridColumn: "span 2" }}><label>Anything we should know <span className="faint">(optional)</span></label><input className="input" value={notes} onChange={(e) => setNotes(e.target.value)} placeholder="Custom modules, a deadline, a quiet time to do it" /></div>
      </div>
      <button className="btn btn-sm" disabled={busy || !target}>{busy ? "Sending…" : "Send the migration request"}</button>
    </form>
  );
}

function ProjectSettingsTab({ project, env }: { project: Project; env: Environment }) {
  return (
    <div>
      <ProjectAdvancedCard project={project} env={env} />
      <RevisionCard projectId={project.id} />
      <RegionCard project={project} />
      {env.kind !== "production" && <CopyDataCard project={project} env={env} />}
      {project.stack === "odoo" && <MigrationCard project={project} />}
      {project.edition === "enterprise" && <EnterpriseCard project={project} />}
      <ProjectRuntimeSettings project={project} />
      <EnvironmentSettingsTab env={env} />
    </div>
  );
}

function RoleMatrix() {
  const [m, setM] = useState<{ roles: { key: string; label: string; summary: string }[]; capabilities: { label: string; note: string; roles: string[] }[] } | null>(null);
  useEffect(() => { projectsApi.roleMatrix().then(setM).catch(() => setM(null)); }, []);
  if (!m) return null;
  return (
    <div className="card card-pad" style={{ marginBottom: 24 }}>
      <h3 style={{ marginTop: 0 }}>What each role can do</h3>
      <div className="table-scroll">
        <table className="role-table">
          <thead><tr><th>Access</th>{m.roles.map((r) => <th key={r.key}>{r.label}</th>)}</tr></thead>
          <tbody>
            {m.capabilities.map((c) => (
              <tr key={c.label}>
                <td>{c.label}{c.note && <div className="muted small">{c.note}</div>}</td>
                {m.roles.map((r) => <td key={r.key} className={c.roles.includes(r.key) ? "yes" : "no"}>{c.roles.includes(r.key) ? "✓" : "–"}</td>)}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <ul className="role-summaries">{m.roles.map((r) => <li key={r.key}><b>{r.label}</b> {r.summary}</li>)}</ul>
    </div>
  );
}

function WebhooksCard({ projectId }: { projectId: string }) {
  const toast = useToast();
  const [hooks, setHooks] = useState<Webhook[] | null>(null);
  const [kind, setKind] = useState("slack");
  const [url, setUrl] = useState("");
  const [label, setLabel] = useState("");
  const load = () => projectsApi.webhooks(projectId).then((d) => setHooks(d.webhooks)).catch(() => setHooks(null));
  useEffect(() => { load(); }, [projectId]); // eslint-disable-line react-hooks/exhaustive-deps
  if (!hooks) return null;
  const fail = (err: unknown) => toast(err instanceof ApiError ? err.message : "Something went wrong.", "error");
  const add = async (e: React.FormEvent) => {
    e.preventDefault();
    try { await projectsApi.addWebhook(projectId, kind, url, label); setUrl(""); setLabel(""); toast("Webhook added", "success"); load(); } catch (err) { fail(err); }
  };
  return (
    <div className="card card-pad" style={{ marginBottom: 24 }}>
      <h3 style={{ marginTop: 0 }}>Chat and webhook alerts</h3>
      <p className="muted">Also send this project's notifications (failed backups, failed deploys, alerts, payments) to Slack, Discord or any web address that accepts JSON. The address is stored encrypted and never shown again. Only https addresses on the public internet work.</p>
      {hooks.map((h) => (
        <div key={h.id} className="check-row" style={{ justifyContent: "space-between", gap: 8, flexWrap: "wrap" }}>
          <span>{h.kind} · {h.label || h.host} <span className="muted small">({h.host}){h.last_status ? ` · last: ${h.last_status}` : ""}</span></span>
          <span style={{ display: "flex", gap: 6 }}>
            <button className="btn btn-sm" type="button" onClick={async () => { try { const r = await projectsApi.testWebhook(projectId, h.id); toast(`Test: ${r.last_status}`, r.last_status.startsWith("ok") ? "success" : "error"); load(); } catch (err) { fail(err); } }}>Send test</button>
            <button className="btn btn-sm" type="button" onClick={async () => { try { await projectsApi.setWebhook(projectId, h.id, !h.enabled); load(); } catch (err) { fail(err); } }}>{h.enabled ? "Pause" : "Resume"}</button>
            <button className="btn btn-sm" type="button" onClick={async () => { try { await projectsApi.removeWebhook(projectId, h.id); load(); } catch (err) { fail(err); } }}>Remove</button>
          </span>
        </div>
      ))}
      <form onSubmit={add} style={{ display: "flex", gap: 8, flexWrap: "wrap", marginTop: 10 }}>
        <select value={kind} onChange={(e) => setKind(e.target.value)}><option value="slack">Slack</option><option value="discord">Discord</option><option value="generic">Generic JSON</option></select>
        <input placeholder="https://hooks.slack.com/…" value={url} onChange={(e) => setUrl(e.target.value)} required style={{ flex: "1 1 260px" }} />
        <input placeholder="Label (optional)" value={label} onChange={(e) => setLabel(e.target.value)} style={{ flex: "0 1 160px" }} />
        <button className="btn btn-sm btn-primary">Add webhook</button>
      </form>
    </div>
  );
}

function StagingAccessCard({ projectId }: { projectId: string }) {
  const toast = useToast();
  const [data, setData] = useState<{ restrict: boolean; members: { user_id: string; email: string; role: string; allowed: boolean }[] } | null>(null);
  const [restrict, setRestrict] = useState(false);
  const [chosen, setChosen] = useState<Set<string>>(new Set());
  const [forbidden, setForbidden] = useState(false);
  useEffect(() => {
    projectsApi.stagingAccess(projectId).then((d) => { setData(d); setRestrict(d.restrict); setChosen(new Set(d.members.filter((x) => x.allowed).map((x) => x.user_id))); }).catch(() => setData(null));
  }, [projectId]);
  if (!data) return null;
  const save = async () => {
    try { await projectsApi.setStagingAccess(projectId, restrict, [...chosen]); toast("Staging access saved", "success"); }
    catch (err) { if (err instanceof ApiError && err.status === 403) setForbidden(true); toast(err instanceof ApiError ? err.message : "Could not save.", "error"); }
  };
  return (
    <div className="card card-pad" style={{ marginBottom: 24 }}>
      <h3 style={{ marginTop: 0 }}>Staging access</h3>
      <p className="muted">Choose who may deploy, rebuild, wake or drop a staging or development environment, and who may create new ones. Production is not covered by this. You (the Owner) are always allowed.</p>
      <label className="check-row"><input type="checkbox" checked={restrict} onChange={(e) => setRestrict(e.target.checked)} /> Only the people I choose below may change stagings (when off, every member whose role can deploy may)</label>
      {restrict && (
        <div className="access-list">
          {data.members.length === 0 && <p className="muted">There is nobody else on this project yet.</p>}
          {data.members.map((m) => (
            <label key={m.user_id} className="check-row"><input type="checkbox" checked={chosen.has(m.user_id)} onChange={(e) => { const n = new Set(chosen); if (e.target.checked) n.add(m.user_id); else n.delete(m.user_id); setChosen(n); }} /> {m.email} <span className="muted">({m.role})</span></label>
          ))}
        </div>
      )}
      <button className="btn btn-sm" type="button" onClick={save} disabled={forbidden}>Save staging access</button>
      {forbidden && <p className="muted small">Only the Owner can change this.</p>}
    </div>
  );
}

function GithubCollaboratorsCard({ projectId }: { projectId: string }) {
  const toast = useToast();
  const [data, setData] = useState<{ connected: boolean; repo?: string; error: string; results: { username: string; permission: "push" | "pull"; state: "added" | "invited"; avatar: string }[] } | null>(null);
  const [name, setName] = useState("");
  const [perm, setPerm] = useState<"push" | "pull">("pull");
  const [hits, setHits] = useState<{ login: string; avatar: string }[]>([]);
  const load = useCallback(() => { projectsApi.collaborators(projectId).then(setData).catch(() => setData(null)); }, [projectId]);
  useEffect(() => { load(); }, [load]);
  useEffect(() => {
    if (name.trim().length < 2) { setHits([]); return; }
    const t = setTimeout(() => { projectsApi.githubUsers(projectId, name.trim()).then((r) => setHits(r.results)).catch(() => setHits([])); }, 350);
    return () => clearTimeout(t);
  }, [name, projectId]);
  if (!data || !data.connected) return null;
  const add = async (e: FormEvent) => {
    e.preventDefault();
    try { const r = await projectsApi.addCollaborator(projectId, name.trim().replace(/^@/, ""), perm); toast(r.state === "invited" ? "GitHub sent the invitation" : "Already has access", "success"); setName(""); setHits([]); load(); }
    catch (err) { toast(err instanceof ApiError ? err.message : "Could not add.", "error"); }
  };
  const remove = async (u: string) => {
    if (!window.confirm(`Take ${u} off the GitHub repository? Their platform access does not change.`)) return;
    try { await projectsApi.removeCollaborator(projectId, u); load(); } catch (err) { toast(err instanceof ApiError ? err.message : "Could not remove.", "error"); }
  };
  return (
    <div className="card card-pad" style={{ marginBottom: 24 }}>
      <h3 style={{ marginTop: 0 }}>GitHub collaborators</h3>
      <p className="muted">People who can open <code>{data.repo}</code> on GitHub. This list is separate from the team above: a person can be a team member only, a GitHub collaborator only, or both. Adding or removing someone here never changes their access to this console.</p>
      {data.error && <div className="note warn"><span>{data.error}</span> <button className="btn btn-sm" type="button" onClick={load}>Try again</button></div>}
      {data.results.length > 0 && (
        <table><thead><tr><th>GitHub username</th><th>Access on GitHub</th><th></th></tr></thead><tbody>
          {data.results.map((c) => (
            <tr key={c.username}><td>{c.avatar && <img src={c.avatar} alt="" width={20} height={20} style={{ borderRadius: 10, verticalAlign: "middle", marginRight: 8 }} />}{c.username}{c.state === "invited" && <span className="muted"> (invited, not accepted yet)</span>}</td><td>{c.permission === "push" ? "Write (can push code)" : "Read (can only look)"}</td><td><button className="btn btn-sm btn-danger" type="button" onClick={() => remove(c.username)}>Remove</button></td></tr>
          ))}
        </tbody></table>
      )}
      <form onSubmit={add} className="inline-form" style={{ marginTop: 12 }}>
        <input className="input" placeholder="Search or type a GitHub username" value={name} onChange={(e) => setName(e.target.value)} list="gh-hits" required />
        <datalist id="gh-hits">{hits.map((h) => <option key={h.login} value={h.login} />)}</datalist>
        <select className="input" value={perm} onChange={(e) => setPerm(e.target.value as "push" | "pull")}><option value="pull">Read (can only look)</option><option value="push">Write (can push code)</option></select>
        <button className="btn btn-sm">Invite on GitHub</button>
      </form>
      <p className="muted small">GitHub emails them an invitation to accept. They do not get a platform account or any access to this project's console.</p>
    </div>
  );
}

function FeaturesTab({ projectId }: { projectId: string }) {
  const [d, setD] = useState<{ stack: string; plan: string; role: string; results: { group: string; title: string; text: string; enabled: boolean; why: string }[] } | null>(null);
  useEffect(() => { projectsApi.features(projectId).then(setD).catch(() => setD(null)); }, [projectId]);
  if (!d) return <Skeleton height={120} />;
  const groups = [...new Set(d.results.map((r) => r.group))];
  return (
    <div>
      <Note title="What is enabled for this project">Based on your stack ({d.stack}), your plan ({d.plan || "none"}) and your role ({d.role || "none"}). Anything that is off tells you why.</Note>
      {groups.map((g) => (
        <div key={g} className="card card-pad" style={{ marginBottom: 16 }}>
          <h3 style={{ marginTop: 0 }}>{g}</h3>
          <ul className="feature-rows">
            {d.results.filter((r) => r.group === g).map((r) => (
              <li key={r.title} className={r.enabled ? "on" : "off"}>
                <span className="mark">{r.enabled ? "✓" : "–"}</span>
                <div><b>{r.title}</b><div className="muted">{r.text}</div>{!r.enabled && r.why && <div className="why">{r.why}</div>}</div>
              </li>
            ))}
          </ul>
        </div>
      ))}
    </div>
  );
}

function RegionCard({ project }: { project: Project }) {
  const toast = useToast();
  const [info, setInfo] = useState<Awaited<ReturnType<typeof projectsApi.region>> | null>(null);
  const [choice, setChoice] = useState("");
  const [asking, setAsking] = useState(false);
  const [busy, setBusy] = useState(false);
  useEffect(() => { projectsApi.region(project.id).then(setInfo).catch(() => setInfo(null)); }, [project.id]);
  if (!info || info.dedicated || info.regions.length < 2) return null; // nowhere else to go: do not offer it
  const name = (code: string) => info.regions.find((r) => r.code === code)?.label ?? code;
  const move = async () => {
    setBusy(true);
    try { const r = await projectsApi.setRegion(project.id, choice); toast(r.message ?? "The move has started.", "success"); setAsking(false); }
    catch (err) { toast(err instanceof ApiError ? err.message : "Could not start the move.", "error"); } finally { setBusy(false); }
  };
  return (
    <div className="card card-pad" style={{ marginBottom: 16 }}>
      <h3 style={{ marginTop: 0 }}>Region</h3>
      <p className="muted">This project runs in {name(info.region)}. Moving copies the database and files to a server in the new region. Each environment is offline for a few minutes while that happens. The old copy stays until the new one works, and is started again if anything goes wrong.</p>
      <div className="inline-form" style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
        <select className="input" style={{ maxWidth: 280 }} aria-label="New region" value={choice} onChange={(e) => setChoice(e.target.value)}>
          <option value="">Choose a region…</option>
          {info.regions.filter((r) => !r.current).map((r) => <option key={r.code} value={r.code} disabled={!r.available}>{r.label}{r.available ? "" : " (full right now)"}</option>)}
        </select>
        <button className="btn btn-secondary" type="button" disabled={!choice || project.current_user_role !== "owner"} onClick={() => setAsking(true)}>Move project</button>
      </div>
      {project.current_user_role !== "owner" && <p className="muted small">Only the Owner can move the project.</p>}
      <ConfirmDialog open={asking} title={`Move ${project.name} to ${name(choice)}?`} description="Every environment goes offline for a few minutes while its data is copied. If you use an A record for your own domain, change it to the new server afterwards; a CNAME follows by itself."
        confirmLabel={busy ? "Starting…" : "Move it"} busy={busy} onConfirm={move} onCancel={() => setAsking(false)} />
    </div>
  );
}

function CopyDataCard({ project, env }: { project: Project; env: Environment }) {
  const toast = useToast();
  const [others, setOthers] = useState<Environment[]>([]);
  const [source, setSource] = useState("");
  const [asking, setAsking] = useState(false);
  const [busy, setBusy] = useState(false);
  useEffect(() => { setSource(""); projectsApi.environments(project.id).then((r) => setOthers((Array.isArray(r) ? r : r.results).filter((e: Environment) => e.id !== env.id))).catch(() => setOthers([])); }, [project.id, env.id]);
  const from = others.find((e) => e.id === source);
  const copy = async () => {
    setBusy(true);
    try { const r = await environmentsApi.copyData(env.id, source); toast(r.started ? r.message! : `Data copied from ${from?.branch}.`, "success"); setAsking(false); }
    catch (err) { toast(err instanceof ApiError ? err.message : "Could not copy the data.", "error"); } finally { setBusy(false); }
  };
  return (
    <div className="card card-pad" style={{ marginBottom: 16 }}>
      <h3 style={{ marginTop: 0 }}>Copy data into {env.branch}</h3>
      <p className="muted">Replaces this environment's database and files with a copy of another environment. The code stays as it is. A safety backup of {env.branch} is taken first.</p>
      <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
        <select className="input" style={{ maxWidth: 280 }} aria-label="Copy from" value={source} onChange={(e) => setSource(e.target.value)}>
          <option value="">Copy from…</option>
          {others.map((e) => <option key={e.id} value={e.id}>{e.branch} ({e.kind})</option>)}
        </select>
        <button className="btn btn-secondary" type="button" disabled={!source} onClick={() => setAsking(true)}>Copy data</button>
      </div>
      <ConfirmDialog open={asking} title={`Replace the data of ${env.branch}?`} description={`Everything in ${env.branch} is replaced by a copy of ${from?.branch}.`} confirmLabel={busy ? "Copying…" : "Replace the data"} busy={busy} tone="danger" onConfirm={copy} onCancel={() => setAsking(false)} />
    </div>
  );
}

function RevisionCard({ projectId }: { projectId: string }) {
  const toast = useToast();
  const [r, setR] = useState<{ pinned: boolean; image: string; commit: string; message: string; deployed: string | null } | null>(null);
  useEffect(() => { projectsApi.revision(projectId).then(setR).catch(() => setR(null)); }, [projectId]);
  if (!r) return null;
  const set = async (pinned: boolean) => {
    try { const x = await projectsApi.setRevision(projectId, pinned); setR({ ...r, pinned: x.pinned }); toast(pinned ? "Rebuilds will keep the image you have" : "Rebuilds follow the newest patched image", "success"); }
    catch (err) { toast(err instanceof ApiError ? err.message : "Could not save.", "error"); }
  };
  return (
    <div className="card card-pad" style={{ marginBottom: 16 }}>
      <h3 style={{ marginTop: 0 }}>Revision</h3>
      <p className="muted">Choose whether rebuilds follow the newest patched base image for this version, or stay on the exact image you have today.</p>
      <div className="segmented" style={{ marginBottom: 12 }}>
        <button type="button" className={`segmented-option ${!r.pinned ? "active" : ""}`} onClick={() => set(false)}>Latest (security patches on every rebuild)</button>
        <button type="button" className={`segmented-option ${r.pinned ? "active" : ""}`} onClick={() => set(true)}>Pinned (this exact image until you unpin)</button>
      </div>
      {r.image && <p className="muted small">Running <code>{r.image}</code>{r.commit && <> · commit <code>{r.commit}</code></>}{r.message && <> · {r.message}</>}</p>}
    </div>
  );
}

function TeamTab({ projectId }: { projectId: string }) {
  const toast = useToast();
  const [members, setMembers] = useState<ProjectMember[] | null>(null);
  const [invitations, setInvitations] = useState<ProjectInvitation[] | null>(null);
  const [email, setEmail] = useState("");
  const [role, setRole] = useState<ProjectInvitation["role"]>("developer");
  const [github, setGithub] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [roles, setRoles] = useState<CustomRole[]>([]);
  const [roleForm, setRoleForm] = useState({ name: "", base_role: "developer", production_access: true });
  const loadRoles = useCallback(() => { projectsApi.roles().then(setRoles).catch(() => setRoles([])); }, []);
  useEffect(() => { loadRoles(); }, [loadRoles]);

  const removeMember = async (m: ProjectMember) => {
    if (!window.confirm(`Remove ${m.email} from this project?${m.github_username ? " They will also be taken off the GitHub repository." : ""}`)) return;
    try {
      await projectsApi.removeMember(projectId, m.id);
      toast(`${m.email} was removed`, "success");
      load();
    } catch (err) {
      toast(err instanceof ApiError ? err.message : "Could not remove this person.", "error");
    }
  };

  const load = useCallback(() => {
    projectsApi.members(projectId).then((res) => setMembers(res.results));
    projectsApi.invitations(projectId).then((res) => setInvitations(res.results));
  }, [projectId]);

  useEffect(() => {
    load();
  }, [load]);

  const onInvite = async (e: FormEvent) => {
    e.preventDefault();
    setSubmitting(true);
    try {
      await projectsApi.invite(projectId, { email: email.trim(), role, github_username: github.trim() || undefined });
      setEmail("");
      setGithub("");
      toast("Invitation created for this project", "success");
      load();
    } catch (err) {
      toast(err instanceof ApiError ? err.message : "Could not create invitation.", "error");
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div>
      <Note title="Who can do what">
        An invited person only sees this project, and only what their role allows (see the table below). Add a GitHub username to also give them access to the repository: write access for owners, admins and developers, read access otherwise. Removing someone here takes them off the repository too. Build your own named roles, for example a contractor with no production access.
      </Note>
      <form onSubmit={onInvite} className="card card-pad invite-card">
        <div>
          <h2>Invite project user</h2>
          <p className="muted">The invited user will only see this project and the features allowed by their role.</p>
        </div>
        <input className="input" type="email" placeholder="developer@company.com" value={email} onChange={(e) => setEmail(e.target.value)} required />
        <input className="input" placeholder="GitHub username (optional)" aria-label="GitHub username" value={github} onChange={(e) => setGithub(e.target.value)} />
        <select className="input" aria-label="Role" value={role} onChange={(e) => setRole(e.target.value as ProjectInvitation["role"])}>
          <option value="manager">Manager</option>
          <option value="admin">Admin</option>
          <option value="developer">Developer</option>
          <option value="tester">Tester</option>
          <option value="billing_viewer">Billing</option>
          <option value="viewer">Viewer</option>
        </select>
        <button className="btn" type="submit" disabled={submitting}>
          <Users size={14} />
          {submitting ? "Inviting…" : "Invite"}
        </button>
      </form>

      <div className="card card-pad" style={{ margin: "16px 0" }}>
        <h3 style={{ marginTop: 0 }}>Your named roles</h3>
        <p className="muted">Build a role on a built-in one, for example a contractor who can work on staging but never touch production. Give it to people in the table above.</p>
        {roles.length > 0 && (
          <ul className="role-chips">
            {roles.map((r) => (
              <li key={r.id}><strong>{r.name}</strong> <span className="faint">{r.base_role.replace("_", " ")}{r.production_access ? "" : ", no production"} · {r.members} {r.members === 1 ? "person" : "people"}</span>
                <button className="btn btn-ghost btn-sm" aria-label={`Delete role ${r.name}`} onClick={async () => { if (window.confirm(`Delete the role ${r.name}? People keep their built-in role.`)) { await projectsApi.deleteRole(r.id); loadRoles(); load(); } }}>Delete</button>
              </li>
            ))}
          </ul>
        )}
        <form className="invite-card" onSubmit={async (e) => { e.preventDefault(); try { await projectsApi.createRole(roleForm); setRoleForm({ ...roleForm, name: "" }); toast("Role created", "success"); loadRoles(); } catch (err) { toast(err instanceof Error ? err.message : "Could not create the role", "error"); } }}>
          <input className="input" required minLength={2} maxLength={40} placeholder="Role name, e.g. Contractor" aria-label="Role name" value={roleForm.name} onChange={(e) => setRoleForm({ ...roleForm, name: e.target.value })} />
          <select className="input" aria-label="Built on" value={roleForm.base_role} onChange={(e) => setRoleForm({ ...roleForm, base_role: e.target.value })}>
            <option value="admin">Built on Admin</option><option value="developer">Built on Developer</option><option value="tester">Built on Tester</option><option value="billing_viewer">Built on Billing viewer</option>
          </select>
          <label className="check-row"><input type="checkbox" checked={roleForm.production_access} onChange={(e) => setRoleForm({ ...roleForm, production_access: e.target.checked })} /> May touch production</label>
          <button className="btn btn-sm">Create role</button>
        </form>
      </div>

      <StagingAccessCard projectId={projectId} />
      <WebhooksCard projectId={projectId} />
      <GithubCollaboratorsCard projectId={projectId} />
      <RoleMatrix />

      <div className="team-grid">
        <div className="card">
          <table>
            <thead>
              <tr>
                <th>Member</th>
                <th>Role</th>
                <th>GitHub</th>
                <th>Joined</th>
                <th></th>
              </tr>
            </thead>
            <tbody>
              {!members ? (
                <tr><td colSpan={5}><Skeleton height={32} /></td></tr>
              ) : members.length === 0 ? (
                <tr><td colSpan={5} className="muted">No members yet.</td></tr>
              ) : members.map((m) => (
                <tr key={m.id}>
                  <td>
                    <span style={{ display: "inline-flex", alignItems: "center", gap: 8 }}>
                      {m.avatar && <img src={m.avatar} alt="" width={24} height={24} style={{ borderRadius: 4 }} />}
                      <span>{m.name && <strong style={{ display: "block" }}>{m.name}</strong>}{m.email}</span>
                    </span>
                  </td>
                  <td style={{ textTransform: "capitalize" }}>
                    {m.role === "owner" || roles.length === 0 ? (m.custom_role_name || m.role.replace("_", " ")) : (
                      <select className="input" aria-label={`Role of ${m.email}`} value={m.custom_role_id ?? ""} onChange={async (e) => { try { await projectsApi.setMemberRole(projectId, m.id, e.target.value || null); toast("Role updated", "success"); load(); } catch (err) { toast(err instanceof Error ? err.message : "Could not change the role", "error"); } }}>
                        <option value="">{m.role.replace("_", " ")} (built in)</option>
                        {roles.map((r) => <option key={r.id} value={r.id}>{r.name}</option>)}
                      </select>
                    )}
                  </td>
                  <td className="muted" title="GitHub emails the person an invitation to accept; we cannot see whether they did.">
                    {m.github_username ? `${m.github_username} · ${m.github_state === "failed" ? "GitHub failed" : m.github_state === "added" ? "has access" : "invited"}` : "—"}
                  </td>
                  <td className="muted">{timeAgo(m.created_at)}</td>
                  <td>
                    {m.role !== "owner" && (
                      <button className="btn btn-secondary btn-sm" onClick={() => removeMember(m)} aria-label={`Remove ${m.email}`}>Remove</button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>

        <div className="card">
          <table>
            <thead>
              <tr>
                <th>Pending invitation</th>
                <th>Role</th>
                <th>Expires</th>
              </tr>
            </thead>
            <tbody>
              {!invitations ? (
                <tr><td colSpan={3}><Skeleton height={32} /></td></tr>
              ) : invitations.length === 0 ? (
                <tr><td colSpan={3} className="muted">No pending invitations.</td></tr>
              ) : invitations.map((i) => (
                <tr key={i.id}>
                  <td>{i.email}</td>
                  <td style={{ textTransform: "capitalize" }}>{i.role.replace("_", " ")}</td>
                  <td className="muted">{new Date(i.expires_at).toLocaleDateString()}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}

function AddDevelopmentEnvironmentForm({
  sourceBranches,
  onAdd,
  onCancel,
}: {
  sourceBranches: string[];
  onAdd: (payload: { branch: string; source_branch: string }) => Promise<void>;
  onCancel: () => void;
}) {
  const [sourceBranch, setSourceBranch] = useState(sourceBranches[0] ?? "main");
  const [featureName, setFeatureName] = useState("");
  const [submitting, setSubmitting] = useState(false);

  const branch = featureName.includes("/") ? featureName.trim() : `feature/${featureName.trim()}`;

  return (
    <form
      onSubmit={async (e) => {
        e.preventDefault();
        if (submitting || !featureName.trim()) return;
        setSubmitting(true);
        try {
          await onAdd({ branch, source_branch: sourceBranch });
        } finally {
          setSubmitting(false);
        }
      }}
      onKeyDown={(e) => {
        if (e.key === "Escape") onCancel();
      }}
      className="dev-env-form"
    >
      <select className="input" value={sourceBranch} onChange={(e) => setSourceBranch(e.target.value)} title="Create from branch">
        {sourceBranches.map((source) => (
          <option key={source} value={source}>
            from {source}
          </option>
        ))}
      </select>
      <input
        className="input"
        placeholder="feature/new-payment-flow"
        value={featureName}
        onChange={(e) => setFeatureName(e.target.value)}
        autoFocus
        title="Always created as a real GitHub branch"
      />
      <div className="dev-env-form-actions">
        <button type="submit" className="btn btn-sm" disabled={submitting}>
          <Plus size={12} className={submitting ? "spin" : ""} />
          {submitting ? "Creating…" : "Create"}
        </button>
        <button type="button" className="btn-ghost btn-sm" onClick={onCancel} disabled={submitting}>
          Cancel
        </button>
      </div>
    </form>
  );
}

function AddStagingEnvironmentForm({
  onAdd,
  onCancel,
}: {
  onAdd: (payload: { branch: string }) => Promise<void>;
  onCancel: () => void;
}) {
  const [name, setName] = useState("");
  const [submitting, setSubmitting] = useState(false);

  return (
    <form
      onSubmit={async (e) => {
        e.preventDefault();
        if (submitting || !name.trim()) return;
        setSubmitting(true);
        try {
          await onAdd({ branch: name.trim() });
        } finally {
          setSubmitting(false);
        }
      }}
      onKeyDown={(e) => {
        if (e.key === "Escape") onCancel();
      }}
      className="dev-env-form"
    >
      <input
        className="input"
        placeholder="qa-staging, release-candidate…"
        value={name}
        onChange={(e) => setName(e.target.value)}
        autoFocus
        title="Any name — not required to be called 'staging'"
      />
      <div className="dev-env-form-actions">
        <button type="submit" className="btn btn-sm" disabled={submitting}>
          <Plus size={12} className={submitting ? "spin" : ""} />
          {submitting ? "Creating…" : "Create"}
        </button>
        <button type="button" className="btn-ghost btn-sm" onClick={onCancel} disabled={submitting}>
          Cancel
        </button>
      </div>
    </form>
  );
}

function formatPrice(cents: number, currency = "USD") {
  return new Intl.NumberFormat(undefined, { style: "currency", currency, maximumFractionDigits: 0 }).format(cents / 100);
}

function AddOnStepper({
  label,
  value,
  max,
  unitPriceCents,
  currency,
  unit,
  onChange,
}: {
  label: string;
  value: number;
  max: number;
  unitPriceCents: number;
  currency: string;
  unit: string;
  onChange: (next: number) => void;
}) {
  if (max === 0) return null;
  return (
    <div>
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "baseline", marginBottom: 6 }}>
        <span style={{ fontWeight: 600, fontSize: 13 }}>{label}</span>
        <span className="faint" style={{ fontSize: 12 }}>
          {formatPrice(unitPriceCents, currency)}/{unit}/mo · up to {max}
          {unit} on this plan
        </span>
      </div>
      <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
        <button
          type="button"
          className="btn-ghost btn-sm"
          onClick={() => onChange(Math.max(0, value - 1))}
          disabled={value <= 0}
          aria-label={`Decrease ${label}`}
        >
          −
        </button>
        <span style={{ minWidth: 64, textAlign: "center" }}>
          {value}
          {unit}
        </span>
        <button
          type="button"
          className="btn-ghost btn-sm"
          onClick={() => onChange(Math.min(max, value + 1))}
          disabled={value >= max}
          aria-label={`Increase ${label}`}
        >
          +
        </button>
        {value > 0 && (
          <span className="faint" style={{ fontSize: 12 }}>
            = {formatPrice(value * unitPriceCents, currency)}/mo
          </span>
        )}
      </div>
    </div>
  );
}

export function ProjectDetailPage() {
  const { id } = useParams<{ id: string }>();
  const toast = useToast();
  const navigate = useNavigate();
  // Back from the card payment page (the link carries ?checkout=success or cancelled).
  useEffect(() => {
    const result = new URLSearchParams(window.location.search).get("checkout");
    if (!result) return;
    toast(result === "success" ? "Payment received. It can take a moment to show up here." : "The payment was cancelled. Nothing was charged.", result === "success" ? "success" : "error");
    window.history.replaceState(null, "", window.location.pathname);
  }, []); // eslint-disable-line react-hooks/exhaustive-deps
  const [cloning, setCloning] = useState(false);
  const [cloneOpen, setCloneOpen] = useState(false);
  const [project, setProject] = useState<Project | null>(null);
  const [envs, setEnvs] = useState<Environment[] | null>(null);
  const [selectedEnvId, setSelectedEnvId] = useState<string | null>(null);
  const [tab, setTab] = useState<Tab>("overview");
  const [error, setError] = useState<string | null>(null);
  const [deploying, setDeploying] = useState(false);
  const [refreshingStaging, setRefreshingStaging] = useState(false);
  const [addingDev, setAddingDev] = useState(false);
  const [devOpen, setDevOpen] = useState(false);
  const [devQuery, setDevQuery] = useState("");
  const devMenuRef = useRef<HTMLDivElement>(null);
  useEffect(() => { setDevOpen(false); }, [selectedEnvId]);
  useEffect(() => {
    if (!devOpen) return;
    const close = (e: MouseEvent) => { if (!devMenuRef.current?.contains(e.target as Node)) setDevOpen(false); };
    const esc = (e: KeyboardEvent) => { if (e.key === "Escape") setDevOpen(false); };
    document.addEventListener("mousedown", close);
    document.addEventListener("keydown", esc);
    return () => { document.removeEventListener("mousedown", close); document.removeEventListener("keydown", esc); };
  }, [devOpen]);
  const [addingStaging, setAddingStaging] = useState(false);
  const [draggedEnvId, setDraggedEnvId] = useState<string | null>(null);
  const [dragOverGroup, setDragOverGroup] = useState<"staging" | "development" | null>(null);
  const [checkoutLoading, setCheckoutLoading] = useState(false);
  const [deleteTarget, setDeleteTarget] = useState<Environment | null>(null);
  const [deletingEnvironment, setDeletingEnvironment] = useState(false);
  const [mergeTarget, setMergeTarget] = useState<{ source: Environment; target: Environment } | null>(null);
  const [mergingBranches, setMergingBranches] = useState(false);
  const [planPickerOpen, setPlanPickerOpen] = useState(false);
  const [availablePlans, setAvailablePlans] = useState<Plan[] | null>(null);
  const [changingPlanId, setChangingPlanId] = useState<string | null>(null);
  const [planPickerError, setPlanPickerError] = useState<string | null>(null);
  const [planPickerBillingPeriod, setPlanPickerBillingPeriod] = useState<"monthly" | "annual">("monthly");
  const [addOnRam, setAddOnRam] = useState(0);
  const [addOnStorage, setAddOnStorage] = useState(0);
  const [addOnSaving, setAddOnSaving] = useState(false);
  const [addOnError, setAddOnError] = useState<string | null>(null);

  const loadEnvironments = useCallback(() => {
    if (!id) return;
    projectsApi
      .environments(id)
      .then((res) => {
        setEnvs(res.results);
        setSelectedEnvId((current) => current ?? res.results.find((e) => e.kind === "production")?.id ?? res.results[0]?.id ?? null);
      })
      .catch(() => setError("Could not load environments."));
  }, [id]);

  useEffect(() => {
    if (!id) return;
    // Without this reset, navigating from one project straight to another
    // (clicking a different project in the sidebar, not a full page
    // reload) left selectedEnvId pointing at an environment id that only
    // existed on the *previous* project -- the "current ?? ..." fallback
    // in loadEnvironments only kicks in when there's no selection at all,
    // not when the selection is simply invalid for what just loaded, so
    // nothing in the new project ever appeared selected until the user
    // clicked an environment card themselves.
    setSelectedEnvId(null);
    projectsApi.get(id).then(setProject).catch(() => setError("Could not load project."));
    loadEnvironments();
  }, [id, loadEnvironments]);

  useEffect(() => {
    if (!id) return;
    const interval = window.setInterval(loadEnvironments, 10000);
    return () => window.clearInterval(interval);
  }, [id, loadEnvironments]);

  const selectedEnv = envs?.find((e) => e.id === selectedEnvId) ?? null;

  const onRedeploy = async () => {
    if (!selectedEnv) return;
    setDeploying(true);
    try {
      await environmentsApi.deploy(selectedEnv.id);
      toast(`Deploying ${selectedEnv.kind}…`, "info");
      setTimeout(loadEnvironments, 1800);
    } catch (err) {
      toast(err instanceof ApiError ? err.message : "Could not trigger deploy.", "error");
    } finally {
      setDeploying(false);
    }
  };

  const onRefreshStaging = async () => {
    if (!selectedEnv) return;
    setRefreshingStaging(true);
    try {
      const res = await environmentsApi.refreshFromProduction(selectedEnv.id);
      toast(res.started ? res.message! : `Staging rebuilt — neutralized ${res.neutralized.length} integrations`, "success");
      loadEnvironments();
    } catch (err) {
      toast(err instanceof ApiError ? err.message : "Could not refresh staging.", "error");
    } finally {
      setRefreshingStaging(false);
    }
  };

  const onAddDevelopment = async (payload: { branch: string; source_branch: string }) => {
    if (!id) return;
    try {
      await projectsApi.createDevelopmentEnvironment(id, payload);
      toast(`Development environment for "${payload.branch}" created from ${payload.source_branch}`, "success");
      setAddingDev(false);
      loadEnvironments();
    } catch (err) {
      toast(err instanceof ApiError ? err.message : "Could not create development environment.", "error");
    }
  };

  const onCheckout = async () => {
    const subscriptionId = project?.subscription?.id;
    if (!subscriptionId) return;
    setCheckoutLoading(true);
    try {
      const res = await billing.checkout(subscriptionId);
      window.location.href = res.checkout_url;
    } catch (err) {
      toast(err instanceof ApiError ? err.message : "Checkout is not configured yet.", "error");
    } finally {
      setCheckoutLoading(false);
    }
  };

  const openPlanPicker = () => {
    if (!project) return;
    setPlanPickerOpen(true);
    setPlanPickerError(null);
    setPlanPickerBillingPeriod(project.subscription?.billing_period ?? "monthly");
    setAddOnRam(project.subscription?.extra_ram_gb ?? 0);
    setAddOnStorage(project.subscription?.extra_storage_gb ?? 0);
    setAddOnError(null);
    billing
      .listPlans(project.stack)
      .then((res) => setAvailablePlans(res.results))
      .catch(() => setPlanPickerError("Could not load plans."));
  };

  const onChangePlan = async (plan: Plan) => {
    const subscriptionId = project?.subscription?.id;
    if (!subscriptionId) return;
    setChangingPlanId(plan.id);
    setPlanPickerError(null);
    try {
      const res = await billing.changePlan(subscriptionId, plan.id, planPickerBillingPeriod);
      if (res.checkout_required && res.checkout_url) {
        // Not live-billed yet (trialing, or never paid) -- the plan only
        // actually changes once this checkout completes, not now.
        window.location.href = res.checkout_url;
        return;
      }
      toast(`Switched to the ${plan.name} plan`, "success");
      setPlanPickerOpen(false);
      if (id) projectsApi.get(id).then(setProject);
    } catch (err) {
      setPlanPickerError(err instanceof ApiError ? err.message : "Could not switch plans.");
    } finally {
      setChangingPlanId(null);
    }
  };

  const onSaveAddOns = async () => {
    const subscriptionId = project?.subscription?.id;
    if (!subscriptionId) return;
    setAddOnSaving(true);
    setAddOnError(null);
    try {
      const res = await billing.updateAddOns(subscriptionId, addOnRam, addOnStorage);
      toast(
        res.charged_cents > 0
          ? `Charged ${formatPrice(res.charged_cents, project?.subscription?.plan.currency_code)} — extra RAM/storage updated`
          : "Extra RAM/storage updated",
        "success"
      );
      if (id) projectsApi.get(id).then(setProject);
    } catch (err) {
      setAddOnError(err instanceof ApiError ? err.message : "Could not update add-ons.");
    } finally {
      setAddOnSaving(false);
    }
  };

  const onDeleteDevelopment = async (env: Environment) => {
    setDeletingEnvironment(true);
    try {
      await environmentsApi.remove(env.id);
      toast(`${env.kind === "staging" ? "Staging" : "Development"} environment "${env.branch}" removed`, "success");
      if (selectedEnvId === env.id) setSelectedEnvId(null);
      setDeleteTarget(null);
      loadEnvironments();
    } catch (err) {
      toast(err instanceof ApiError ? err.message : "Could not remove environment.", "error");
    } finally {
      setDeletingEnvironment(false);
    }
  };

  const onAddStaging = async (payload: { branch: string }) => {
    if (!id) return;
    try {
      await projectsApi.createStagingEnvironment(id, payload);
      toast(`Staging environment "${payload.branch}" created`, "success");
      setAddingStaging(false);
      loadEnvironments();
    } catch (err) {
      toast(err instanceof ApiError ? err.message : "Could not create staging environment.", "error");
    }
  };

  const onMoveEnvironment = async (env: Environment, toKind: "staging" | "development") => {
    try {
      await environmentsApi.move(env.id, toKind);
      toast(
        toKind === "staging"
          ? `"${env.branch}" promoted to staging — database refreshed from production`
          : `"${env.branch}" moved to development`,
        "success"
      );
      loadEnvironments();
    } catch (err) {
      toast(err instanceof ApiError ? err.message : "Could not move environment.", "error");
    }
  };

  const onMergeBranches = async (source: Environment, target: Environment, strategy: "merge" | "rebase" = "merge") => {
    setMergingBranches(true);
    try {
      await environmentsApi.merge(source.id, target.id, strategy);
      toast(
        strategy === "rebase"
          ? `Rebased "${source.branch}" onto "${target.branch}" and queued deploy`
          : `Merged "${source.branch}" into "${target.branch}" and queued deploy`,
        "success"
      );
      setMergeTarget(null);
      loadEnvironments();
    } catch (err) {
      toast(err instanceof ApiError ? err.message : "Could not merge branches.", "error");
    } finally {
      setMergingBranches(false);
    }
  };

  if (error) return <div className="page"><p className="error-text">{error}</p></div>;
  if (!project || !envs) {
    return (
      <div className="page">
        <Skeleton width="30%" height={28} />
        <div style={{ marginTop: 16 }}>
          <Skeleton height={200} />
        </div>
      </div>
    );
  }

  const production = envs.filter((e) => e.kind === "production");
  const staging = envs.filter((e) => e.kind === "staging");
  const development = envs.filter((e) => e.kind === "development");
  const sourceBranches = envs.map((e) => e.branch);
  const canManageBranches = project.current_user_role === "owner" || project.current_user_role === "admin";

  const IN_PROGRESS_DEPLOYMENT_STATUSES: DeploymentStatus[] = ["queued", "building", "testing", "deploying"];

  const renderEnvItem = (env: Environment) => {
    const domain = primaryDomain(env);
    const movable = env.kind === "development" || env.kind === "staging";
    const isDeployInProgress = !!env.latest_commit && IN_PROGRESS_DEPLOYMENT_STATUSES.includes(env.latest_commit.status);
    return (
      <div
        key={env.id}
        className={`env-tree-item ${selectedEnvId === env.id ? "selected" : ""} ${draggedEnvId === env.id ? "dragging" : ""}`}
        onClick={() => setSelectedEnvId(env.id)}
        draggable={movable}
        onDragStart={(e) => {
          if (!movable) return;
          setDraggedEnvId(env.id);
          e.dataTransfer.effectAllowed = "move";
          e.dataTransfer.setData("text/plain", env.id);
        }}
        onDragEnd={() => setDraggedEnvId(null)}
        onDragOver={(e) => {
          if (!draggedEnvId || draggedEnvId === env.id) return;
          const dragged = envs?.find((en) => en.id === draggedEnvId);
          if (!dragged || !canManageBranches) return;
          e.preventDefault();
          e.dataTransfer.dropEffect = "copy";
        }}
        onDrop={(e) => {
          if (!draggedEnvId || draggedEnvId === env.id) return;
          const dragged = envs?.find((en) => en.id === draggedEnvId);
          if (!dragged || !canManageBranches) return;
          e.preventDefault();
          e.stopPropagation();
          setDragOverGroup(null);
          setMergeTarget({ source: dragged, target: env });
        }}
        style={{ position: "relative", cursor: movable ? "grab" : undefined }}
      >
        <div className="env-tree-item-main" style={{ justifyContent: "space-between" }}>
          <span style={{ display: "flex", alignItems: "center", gap: 8, overflow: "hidden", textOverflow: "ellipsis" }}>
            <span className={`env-status-dot ${env.status}`} />
            {env.branch}
            {isDeployInProgress && env.latest_commit && (
              <StatusPill status={env.latest_commit.status} label={`${env.latest_commit.status}…`} />
            )}
          </span>
          {canManageBranches && (env.kind === "development" || env.kind === "staging") && (
            <button
              className="btn-ghost btn-sm"
              style={{ padding: 2 }}
              onClick={(e) => {
                e.stopPropagation();
                setDeleteTarget(env);
              }}
              title={`Remove ${env.kind} environment`}
            >
              <Trash2 size={12} />
            </button>
          )}
        </div>
        {env.latest_commit?.sha && (
          <div className="env-tree-item-sub branch-commit-line">
            {env.latest_commit.url ? (
              <a href={env.latest_commit.url} target="_blank" rel="noreferrer" onClick={(e) => e.stopPropagation()}>
                {env.latest_commit.sha.slice(0, 7)}
              </a>
            ) : (
              <span>{env.latest_commit.sha.slice(0, 7)}</span>
            )}
            {env.latest_commit.message && <span>{env.latest_commit.message}</span>}
          </div>
        )}
        {domain && <div className="env-tree-item-sub">{domain.hostname.split(".")[0]}</div>}
      </div>
    );
  };

  return (
    <div className="page" style={{ maxWidth: 1080 }}>
      <Breadcrumbs items={[{ label: "Projects", to: "/dashboard" }, { label: project.name }]} />
      {project.subscription && ["grace", "suspended", "expired"].includes(project.subscription.status) && (
        <div
          className="card card-pad"
          style={{
            display: "flex", alignItems: "center", justifyContent: "space-between", gap: 12,
            marginBottom: 16, borderColor: "var(--danger)", background: "var(--danger-bg, rgba(220,38,38,0.06))",
          }}
        >
          <div style={{ display: "flex", alignItems: "flex-start", gap: 10 }}>
            <AlertTriangle size={18} style={{ color: "var(--danger)", flexShrink: 0, marginTop: 2 }} />
            <div>
              <strong>
                {project.subscription.status === "suspended"
                  ? "This project is suspended"
                  : project.subscription.status === "expired"
                  ? "This project's trial has expired"
                  : "Payment still hasn't gone through"}
              </strong>
              <p className="muted" style={{ margin: "2px 0 0" }}>
                {project.subscription.status === "suspended"
                  ? "Production and staging are stopped after repeated failed payments. Your data and backups are untouched — pay now to bring it back online."
                  : project.subscription.status === "expired"
                  ? "Environments have been stopped. Add a payment method to restore this project."
                  : "We couldn't charge your card. Update your payment method before this project is suspended."}
              </p>
            </div>
          </div>
          <button className="btn btn-sm" onClick={onCheckout} disabled={checkoutLoading} style={{ flexShrink: 0 }}>
            {checkoutLoading ? "Opening checkout…" : "Pay now"}
          </button>
        </div>
      )}
      <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 12, marginBottom: 4, flexWrap: "wrap" }}>
        <div style={{ display: "flex", alignItems: "center", gap: 12 }}>
          <div style={{ height: 36, width: 36, borderRadius: 9, background: "var(--surface-sunken)", display: "flex", alignItems: "center", justifyContent: "center" }}>
            <StackIcon stack={project.stack} size={18} />
          </div>
          <h1>{project.name}</h1>
          {project.subscription && <StatusPill status={project.subscription.status} />}
        </div>
        <div style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}>
          {project.github_repo_url && (
            <a className="btn btn-secondary btn-sm" href={project.github_repo_url} target="_blank" rel="noreferrer">
              <GitBranch size={14} />
              GitHub
            </a>
          )}
          {project.subscription && (project.current_user_role === "owner" || project.current_user_role === "admin") && (
            <button
              className="btn btn-secondary btn-sm"
              disabled={cloning}
              title="New project with the same repo, stack and settings. Data and secrets are not copied."
              onClick={() => setCloneOpen(true)}
            >
              Clone
            </button>
          )}
          {project.subscription && (project.current_user_role === "owner" || project.current_user_role === "admin") && (
            <button className="btn btn-secondary btn-sm" onClick={openPlanPicker}>
              Change plan
            </button>
          )}
          {project.subscription && ["trialing", "past_due", "grace", "suspended"].includes(project.subscription.status) && (
            <button className="btn btn-secondary btn-sm" onClick={onCheckout} disabled={checkoutLoading}>
              {checkoutLoading ? "Opening checkout…" : "Pay / upgrade"}
            </button>
          )}
        </div>
      </div>
      <p className="muted" style={{ marginBottom: 24, marginLeft: 48 }}>
        {stackLabel(project.stack)}
        {project.stack_version ? ` ${project.stack_version}` : ""}
        {project.subscription?.status === "trialing" && project.subscription.trial_ends_at && (
          <> · trial ends {new Date(project.subscription.trial_ends_at).toLocaleDateString()}</>
        )}
      </p>

      <div className="env-bar-wrap">
          <div className="env-tree env-bar">
            {production.length > 0 && (
              <>
                <div className="env-tree-group">Production</div>
                {production.map(renderEnvItem)}
              </>
            )}
            <div
              className={`env-tree-drop-zone stg-zone ${dragOverGroup === "staging" ? "drag-over" : ""}`}
              onDragOver={(e) => {
                if (!draggedEnvId) return;
                const dragged = envs.find((en) => en.id === draggedEnvId);
                if (dragged?.kind !== "development") return;
                e.preventDefault();
                setDragOverGroup("staging");
              }}
              onDragLeave={() => setDragOverGroup((g) => (g === "staging" ? null : g))}
              onDrop={(e) => {
                e.preventDefault();
                setDragOverGroup(null);
                const dragged = envs.find((en) => en.id === draggedEnvId);
                if (dragged && dragged.kind === "development") onMoveEnvironment(dragged, "staging");
              }}
            >
              <div className="env-tree-group" style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                <span>
                  Staging
                  {project.subscription && (
                    <span className="faint" style={{ textTransform: "none", fontWeight: 500, marginLeft: 6 }}>
                      {staging.length} / {project.subscription.plan.included_staging_count + 3} used
                    </span>
                  )}
                </span>
                {!addingStaging && (
                  <button className="btn-ghost btn-sm" style={{ padding: 2 }} onClick={() => setAddingStaging(true)} title="Add staging environment">
                    <Plus size={12} />
                  </button>
                )}
              </div>
              {staging.map(renderEnvItem)}
              {addingStaging && (
                <>
                  {createPortal(<div className="pop-scrim" onMouseDown={() => setAddingStaging(false)} aria-hidden="true" />, document.body)}
                  <div className="dev-pop add-pop" role="dialog" aria-label="Add a staging environment">
                    <div className="pop-title"><strong>Add a staging environment</strong><span>A copy of production data with emails and scheduled jobs switched off.</span></div>
                    <div style={{ padding: 12 }}>
                      <AddStagingEnvironmentForm onAdd={onAddStaging} onCancel={() => setAddingStaging(false)} />
                    </div>
                  </div>
                </>
              )}
              {staging.length === 0 && !addingStaging && (
                <div className="env-tree-item-sub" style={{ padding: "6px 8px 10px" }}>
                  {dragOverGroup === "staging" ? "Drop to promote to staging" : "No staging environments"}
                </div>
              )}
            </div>
            <div
              className={`env-tree-drop-zone dev-zone ${dragOverGroup === "development" ? "drag-over" : ""}`}
              onDragOver={(e) => {
                if (!draggedEnvId) return;
                const dragged = envs.find((en) => en.id === draggedEnvId);
                if (dragged?.kind !== "staging") return;
                e.preventDefault();
                setDragOverGroup("development");
              }}
              onDragLeave={() => setDragOverGroup((g) => (g === "development" ? null : g))}
              onDrop={(e) => {
                e.preventDefault();
                setDragOverGroup(null);
                const dragged = envs.find((en) => en.id === draggedEnvId);
                if (dragged && dragged.kind === "staging") onMoveEnvironment(dragged, "development");
              }}
            >
              <div className="dev-menu" ref={devMenuRef}>
                <button type="button" className={`dev-menu-btn${selectedEnv?.kind === "development" ? " selected" : ""}`} aria-expanded={devOpen} aria-haspopup="listbox" onClick={() => setDevOpen((v) => !v)}>
                  <span className="env-tree-group" style={{ margin: 0 }}>Development</span>
                  <span className="dev-count">{development.length}</span>
                  {selectedEnv?.kind === "development" && <strong className="dev-current">{selectedEnv.branch}</strong>}
                  <ChevronDown size={14} />
                </button>
                {devOpen && (
                  <>
                  {createPortal(<div className="pop-scrim" onMouseDown={() => setDevOpen(false)} aria-hidden="true" />, document.body)}
                  <div className="dev-pop" role="dialog" aria-label="Development branches">
                    <div className="dev-pop-head">
                      <input className="input" autoFocus placeholder={`Search ${development.length} branch${development.length === 1 ? "" : "es"}…`} aria-label="Search development branches" value={devQuery} onChange={(e) => setDevQuery(e.target.value)} />
                      {!addingDev && (
                        <button type="button" className="btn btn-sm" onClick={() => setAddingDev(true)} title="Add development environment"><Plus size={13} /> New</button>
                      )}
                    </div>
                    {addingDev && <AddDevelopmentEnvironmentForm sourceBranches={sourceBranches} onAdd={onAddDevelopment} onCancel={() => setAddingDev(false)} />}
                    <div className="dev-pop-list">
                      {development.filter((d) => d.branch.toLowerCase().includes(devQuery.trim().toLowerCase())).map(renderEnvItem)}
                    </div>
                    {development.length === 0 && !addingDev && (
                      <div className="env-tree-item-sub" style={{ padding: "10px 12px" }}>
                        {dragOverGroup === "development" ? "Drop to move to development" : "No development branches yet"}
                      </div>
                    )}
                    {development.length > 0 && development.filter((d) => d.branch.toLowerCase().includes(devQuery.trim().toLowerCase())).length === 0 && (
                      <div className="env-tree-item-sub" style={{ padding: "10px 12px" }}>No branch matches "{devQuery}".</div>
                    )}
                  </div>
                  </>
                )}
              </div>
            </div>
          </div>
        {selectedEnv && (
          <div className="env-detail" aria-label={`Details of ${selectedEnv.branch}`}>
            <div className="env-detail-title">
              <span className={`env-kind kind-${selectedEnv.kind}`}>{selectedEnv.kind}</span>
              <strong>{selectedEnv.branch}</strong>
              <StatusPill status={selectedEnv.status} />
            </div>
            <dl className="env-detail-grid">
              <div>
                <dt>Address</dt>
                <dd>
                  {primaryDomain(selectedEnv) ? (
                    <a href={`https://${primaryDomain(selectedEnv)!.hostname}`} target="_blank" rel="noreferrer">{primaryDomain(selectedEnv)!.hostname}</a>
                  ) : "No address yet"}
                  {selectedEnv.domains.length > 1 && <span className="faint"> +{selectedEnv.domains.length - 1} more</span>}
                </dd>
              </div>
              <div>
                <dt>Last deploy</dt>
                <dd>
                  {selectedEnv.latest_commit ? (
                    <>
                      <StatusPill status={selectedEnv.latest_commit.status} />{" "}
                      <span title={selectedEnv.latest_commit.message}>{(selectedEnv.latest_commit.message || "Manual deploy").slice(0, 60)}</span>
                      <div className="faint">{selectedEnv.latest_commit.sha.slice(0, 7)} · {selectedEnv.latest_commit.author || "manual"} · {timeAgo(selectedEnv.latest_commit.created_at)}</div>
                    </>
                  ) : "Never deployed"}
                </dd>
              </div>
              <div><dt>Region</dt><dd>{selectedEnv.region ?? "—"}</dd></div>
              <div><dt>Created</dt><dd>{timeAgo(selectedEnv.created_at)}</dd></div>
              <div>
                <dt>Secure address</dt>
                <dd style={{ textTransform: "capitalize" }}>{primaryDomain(selectedEnv)?.ssl_status ?? "—"}</dd>
              </div>
            </dl>
          </div>
        )}
      </div>
      <div className="project-layout">
        <div className="project-side">
          {selectedEnv && (
            <nav className="tab-menu" aria-label="Project sections">
              {([
                ["Run", [["overview", Rocket, "Overview"], ["deployments", History, "Deployments"], ["logs", FileText, "Logs"], ["monitor", Activity, "Monitor"]]],
                ["Data", [["backups", Archive, "Backups"], ["domains", Globe, "Domains"]]],
                ["Control", [["shell", Terminal, "Shell"], ["settings", Settings, "Settings"], ["team", Users, "Team"], ["features", ListChecks, "Features"]]],
              ] as const).map(([group, items]) => (
                <div key={group} className="tab-menu-group">
                  <div className="tab-menu-label">{group}</div>
                  {items.map(([key, Icon, label]) => (
                    <button key={key} type="button" className={`tab-menu-item${tab === key ? " active" : ""}`} aria-current={tab === key ? "page" : undefined} onClick={() => setTab(key as Tab)}>
                      <Icon size={15} /> {label}
                    </button>
                  ))}
                </div>
              ))}
            </nav>
          )}
        </div>

        <div className="project-main">
          {selectedEnv ? (
            <>
              <div className="tabs">
                <div className={`tab ${tab === "overview" ? "active" : ""}`} onClick={() => setTab("overview")}>
                  <Rocket size={14} /> Overview
                </div>
                <div className={`tab ${tab === "monitor" ? "active" : ""}`} onClick={() => setTab("monitor")}>
                  <Activity size={14} /> Monitor
                </div>
                <div className={`tab ${tab === "deployments" ? "active" : ""}`} onClick={() => setTab("deployments")}>
                  <History size={14} /> Deployments
                </div>
                <div className={`tab ${tab === "logs" ? "active" : ""}`} onClick={() => setTab("logs")}>
                  <FileText size={14} /> Logs
                </div>
                <div className={`tab ${tab === "shell" ? "active" : ""}`} onClick={() => setTab("shell")}>
                  <Terminal size={14} /> Shell
                </div>
                <div className={`tab ${tab === "backups" ? "active" : ""}`} onClick={() => setTab("backups")}>
                  <Archive size={14} /> Backups
                </div>
                <div className={`tab ${tab === "domains" ? "active" : ""}`} onClick={() => setTab("domains")}>
                  <Globe size={14} /> Domains
                </div>
                <div className={`tab ${tab === "settings" ? "active" : ""}`} onClick={() => setTab("settings")}>
                  <Settings size={14} /> Settings
                </div>
                <div className={`tab ${tab === "team" ? "active" : ""}`} onClick={() => setTab("team")}>
                  <Users size={14} /> Team
                </div>
                <div className={`tab ${tab === "features" ? "active" : ""}`} onClick={() => setTab("features")}>
                  <ListChecks size={14} /> Features
                </div>
              </div>

              {tab === "overview" && (
                <OverviewTab
                  env={selectedEnv}
                  onRedeploy={onRedeploy}
                  deploying={deploying}
                  onRefreshStaging={onRefreshStaging}
                  refreshingStaging={refreshingStaging}
                  onChanged={loadEnvironments}
                  onGo={setTab}
                />
              )}
              {tab === "monitor" && (
                <>
                  <MonitorTab environmentId={selectedEnv.id} status={selectedEnv.status} />
                  <UptimeCard environmentId={selectedEnv.id} />
                </>
              )}
              {tab === "deployments" && <DeploymentsTab environmentId={selectedEnv.id} />}
              {tab === "logs" && <LogsTab environmentId={selectedEnv.id} />}
              {tab === "shell" && <ShellTab environmentId={selectedEnv.id} />}
              {tab === "backups" && (
                <BackupsTab
                  projectId={project.id}
                  environmentId={selectedEnv.id}
                  isProduction={selectedEnv.kind === "production"}
                  canManageBackups={project.current_user_role === "owner" || project.current_user_role === "admin"}
                  stagingEnvironments={staging}
                  productionEnvironments={production}
                  allEnvironments={envs}
                  onRestored={loadEnvironments}
                />
              )}
              {tab === "domains" && <DomainsTab environmentId={selectedEnv.id} project={project} env={selectedEnv} onChanged={loadEnvironments} />}
              {tab === "settings" && (
                <>
                  <ProjectSettingsTab project={project} env={selectedEnv} />
                  <DangerZone project={project} />
                </>
              )}
              {tab === "team" && <TeamTab projectId={project.id} />}
              {tab === "features" && <FeaturesTab projectId={project.id} />}
            </>
          ) : (
            <EmptyState icon={Clock} title="No environments" description="This project has no environments yet." />
          )}
        </div>
      </div>
      <CloneDialog
        open={cloneOpen}
        defaultName={`${project.name} copy`}
        busy={cloning}
        onCancel={() => setCloneOpen(false)}
        onSubmit={async (name) => {
          setCloning(true);
          try {
            const copy = await projectsApi.clone(project.id, name);
            toast("Project cloned. It starts with its own trial.", "success");
            setCloneOpen(false);
            navigate(`/projects/${copy.id}`);
          } catch (err) {
            toast(err instanceof ApiError ? err.message : "Could not clone the project.", "error");
          } finally {
            setCloning(false);
          }
        }}
      />
      <ConfirmDialog
        open={Boolean(deleteTarget)}
        title={`Delete ${deleteTarget?.kind ?? ""} branch?`}
        description={
          deleteTarget
            ? `This deletes the ${deleteTarget.kind} environment for "${deleteTarget.branch}" and also removes the matching GitHub branch when the project is connected to GitHub. This action is limited to project owners/admins and will be audit-logged.`
            : ""
        }
        confirmLabel="Delete branch"
        tone="danger"
        busy={deletingEnvironment}
        onCancel={() => {
          if (!deletingEnvironment) setDeleteTarget(null);
        }}
        onConfirm={() => {
          if (deleteTarget) onDeleteDevelopment(deleteTarget);
        }}
      />
      <ConfirmDialog
        open={Boolean(mergeTarget)}
        title="Merge or rebase branches on GitHub?"
        description={
          mergeTarget
            ? `"Merge" creates a merge commit combining "${mergeTarget.source.branch}" into "${mergeTarget.target.branch}". "Rebase" replays ${mergeTarget.source.branch}'s commits onto ${mergeTarget.target.branch} for a linear history instead. Either way, a deploy is queued for the target environment and neither branch moves between sections.`
            : ""
        }
        confirmLabel="Merge branches"
        secondaryLabel="Rebase branches"
        busy={mergingBranches}
        onCancel={() => {
          if (!mergingBranches) setMergeTarget(null);
        }}
        onConfirm={() => {
          if (mergeTarget) onMergeBranches(mergeTarget.source, mergeTarget.target, "merge");
        }}
        onSecondary={() => {
          if (mergeTarget) onMergeBranches(mergeTarget.source, mergeTarget.target, "rebase");
        }}
      />
      {planPickerOpen && (
        <div className="modal-backdrop" role="presentation" onMouseDown={() => setPlanPickerOpen(false)}>
          <div className="confirm-dialog" role="dialog" aria-modal="true" onMouseDown={(e) => e.stopPropagation()} style={{ maxWidth: 480 }}>
            <button className="modal-close" type="button" onClick={() => setPlanPickerOpen(false)} title="Close">
              <X size={15} />
            </button>
            <h2 style={{ marginBottom: 10 }}>Change plan</h2>
            <p className="muted" style={{ marginBottom: 14 }}>
              {["active", "past_due", "grace", "suspended"].includes(project.subscription?.status ?? "")
                ? "Switching applies immediately — you're already billed through Stripe, so the price difference is prorated on your next invoice."
                : "This subscription hasn't been paid for yet, so switching takes you to checkout — the new plan only takes effect once that payment completes."}
            </p>
            {planPickerError && <p className="error-text" style={{ marginBottom: 10 }}>{planPickerError}</p>}
            <div className="segmented" style={{ marginBottom: 14 }}>
              <button
                type="button"
                className={`segmented-option ${planPickerBillingPeriod === "monthly" ? "active" : ""}`}
                onClick={() => setPlanPickerBillingPeriod("monthly")}
              >
                Monthly
              </button>
              <button
                type="button"
                className={`segmented-option ${planPickerBillingPeriod === "annual" ? "active" : ""}`}
                onClick={() => setPlanPickerBillingPeriod("annual")}
              >
                Annual
              </button>
            </div>
            {!availablePlans ? (
              <Skeleton height={140} />
            ) : (
              <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
                {availablePlans.map((plan) => {
                  const current =
                    project.subscription?.plan.id === plan.id && project.subscription?.billing_period === planPickerBillingPeriod;
                  const needsPayment = !["active", "past_due", "grace", "suspended"].includes(project.subscription?.status ?? "");
                  const priceCents = planPickerBillingPeriod === "monthly" ? plan.price_monthly_cents : plan.price_annual_cents;
                  return (
                    <div
                      key={plan.id}
                      className="card card-pad"
                      style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}
                    >
                      <div>
                        <strong>{plan.name}</strong>
                        <div className="faint">
                          {plan.production_cpu} vCPU · {(plan.production_ram_mb / 1024).toFixed(1)}GB RAM ·{" "}
                          {plan.included_staging_count} staging included
                        </div>
                        <div style={{ marginTop: 2 }}>
                          {formatPrice(priceCents, plan.currency_code)}
                          <span className="faint">/{planPickerBillingPeriod === "monthly" ? "mo" : "yr"}</span>
                        </div>
                      </div>
                      {current ? (
                        <span className="faint">Current plan</span>
                      ) : (
                        <button className="btn btn-sm" onClick={() => onChangePlan(plan)} disabled={changingPlanId === plan.id}>
                          {changingPlanId === plan.id ? "Working…" : needsPayment ? "Pay & switch" : "Switch"}
                        </button>
                      )}
                    </div>
                  );
                })}
              </div>
            )}
            {project.subscription && ["active", "past_due", "grace", "suspended"].includes(project.subscription.status) && (
              <div style={{ marginTop: 20, paddingTop: 16, borderTop: "1px solid var(--border)" }}>
                <h3 style={{ fontSize: 15, marginBottom: 4 }}>Extra RAM &amp; storage on your current plan</h3>
                <p className="muted" style={{ marginBottom: 12, fontSize: 13 }}>
                  An increase is charged right now, not on your next invoice. A decrease is free and immediate — either way the
                  container updates immediately.
                </p>
                {addOnError && <p className="error-text" style={{ marginBottom: 10 }}>{addOnError}</p>}
                {(() => {
                  const plan = project.subscription.plan;
                  return (
                    <div style={{ display: "flex", flexDirection: "column", gap: 14 }}>
                      <AddOnStepper
                        label="Extra RAM"
                        value={addOnRam}
                        max={plan.max_extra_ram_gb}
                        unitPriceCents={plan.extra_ram_gb_monthly_cents}
                        currency={plan.currency_code}
                        unit="GB"
                        onChange={setAddOnRam}
                      />
                      <AddOnStepper
                        label="Extra storage"
                        value={addOnStorage}
                        max={plan.max_extra_storage_gb}
                        unitPriceCents={plan.extra_storage_gb_monthly_cents}
                        currency={plan.currency_code}
                        unit="GB"
                        onChange={setAddOnStorage}
                      />
                      {plan.max_extra_ram_gb === 0 && plan.max_extra_storage_gb === 0 && (
                        <p className="faint" style={{ fontSize: 13 }}>
                          '{plan.name}' doesn't offer extra RAM or storage — switch to a plan above that does to add either.
                        </p>
                      )}
                      <button
                        className="btn btn-sm"
                        style={{ alignSelf: "flex-start" }}
                        onClick={onSaveAddOns}
                        disabled={
                          addOnSaving ||
                          (addOnRam === (project.subscription.extra_ram_gb ?? 0) && addOnStorage === (project.subscription.extra_storage_gb ?? 0))
                        }
                      >
                        {addOnSaving ? "Saving…" : "Save add-ons"}
                      </button>
                    </div>
                  );
                })()}
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
