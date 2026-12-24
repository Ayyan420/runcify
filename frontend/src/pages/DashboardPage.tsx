import { CountUp } from "../components/Motion";
import { ArrowUpRight, Bell, LayoutGrid, Layers, Plus, Rocket, Rows3, Search, Wallet } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { notifications as notificationsApi, projects as projectsApi } from "../api/endpoints";
import type { AppNotification, Project } from "../api/types";
import { CardSkeleton, Skeleton } from "../components/Skeleton";
import { StackIcon, stackColor, stackLabel } from "../components/StackIcon";
import { StatusPill } from "../components/StatusPill";
import { EmptyState } from "../components/EmptyState";

function formatPrice(cents: number, currency = "USD") {
  return `${new Intl.NumberFormat(undefined, {
    style: "currency",
    currency,
    maximumFractionDigits: 0,
  }).format(cents / 100)}/mo`;
}

export function DashboardPage() {
  const [projects, setProjects] = useState<Project[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [query, setQuery] = useState("");
  const [view, setView] = useState<"cards" | "table">(() => {
    try { return localStorage.getItem("projects-view") === "table" ? "table" : "cards"; } catch { return "cards"; }
  });
  const [activity, setActivity] = useState<AppNotification[] | null>(null);
  useEffect(() => {
    try { localStorage.setItem("projects-view", view); } catch { /* not remembered */ }
  }, [view]);
  useEffect(() => {
    notificationsApi.list().then((r) => setActivity(r.results.slice(0, 6))).catch(() => setActivity([]));
  }, []);

  useEffect(() => {
    projectsApi
      .list()
      .then((res) => setProjects(res.results))
      .catch(() => setError("Could not load your projects."));
  }, []);

  const filtered = useMemo(() => {
    if (!projects) return null;
    const q = query.trim().toLowerCase();
    if (!q) return projects;
    return projects.filter((p) => p.name.toLowerCase().includes(q) || p.stack.includes(q));
  }, [projects, query]);

  const activeProjects = projects?.filter((p) => p.subscription && !["cancelled", "expired"].includes(p.subscription.status)) ?? [];
  const monthlySpendCents = activeProjects.reduce((sum, p) => sum + (p.subscription?.plan.price_monthly_cents ?? 0), 0);
  const currency = activeProjects[0]?.subscription?.plan.currency_code ?? "USD";
  const trialCount = activeProjects.filter((p) => p.subscription?.status === "trialing").length;

  return (
    <div className="page dash-page">
      <div className="dash-main">
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "flex-start", marginBottom: 24, gap: 16 }}>
        <div>
          <h1>Your projects</h1>
          <p className="muted" style={{ marginTop: 4 }}>
            Every deployment, in one place.
          </p>
        </div>
        <Link to="/projects/new" className="btn">
          <Plus size={16} />
          Deploy a project
        </Link>
      </div>

      {projects && projects.length > 0 && (
        <div className="dash-stats-bento" style={{ marginBottom: 26, maxWidth: 640 }}>
          <div className="card dash-stat-hero">
            <div className="stat-icon-chip"><Layers size={19} /></div>
            <div>
              <div className="stat-tile-label">Active projects</div>
              <div className="stat-tile-value"><CountUp value={activeProjects.length} /></div>
              <div className="stat-tile-sub">{projects.length} total, {projects.length - activeProjects.length} inactive</div>
            </div>
          </div>
          <div className="card dash-stat-mini">
            <div className="stat-icon-chip success"><Wallet size={16} /></div>
            <div>
              <div className="stat-tile-label">Est. monthly spend</div>
              <div className="stat-tile-value"><CountUp value={monthlySpendCents / 100} format={(n) => new Intl.NumberFormat(undefined, { style: "currency", currency, maximumFractionDigits: 0 }).format(n)} /></div>
            </div>
          </div>
          <div className="card dash-stat-mini">
            <div className="stat-icon-chip warning"><Rocket size={16} /></div>
            <div>
              <div className="stat-tile-label">On trial</div>
              <div className="stat-tile-value"><CountUp value={trialCount} /></div>
            </div>
          </div>
        </div>
      )}

      {projects && projects.length > 0 && (
        <div className="dash-toolbar">
          <div style={{ position: "relative", flex: 1, maxWidth: 320 }}>
            <Search size={15} style={{ position: "absolute", left: 11, top: 11, color: "var(--text-faint)" }} />
            <input
              className="input"
              placeholder="Search projects…"
              style={{ paddingLeft: 32 }}
              value={query}
              onChange={(e) => setQuery(e.target.value)}
            />
          </div>
          <div className="view-toggle" role="group" aria-label="Layout">
            <button type="button" className={view === "cards" ? "active" : ""} aria-pressed={view === "cards"} onClick={() => setView("cards")}><LayoutGrid size={14} /> Cards</button>
            <button type="button" className={view === "table" ? "active" : ""} aria-pressed={view === "table"} onClick={() => setView("table")}><Rows3 size={14} /> Table</button>
          </div>
        </div>
      )}

      {error && <p className="error-text">{error}</p>}

      {!projects && !error && (
        <>
          <div className="dash-stats-bento" style={{ marginBottom: 26, maxWidth: 640 }}>
            <Skeleton height={154} />
            <Skeleton height={70} />
            <Skeleton height={70} />
          </div>
          <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fill, minmax(260px, 1fr))", gap: 14 }}>
            <CardSkeleton />
            <CardSkeleton />
            <CardSkeleton />
          </div>
        </>
      )}

      {projects && projects.length === 0 && (
        <EmptyState
          icon={Rocket}
          title="No projects yet"
          description="Connect a GitHub repository and deploy your first Odoo or Node.js project."
          action={
            <Link to="/projects/new" className="btn btn-sm">
              <Plus size={14} />
              Deploy a project
            </Link>
          }
        />
      )}

      {filtered && filtered.length > 0 && view === "table" && (
        <div className="card dash-table-wrap">
          <table className="dash-table">
            <thead><tr><th>Project</th><th>Stack</th><th>Status</th><th>Plan</th><th className="num">Per month</th><th /></tr></thead>
            <tbody>
              {filtered.map((p) => (
                <tr key={p.id}>
                  <td><Link to={`/projects/${p.id}`} className="dash-table-name"><span className="project-card-icon" style={{ background: `color-mix(in srgb, ${stackColor(p.stack)} 16%, var(--surface-sunken))` }}><StackIcon stack={p.stack} size={15} /></span>{p.name}</Link></td>
                  <td>{p.stack_label || stackLabel(p.stack)}{p.stack_version ? ` ${p.stack_version}` : ""}{p.edition === "enterprise" ? " · Enterprise" : ""}</td>
                  <td>{p.subscription ? <StatusPill status={p.subscription.status} /> : "—"}</td>
                  <td>{p.subscription?.plan.name ?? "—"}</td>
                  <td className="num">{p.subscription ? formatPrice(p.subscription.plan.price_monthly_cents, p.subscription.plan.currency_code) : "—"}</td>
                  <td><Link to={`/projects/${p.id}`} className="btn btn-secondary btn-sm">Open</Link></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {filtered && filtered.length > 0 && view === "cards" && (
        <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fill, minmax(270px, 1fr))", gap: 14 }}>
          {filtered.map((project, index) => (
            <Link key={project.id} to={`/projects/${project.id}`} className="card card-link card-pad project-card enter" style={{ ["--i" as string]: index }}>
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "flex-start", marginBottom: 14 }}>
                <div style={{ display: "flex", alignItems: "center", gap: 11 }}>
                  <div
                    className="project-card-icon"
                    style={{ background: `color-mix(in srgb, ${stackColor(project.stack)} 16%, var(--surface-sunken))` }}
                  >
                    <StackIcon stack={project.stack} size={18} />
                  </div>
                  <div>
                    <div style={{ fontWeight: 700, fontSize: "0.94rem" }}>{project.name}</div>
                    <div className="faint">
                      {project.stack_label || stackLabel(project.stack)}
                      {project.stack_version ? ` ${project.stack_version}` : ""}
                    </div>
                  </div>
                </div>
                <ArrowUpRight size={16} className="project-card-arrow" />
              </div>

              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                {project.subscription ? (
                  <StatusPill status={project.subscription.status} />
                ) : (
                  <span />
                )}
                {project.subscription && (
                  <span className="faint">{formatPrice(project.subscription.plan.price_monthly_cents, project.subscription.plan.currency_code)}</span>
                )}
              </div>
            </Link>
          ))}
        </div>
      )}

      {filtered && filtered.length === 0 && projects && projects.length > 0 && (
        <p className="muted">No projects match "{query}".</p>
      )}
      </div>
      <aside className="dash-activity" aria-label="Recent activity">
        <div className="dash-activity-head"><h2><Bell size={15} /> Recent activity</h2><Link to="/inbox" className="btn btn-ghost btn-sm">All</Link></div>
        {!activity && <p className="faint">Loading…</p>}
        {activity && activity.length === 0 && <p className="faint">Nothing yet. Deploys, backups and billing events show up here.</p>}
        <ol className="activity-list">
          {(activity ?? []).map((n) => (
            <li key={n.id} className={n.read_at ? "" : "unread"}>
              <span className={`activity-dot sev-${n.severity}`} />
              <Link to={`/projects/${n.project_id}`}>
                <strong>{n.title}</strong>
                <span className="faint">{n.project_name}</span>
              </Link>
            </li>
          ))}
        </ol>
      </aside>
    </div>
  );
}
