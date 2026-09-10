import { ArrowUpRight, Layers, Plus, Rocket, Search, Wallet } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { projects as projectsApi } from "../api/endpoints";
import type { Project } from "../api/types";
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
    <div className="page">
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
              <div className="stat-tile-value">{activeProjects.length}</div>
              <div className="stat-tile-sub">{projects.length} total, {projects.length - activeProjects.length} inactive</div>
            </div>
          </div>
          <div className="card dash-stat-mini">
            <div className="stat-icon-chip success"><Wallet size={16} /></div>
            <div>
              <div className="stat-tile-label">Est. monthly spend</div>
              <div className="stat-tile-value">{formatPrice(monthlySpendCents, currency).replace("/mo", "")}</div>
            </div>
          </div>
          <div className="card dash-stat-mini">
            <div className="stat-icon-chip warning"><Rocket size={16} /></div>
            <div>
              <div className="stat-tile-label">On trial</div>
              <div className="stat-tile-value">{trialCount}</div>
            </div>
          </div>
        </div>
      )}

      {projects && projects.length > 0 && (
        <div style={{ position: "relative", maxWidth: 320, marginBottom: 20 }}>
          <Search size={15} style={{ position: "absolute", left: 11, top: 11, color: "var(--text-faint)" }} />
          <input
            className="input"
            placeholder="Search projects…"
            style={{ paddingLeft: 32 }}
            value={query}
            onChange={(e) => setQuery(e.target.value)}
          />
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

      {filtered && filtered.length > 0 && (
        <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fill, minmax(270px, 1fr))", gap: 14 }}>
          {filtered.map((project) => (
            <Link key={project.id} to={`/projects/${project.id}`} className="card card-link card-pad project-card">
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
                      {stackLabel(project.stack)}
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
  );
}
