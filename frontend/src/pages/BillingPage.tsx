import { CreditCard, Receipt } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { projects as projectsApi } from "../api/endpoints";
import type { Project } from "../api/types";
import { Note } from "../components/Guide";
import { StatusPill } from "../components/StatusPill";
import { CountUp } from "../components/Motion";

const money = (cents: number, cur = "USD") => new Intl.NumberFormat(undefined, { style: "currency", currency: cur, maximumFractionDigits: 0 }).format(cents / 100);
const day = (iso?: string | null) => (iso ? new Date(iso).toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" }) : "—");

/** Nothing is charged for these. They stay in the list, so they can be paid and started again. */
const ENDED = ["cancelled", "expired"];

/** Every project is billed on its own. This page adds them up for information and links to each one's plan. */
export function BillingPage() {
  const [projects, setProjects] = useState<Project[] | null>(null);
  useEffect(() => { projectsApi.list().then((r) => setProjects(r.results)).catch(() => setProjects([])); }, []);
  const billable = useMemo(() => (projects ?? []).filter((p) => p.subscription && !ENDED.includes(p.subscription.status)), [projects]);
  const listed = useMemo(() => (projects ?? []).filter((p) => p.subscription), [projects]);
  const monthly = billable.reduce((s, p) => s + p.subscription!.monthly_cents, 0);
  const cur = billable[0]?.subscription?.plan.currency_code ?? "USD";
  return (
    <div className="page">
      <h1>Billing</h1>
      <p className="muted">Every project is billed on its own: its own plan, free trial, add-ons and payments.</p>
      <div className="ops-grid">
        <div className="card ops-kpi"><div className="stat-tile-label">All projects together</div><div className="ops-kpi-value"><CountUp value={monthly / 100} format={(n) => money(n * 100, cur)} /><span className="faint" style={{ fontSize: "0.9rem" }}> /month</span></div><div className="faint">Only a sum for your information.</div></div>
        <div className="card ops-kpi"><div className="stat-tile-label">Billed projects</div><div className="ops-kpi-value">{billable.length}</div><div className="faint">{billable.filter((p) => p.subscription!.status === "trialing").length} on a free trial</div></div>
      </div>
      <Note title="How billing works">Each project below is charged separately, and changing or stopping one never affects another. Pay by card or by bank transfer (send the money, upload the receipt, and the project is activated). Invoices and receipts for every project are on the <Link to="/invoices">Invoices</Link> page.</Note>
      {!projects && <p className="muted">Loading…</p>}
      {projects && listed.length === 0 && <p className="muted">No billed projects yet. <Link to="/projects/new">Deploy one</Link> and it starts with a free trial.</p>}
      <div className="inbox-list">
        {listed.map((p) => {
          const s = p.subscription!;
          return (
            <div key={p.id} className="card card-pad bill-row">
              <div style={{ flex: 1, minWidth: 0 }}>
                <strong>{p.name}</strong>
                <div className="faint">{p.stack}{p.stack_version ? ` ${p.stack_version}` : ""} · {s.plan.name}</div>
              </div>
              <StatusPill status={s.status} />
              <div className="bill-when faint">{s.status === "trialing" ? `Trial ends ${day(s.trial_ends_at)}` : s.status === "awaiting_payment" ? "Starts when it is paid" : ENDED.includes(s.status) ? "Stopped. Pay to start it again" : `Paid until ${day(s.current_period_end)}`}</div>
              <strong>{money(s.total_cents, s.plan.currency_code)}<span className="faint">/{s.billing_period === "annual" ? "yr" : "mo"}</span></strong>
              <Link to={`/projects/${p.id}`} className="btn btn-secondary btn-sm"><CreditCard size={13} /> Manage</Link>
            </div>
          );
        })}
      </div>
      <p style={{ marginTop: 16 }}><Link to="/invoices" className="btn btn-sm"><Receipt size={14} /> Invoices and receipts</Link></p>
    </div>
  );
}
