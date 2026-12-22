import { Activity, AlertTriangle, CheckCircle2, ExternalLink, Info, Search } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { operator, type OpsCheck } from "../api/endpoints";
import { CountUp } from "../components/Motion";
import { Note } from "../components/Guide";
import { useBranding } from "../context/BrandingContext";

type Tab = "overview" | "users" | "projects" | "billing" | "servers" | "audit" | "setup";
const TABS: [Tab, string][] = [["overview", "Overview"], ["users", "Users"], ["projects", "Projects"], ["billing", "Billing"], ["servers", "Servers"], ["audit", "Audit log"], ["setup", "System setup"]];

const money = (cents: number, cur = "USD") => new Intl.NumberFormat(undefined, { style: "currency", currency: cur, maximumFractionDigits: 0 }).format((cents || 0) / 100);
const ago = (iso?: string | null) => {
  if (!iso) return "never";
  const s = Math.max(1, Math.round((Date.now() - new Date(iso).getTime()) / 1000));
  if (s < 3600) return `${Math.max(1, Math.round(s / 60))} min ago`;
  if (s < 86400) return `${Math.round(s / 3600)} h ago`;
  return `${Math.round(s / 86400)} d ago`;
};
// The admin panel lives on the API's own address.
const adminUrl = (path = "/admin/") => `${((import.meta.env.VITE_API_URL as string) || "").replace(/\/api\/?$/, "")}${path}`;

function Kpi({ label, value, sub, tone }: { label: string; value: React.ReactNode; sub?: string; tone?: "warn" }) {
  return (
    <div className={`card ops-kpi${tone === "warn" ? " warn" : ""}`}>
      <div className="stat-tile-label">{label}</div>
      <div className="ops-kpi-value">{value}</div>
      {sub && <div className="faint">{sub}</div>}
    </div>
  );
}

function Overview() {
  const [d, setD] = useState<Awaited<ReturnType<typeof operator.overview>> | null>(null);
  const [showOk, setShowOk] = useState(false);
  const brand = useBranding();
  useEffect(() => { operator.overview().then(setD).catch(() => setD(null)); }, []);
  if (!d) return <p className="muted">Loading…</p>;
  const n = d.numbers;
  const cur = brand.currency_code || "USD";
  const problems = d.health.filter((c) => c.severity !== "ok");
  const ok = d.health.filter((c) => c.severity === "ok");
  return (
    <>
      <div className="ops-grid">
        <Kpi label="Users" value={<CountUp value={n.users.total} />} sub={`${n.users.new_week} new this week · ${n.users.staff} staff`} />
        <Kpi label="Projects" value={<CountUp value={n.projects.total} />} sub={`${n.projects.workspaces} workspaces`} />
        <Kpi label="Running apps" value={`${n.running.running}/${n.running.total}`} sub={n.running.failed ? `${n.running.failed} failed` : "no failures"} tone={n.running.failed ? "warn" : undefined} />
        <Kpi label="Monthly recurring" value={money(n.mrr_cents, cur)} sub={`${n.paid} paid · ${n.trialing} on trial`} />
        <Kpi label="Servers" value={`${n.servers.online}/${n.servers.total}`} sub={`${n.servers.containers} apps running`} />
        <Kpi label="Payment failed" value={n.payment_failed} sub="in the grace period" tone={n.payment_failed ? "warn" : undefined} />
        <Kpi label="Receipts to approve" value={n.receipts_to_approve} sub="bank transfers waiting" tone={n.receipts_to_approve ? "warn" : undefined} />
        <Kpi label="Deleted (30 days)" value={n.deleted_30d} sub="recorded in the audit log" />
      </div>
      <div className="card card-pad" style={{ marginTop: 18 }}>
        <h2 style={{ marginTop: 0 }}><Activity size={16} /> System health <span className="faint" style={{ fontSize: "0.8rem", fontFamily: "inherit" }}>{d.needs_attention ? `${d.needs_attention} thing${d.needs_attention === 1 ? "" : "s"} to look at` : "all good"}</span></h2>
        {problems.length === 0 && <p className="muted">Everything checked looks fine.</p>}
        <ul className="health-list">
          {problems.map((c: OpsCheck) => (
            <li key={c.title} className={`sev-${c.severity}`}>
              {c.severity === "fix" ? <AlertTriangle size={16} /> : <Info size={16} />}
              <div>
                <strong>{c.title}</strong>
                {c.detail && <div className="muted">{c.detail}</div>}
                {c.fix && <div>{c.fix}</div>}
                {c.url && <a href={adminUrl(c.url)} target="_blank" rel="noreferrer">Open in the admin panel <ExternalLink size={12} /></a>}
              </div>
            </li>
          ))}
        </ul>
        <button type="button" className="btn btn-ghost btn-sm" onClick={() => setShowOk((v) => !v)}>{showOk ? "Hide" : "Show"} {ok.length} passing checks</button>
        {showOk && <ul className="health-ok">{ok.map((c) => <li key={c.title}><CheckCircle2 size={14} /> {c.title}</li>)}</ul>}
      </div>
    </>
  );
}

function Table({ head, rows }: { head: string[]; rows: React.ReactNode[][] }) {
  return (
    <div className="card dash-table-wrap">
      <table className="dash-table">
        <thead><tr>{head.map((h) => <th key={h}>{h}</th>)}</tr></thead>
        <tbody>{rows.length === 0 ? <tr><td colSpan={head.length} className="muted">Nothing here.</td></tr> : rows.map((r, i) => <tr key={i}>{r.map((c, j) => <td key={j}>{c}</td>)}</tr>)}</tbody>
      </table>
    </div>
  );
}

function useList<T>(load: () => Promise<{ results: T[] }>, deps: unknown[]) {
  const [rows, setRows] = useState<T[] | null>(null);
  useEffect(() => { setRows(null); load().then((r) => setRows(r.results)).catch(() => setRows([])); }, deps); // eslint-disable-line react-hooks/exhaustive-deps
  return rows;
}

function SearchBox({ value, onChange, placeholder }: { value: string; onChange: (v: string) => void; placeholder: string }) {
  return (
    <div style={{ position: "relative", maxWidth: 340, marginBottom: 14 }}>
      <Search size={15} style={{ position: "absolute", left: 11, top: 11, color: "var(--text-faint)" }} />
      <input className="input" style={{ paddingLeft: 32 }} placeholder={placeholder} aria-label={placeholder} value={value} onChange={(e) => onChange(e.target.value)} />
    </div>
  );
}

function Users() {
  const [q, setQ] = useState("");
  const rows = useList(() => operator.users(q), [q]);
  return (
    <>
      <SearchBox value={q} onChange={setQ} placeholder="Search by email…" />
      <Table head={["User", "Workspace", "Projects", "Joined", "Last sign-in", ""]} rows={(rows ?? []).map((u) => [
        <><strong>{u.email}</strong>{u.is_staff && <span className="pill pill-info" style={{ marginLeft: 8 }}>staff</span>}{!u.is_active && <span className="pill pill-danger" style={{ marginLeft: 8 }}>off</span>}</>,
        u.workspace || "—", u.projects, ago(u.joined), ago(u.last_login),
        <a className="btn btn-secondary btn-sm" href={adminUrl(`/admin/accounts/user/${u.id}/change/`)} target="_blank" rel="noreferrer">Open</a>,
      ])} />
    </>
  );
}

function Projects() {
  const [status, setStatus] = useState("");
  const [q, setQ] = useState("");
  const rows = useList(() => operator.projects(status, q), [status, q]);
  const filters = [["", "All"], ["active", "Paid"], ["trialing", "On trial"], ["past_due", "Payment failed"], ["suspended", "Stopped"]];
  return (
    <>
      <div className="inbox-tools">
        <SearchBox value={q} onChange={setQ} placeholder="Search projects…" />
        <div className="view-toggle" role="group" aria-label="Filter by billing">
          {filters.map(([k, l]) => <button key={k} type="button" className={status === k ? "active" : ""} onClick={() => setStatus(k)}>{l}</button>)}
        </div>
      </div>
      <Table head={["Project", "Owner", "Status", "Plan", "Per month", "Server"]} rows={(rows ?? []).map((p) => [
        <><strong>{p.name}</strong><div className="faint">{p.stack}{p.version ? ` ${p.version}` : ""}{p.edition === "enterprise" ? " · Enterprise" : ""}</div></>,
        p.owner, <span className={`pill pill-${p.status === "active" ? "success" : p.status === "trialing" ? "info" : "warning"}`}>{p.status || "—"}</span>, p.plan || "—", money(p.price_cents), p.server || "—",
      ])} />
    </>
  );
}

function Billing() {
  const [d, setD] = useState<any>(null);
  useEffect(() => { operator.billing().then(setD).catch(() => setD(null)); }, []);
  if (!d) return <p className="muted">Loading…</p>;
  return (
    <>
      <div className="ops-grid">
        <Kpi label="Monthly recurring" value={money(d.mrr_cents)} sub={`${money(d.arr_cents)} per year`} />
        <Kpi label="Collected, last 30 days" value={money(d.collected_30d_cents)} sub="paid invoices" />
        {Object.entries(d.by_status as Record<string, number>).map(([k, v]) => <Kpi key={k} label={k.replace("_", " ")} value={v} sub="subscriptions" />)}
      </div>
      <h3 style={{ margin: "22px 0 8px" }}>Latest invoices</h3>
      <Table head={["Project", "Amount", "Status", "Date"]} rows={d.invoices.map((i: any) => [i.project || "—", money(i.amount_cents), <span className={`pill pill-${i.status === "paid" ? "success" : "warning"}`}>{i.status}</span>, ago(i.created)])} />
      <p className="faint">Invoices you write yourself, bank-transfer approvals and plans are edited in the admin panel.</p>
    </>
  );
}

function Servers() {
  const rows = useList(() => operator.servers(), []);
  return (
    <>
      <Note title="The machines that run your customers' apps">Add servers, take snapshots and create cloud servers in the admin panel. This list shows what is promised to customers against what is installed.</Note>
      <Table head={["Server", "Where", "Status", "RAM promised", "Free disk", "Apps", "Cost"]} rows={(rows ?? []).map((s) => [
        <><strong>{s.name}</strong><div className="faint">{s.ip}{s.dedicated ? " · dedicated" : ""}</div></>, `${s.provider} · ${s.region}`,
        <span className={`pill pill-${s.status === "active" ? "success" : "neutral"}`}>{s.status}</span>,
        <div className="meter" title={`${s.ram_used_pct}% of ${(s.ram_mb / 1024).toFixed(1)} GB`}><div style={{ width: `${s.ram_used_pct}%` }} className={s.ram_used_pct > 85 ? "hot" : ""} /><span>{s.ram_used_pct}%</span></div>,
        `${s.free_disk_gb} of ${s.disk_gb} GB`, s.environments, s.monthly_cost_cents ? money(s.monthly_cost_cents) : "—",
      ])} />
    </>
  );
}

function Audit() {
  const [q, setQ] = useState("");
  const rows = useList(() => operator.audit(q), [q]);
  return (
    <>
      <SearchBox value={q} onChange={setQ} placeholder="Filter by action, e.g. deleted…" />
      <Table head={["When", "Who", "Action", "Target"]} rows={(rows ?? []).map((e) => [ago(e.when), e.actor || "system", <code>{e.action}</code>, e.target])} />
    </>
  );
}

function Setup() {
  return (
    <div className="card card-pad" style={{ maxWidth: 640 }}>
      <h2 style={{ marginTop: 0 }}>System setup</h2>
      <p className="muted">The full configuration area: plans, stacks, site content, servers, users and every record. It has a "Find a setting" search, so you can look for what you want to change in plain words.</p>
      <a className="btn" href={adminUrl("/admin/")} target="_blank" rel="noreferrer">Open the admin panel <ExternalLink size={14} /></a>
      <p className="faint" style={{ marginTop: 12 }}>Staff sign in there with a password and an emailed code. Guides: docs/admin in the repository.</p>
    </div>
  );
}

export function OperatorPage() {
  const [tab, setTab] = useState<Tab>("overview");
  const body = useMemo(() => ({ overview: <Overview />, users: <Users />, projects: <Projects />, billing: <Billing />, servers: <Servers />, audit: <Audit />, setup: <Setup /> })[tab], [tab]);
  return (
    <div className="page">
      <h1>Admin</h1>
      <p className="muted">Everything on the platform: customers, projects, servers and money. Changes are made in the admin panel.</p>
      <div className="tabs" role="tablist" aria-label="Admin sections" style={{ marginTop: 16 }}>
        {TABS.map(([k, l]) => <button key={k} role="tab" aria-selected={tab === k} className={`tab${tab === k ? " active" : ""}`} onClick={() => setTab(k)}>{l}</button>)}
      </div>
      {body}
    </div>
  );
}
