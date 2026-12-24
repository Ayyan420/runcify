import { BookOpen, CreditCard, LayoutGrid, Receipt, ShieldCheck, LifeBuoy, LogOut, Menu, Moon, PanelLeftClose, PanelLeftOpen, Plus, Search, Settings, Sun, X } from "lucide-react";
import { useEffect, useState, type ReactNode } from "react";
import { Link, useLocation, useNavigate } from "react-router-dom";
import { auth, projects as projectsApi } from "../api/endpoints";
import { clearTokens, isAuthenticated } from "../api/client";
import { useBranding } from "../context/BrandingContext";
import { useTheme } from "../context/ThemeContext";
import type { Project } from "../api/types";
import { ConfirmDialog } from "./ConfirmDialog";
import { ConfirmEmailNote } from "./ConfirmEmailNote";
import { NotificationBell } from "./NotificationBell";

function initials(email: string) {
  return email.slice(0, 2).toUpperCase();
}

function formatMoney(cents: number, currency = "USD") {
  return new Intl.NumberFormat(undefined, {
    style: "currency",
    currency,
    maximumFractionDigits: 0,
  }).format(cents / 100);
}

// Every route that must never render inside the authenticated dashboard
// shell -- checked by route, not token presence (see below), so a
// stale/expired token sitting in localStorage can never make one of
// these render with the app shell around it. PUBLIC_ROUTES is exact-path
// pages; PUBLIC_ROUTE_PREFIXES is for dynamic ones (e.g. /impersonate/:code)
// where the full path can't be listed up front. Forgetting to add a new
// standalone page here is exactly how /terms and /privacy briefly ended
// up rendering inside the dashboard sidebar for a logged-in tab even
// though LegalPage was written as a bare standalone page.
const PUBLIC_ROUTES = ["/", "/login", "/signup", "/invite", "/reset-password", "/terms", "/privacy"];
const PUBLIC_ROUTE_PREFIXES = ["/impersonate/"];

export function Layout({ children }: { children: ReactNode }) {
  const brand = useBranding();
  const navigate = useNavigate();
  const location = useLocation();
  const { theme, setTheme } = useTheme();
  // Auth pages always render full-bleed, no sidebar chrome -- based on the
  // route, not token presence, so a stale/expired token sitting in
  // localStorage can never make /login render with the app shell around it.
  const authed = isAuthenticated();
  // /help is for everyone: inside the app shell when signed in, plain when not.
  const isPublicRoute =
    PUBLIC_ROUTES.includes(location.pathname) ||
    PUBLIC_ROUTE_PREFIXES.some((prefix) => location.pathname.startsWith(prefix)) ||
    (location.pathname === "/help" && !authed);
  const [email, setEmail] = useState<string | null>(null);
  const [avatar, setAvatar] = useState("");
  const [isStaff, setIsStaff] = useState(false);
  const [projects, setProjects] = useState<Project[] | null>(null);
  const [confirmLogout, setConfirmLogout] = useState(false);
  // Below 860px .app-sidebar becomes a slide-in drawer instead of the
  // permanent column -- previously it was just `display: none` with
  // nothing replacing it, so a phone visitor had no way to reach
  // Projects/Settings/Deploy/Logout at all once logged in.
  const [mobileNavOpen, setMobileNavOpen] = useState(false);
  const [mustConfirm, setMustConfirm] = useState(false);
  // The desktop sidebar can fold down to an icon rail (remembered, Ctrl+B).
  const [collapsed, setCollapsed] = useState(() => {
    try { return localStorage.getItem("sidebar-collapsed") === "1"; } catch { return false; }
  });
  useEffect(() => {
    try { localStorage.setItem("sidebar-collapsed", collapsed ? "1" : "0"); } catch { /* not remembered */ }
  }, [collapsed]);
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "b") { e.preventDefault(); setCollapsed((v) => !v); }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  // Someone who opened an invitation link and then signed in (any way) is taken back to it.
  useEffect(() => {
    if (authed && location.pathname !== "/invite" && sessionStorage.getItem("runcify.pendingInvite")) navigate("/invite");
  }, [authed, location.pathname, navigate]);

  useEffect(() => {
    if (!authed || isPublicRoute) return;
    const loadMe = () => auth.me().then((me) => { setEmail(me.email); setAvatar(me.avatar ?? ""); setIsStaff(!!me.is_staff); setMustConfirm(!!me.must_confirm_email); }).catch(() => {});
    loadMe();
    window.addEventListener("profile-changed", loadMe);
    projectsApi.list().then((res) => setProjects(res.results)).catch(() => {});
    return () => window.removeEventListener("profile-changed", loadMe);
  }, [authed, isPublicRoute]);

  useEffect(() => {
    setMobileNavOpen(false);
  }, [location.pathname]);

  const logout = () => {
    clearTokens();
    navigate("/login");
  };

  if (isPublicRoute) return <>{children}</>;

  const activeProjects = projects?.filter((p) => p.subscription && !["cancelled", "expired"].includes(p.subscription.status)) ?? [];
  const monthlySpendCents = activeProjects.reduce((sum, p) => sum + (p.subscription?.monthly_cents ?? 0), 0);
  const currency = activeProjects[0]?.subscription?.plan.currency_code ?? brand.currency_code ?? "USD";
  const trialCount = activeProjects.filter((p) => p.subscription?.status === "trialing").length;

  const isDark =
    theme === "dark" || (theme === "system" && window.matchMedia?.("(prefers-color-scheme: dark)").matches);

  return (
    <div className={`app-shell${collapsed ? " collapsed" : ""}`}>
      <div className="app-mobile-topbar">
        <button className="app-mobile-menu-btn" aria-label="Open menu" onClick={() => setMobileNavOpen(true)}>
          <Menu size={20} />
        </button>
        <Link to="/dashboard" className="app-sidebar-brand-inner">
          {brand.logo_url ? (
            <img src={brand.logo_url} alt={brand.product_name} />
          ) : (
            <span className="logo-fallback">{brand.product_name.slice(0, 1)}</span>
          )}
          {brand.product_name}
        </Link>
        <NotificationBell />
      </div>

      {mobileNavOpen && <div className="app-sidebar-backdrop" onClick={() => setMobileNavOpen(false)} />}

      <aside className={`app-sidebar ${mobileNavOpen ? "open" : ""}`}>
        <div className="app-sidebar-brand">
          <Link to="/dashboard" className="app-sidebar-brand-inner">
            {brand.logo_url ? (
              <img src={brand.logo_url} alt={brand.product_name} />
            ) : (
              <span className="logo-fallback">{brand.product_name.slice(0, 1)}</span>
            )}
            <span className="lbl">{brand.product_name}</span>
          </Link>
          <div className="sidebar-brand-tools" style={{ display: "flex", alignItems: "center", gap: 6 }}>
            <NotificationBell />
            <button
              className="theme-toggle"
              title={isDark ? "Switch to light mode" : "Switch to dark mode"}
              onClick={() => setTheme(isDark ? "light" : "dark")}
            >
              {isDark ? <Sun size={14} /> : <Moon size={14} />}
            </button>
            <button className="app-mobile-close-btn" aria-label="Close menu" onClick={() => setMobileNavOpen(false)}>
              <X size={18} />
            </button>
          </div>
        </div>

        <button type="button" className="palette-trigger" onClick={() => window.dispatchEvent(new Event("open-palette"))} aria-label="Open quick jump">
          <Search size={15} /><span className="lbl" style={{ flex: 1, textAlign: "left", marginLeft: 8 }}>Jump to…</span><kbd className="lbl">Ctrl K</kbd>
        </button>
        <nav className="app-nav">
          <Link to="/dashboard" className={`app-nav-link ${location.pathname === "/dashboard" ? "active" : ""}`} title="Projects">
            <LayoutGrid size={16} />
            <span className="lbl">Projects</span>
          </Link>
          <Link to="/support" className={`app-nav-link ${location.pathname === "/support" ? "active" : ""}`} title="Support">
            <LifeBuoy size={16} />
            <span className="lbl">Support</span>
          </Link>
          <Link to="/help" className={`app-nav-link ${location.pathname === "/help" ? "active" : ""}`} title="Help">
            <BookOpen size={16} />
            <span className="lbl">Help</span>
          </Link>
          <Link to="/billing" className={`app-nav-link ${location.pathname === "/billing" ? "active" : ""}`} title="Billing">
            <CreditCard size={16} />
            <span className="lbl">Billing</span>
          </Link>
          <Link to="/invoices" className={`app-nav-link ${location.pathname === "/invoices" ? "active" : ""}`} title="Invoices">
            <Receipt size={16} />
            <span className="lbl">Invoices</span>
          </Link>
          {isStaff && (
            <Link to="/operator" className={`app-nav-link ${location.pathname === "/operator" ? "active" : ""}`} title="Admin">
              <ShieldCheck size={16} />
              <span className="lbl">Admin</span>
            </Link>
          )}
          <Link
            to="/settings"
            className={`app-nav-link ${location.pathname === "/settings" ? "active" : ""}`}
            title="Settings"
          >
            <Settings size={16} />
            <span className="lbl">Settings</span>
          </Link>
        </nav>

        <Link to="/projects/new" title="Deploy a project" className="btn btn-sm" style={{ width: "100%", justifyContent: "center", marginBottom: 20 }}>
          <Plus size={15} />
          <span className="lbl">Deploy a project</span>
        </Link>

        {projects && projects.length > 0 && (
          <>
            <div className="sidebar-section-label">Your projects</div>
            <div className="sidebar-project-list">
              {projects.map((p) => {
                const status = p.subscription?.status;
                const dot = status === "active" || status === "trialing" ? "running" : status === "past_due" ? "provisioning" : "other";
                return (
                  <Link
                    key={p.id}
                    to={`/projects/${p.id}`}
                    className={`sidebar-project-link ${location.pathname === `/projects/${p.id}` ? "active" : ""}`}
                    title={p.name}
                  >
                    <span className={`sidebar-project-dot ${dot}`} />
                    <span className="sidebar-project-name">{p.name}</span>
                  </Link>
                );
              })}
            </div>

            <div className="sidebar-section-label">Workspace</div>
            <div className="sidebar-summary-card">
              <div className="sidebar-summary-row">
                <span className="sidebar-summary-label">Active projects</span>
                <span className="sidebar-summary-value">{activeProjects.length}</span>
              </div>
              <div className="sidebar-summary-row">
                <span className="sidebar-summary-label">Est. monthly spend</span>
                <span className="sidebar-summary-value accent">{formatMoney(monthlySpendCents, currency)}</span>
              </div>
              {trialCount > 0 && (
                <div className="sidebar-summary-row">
                  <span className="sidebar-summary-label">On trial</span>
                  <span className="sidebar-summary-value">{trialCount}</span>
                </div>
              )}
            </div>
          </>
        )}

        {projects && projects.length === 0 && (
          <p className="sidebar-empty-hint">
            No projects yet — deploy your first one to see it here.
          </p>
        )}

        <div className="app-sidebar-footer">
          {brand.support_email && (
            <a className="sidebar-support-link" href={`mailto:${brand.support_email}`}>
              <LifeBuoy size={15} />
              <span className="lbl">Help &amp; support</span>
            </a>
          )}
          <div className="user-chip">
            {avatar ? <img className="user-avatar" src={avatar} alt="" /> : <div className="user-avatar">{email ? initials(email) : "…"}</div>}
            <div className="user-chip-email">{email ?? "Loading…"}</div>
          </div>
          <button className="app-nav-link" style={{ width: "100%", border: "none", background: "none", cursor: "pointer" }} onClick={() => setConfirmLogout(true)}>
            <LogOut size={16} />
            <span className="lbl">Log out</span>
          </button>
        </div>
      </aside>
      <button type="button" className="sidebar-edge-toggle" title={collapsed ? "Expand the sidebar (Ctrl+B)" : "Collapse the sidebar (Ctrl+B)"} aria-label={collapsed ? "Expand the sidebar" : "Collapse the sidebar"} aria-pressed={collapsed} onClick={() => setCollapsed((v) => !v)}>
        {collapsed ? <PanelLeftOpen size={14} /> : <PanelLeftClose size={14} />}
      </button>
      <main className="app-main">{mustConfirm && <ConfirmEmailNote email={email ?? "you"} />}{children}</main>
      <ConfirmDialog
        open={confirmLogout}
        title="Log out of your account?"
        description="You will need to sign in again before managing projects, environments, billing, or shell access."
        confirmLabel="Log out"
        onCancel={() => setConfirmLogout(false)}
        onConfirm={logout}
      />
    </div>
  );
}
