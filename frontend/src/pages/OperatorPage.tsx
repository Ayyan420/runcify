import { Activity, AlertTriangle, CheckCircle2, ExternalLink, Info, Search, X } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { createPortal } from "react-dom";
import { operator, type OpsCheck } from "../api/endpoints";
import { API_URL, downloadFile } from "../api/client";
import { CountUp } from "../components/Motion";
import { useToast } from "../context/ToastContext";
import { StatusPill } from "../components/StatusPill";
import { Note } from "../components/Guide";
import { useBranding } from "../context/BrandingContext";

type Tab = "overview" | "infra" | "users" | "projects" | "billing" | "invoices" | "backups" | "payments" | "servers" | "support" | "notify" | "audit" | "logs" | "contact" | "setup";
const TABS: [Tab, string][] = [["overview", "Overview"], ["infra", "Infrastructure"], ["users", "Users"], ["projects", "Projects"], ["billing", "Billing"], ["invoices", "Invoices"], ["backups", "Backup requests"], ["payments", "Payments"], ["servers", "Servers"], ["support", "Support inbox"], ["contact", "Contact messages"], ["notify", "Notifications"], ["audit", "Audit log"], ["logs", "Platform logs"], ["setup", "System setup"]];

const money = (cents: number, cur = "USD") => new Intl.NumberFormat(undefined, { style: "currency", currency: cur, maximumFractionDigits: 0 }).format((cents || 0) / 100);
const ago = (iso?: string | null) => {
  if (!iso) return "never";
  const s = Math.max(1, Math.round((Date.now() - new Date(iso).getTime()) / 1000));
  if (s < 3600) return `${Math.max(1, Math.round(s / 60))} min ago`;
  if (s < 86400) return `${Math.round(s / 3600)} h ago`;
  return `${Math.round(s / 86400)} d ago`;
};
// The admin panel lives on the API's own address.
const adminUrl = (path = "/admin/") => `${API_URL.replace(/\/api$/, "")}${path}`;

function Kpi({ label, value, sub, tone }: { label: string; value: React.ReactNode; sub?: string; tone?: "warn" }) {
  return (
    <div className={`card ops-kpi${tone === "warn" ? " warn" : ""}`}>
      <div className="stat-tile-label">{label}</div>
      <div className="ops-kpi-value">{value}</div>
      {sub && <div className="faint">{sub}</div>}
    </div>
  );
}


/** A panel that slides in from the right over a dimmed page. Esc or a click outside closes it. */
function Drawer({ title, sub, onClose, children }: { title: string; sub?: string; onClose: () => void; children: React.ReactNode }) {
  useEffect(() => {
    const esc = (e: KeyboardEvent) => { if (e.key === "Escape") onClose(); };
    window.addEventListener("keydown", esc);
    return () => window.removeEventListener("keydown", esc);
  }, [onClose]);
  return createPortal(
    <>
      <div className="pop-scrim" onMouseDown={onClose} aria-hidden="true" />
      <aside className="drawer" role="dialog" aria-label={title}>
        <header className="drawer-head">
          <div><h2>{title}</h2>{sub && <div className="faint">{sub}</div>}</div>
          <button type="button" className="btn btn-ghost btn-sm" onClick={onClose} aria-label="Close"><X size={16} /></button>
        </header>
        <div className="drawer-body">{children}</div>
      </aside>
    </>,
    document.body
  );
}

function DeleteProjectBox({ id, name, onDone }: { id: string; name: string; onDone: () => void }) {
  const toast = useToast();
  const [step, setStep] = useState(0);
  const [typed, setTyped] = useState("");
  const [code, setCode] = useState("");
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const fail = (e: unknown) => toast(e instanceof Error ? e.message : "Failed", "error");
  return (
    <div className="card card-pad" style={{ marginTop: 18, borderColor: "var(--danger, #b3261e)" }}>
      <h3 style={{ marginTop: 0 }}>Delete this project</h3>
      {step === 0 && (
        <>
          <p className="muted">Removes the project and its environments for good. Needs three things: the exact name, a code sent to your own e-mail, and a reason. The owner is told by e-mail. Superusers only.</p>
          <button className="btn btn-danger btn-sm" onClick={async () => { setBusy(true); try { await operator.deleteProjectRequest(id); setStep(1); toast("A code was sent to your e-mail.", "success"); } catch (e) { fail(e); } finally { setBusy(false); } }} disabled={busy}>Start deleting…</button>
        </>
      )}
      {step === 1 && (
        <form onSubmit={async (e) => { e.preventDefault(); setBusy(true); try { await operator.deleteProject(id, typed, code, reason); toast("Project deleted.", "success"); onDone(); } catch (err) { fail(err); } finally { setBusy(false); } }} style={{ display: "grid", gap: 8 }}>
          <input className="input" placeholder={`Type the name: ${name}`} value={typed} onChange={(e) => setTyped(e.target.value)} aria-label="Project name" />
          <input className="input mono" placeholder="Code from your e-mail" value={code} onChange={(e) => setCode(e.target.value.trim())} aria-label="Code" inputMode="numeric" />
          <textarea className="input" rows={2} placeholder="Why is it being deleted? The owner will read this." value={reason} onChange={(e) => setReason(e.target.value)} aria-label="Reason" />
          <div style={{ display: "flex", gap: 8 }}>
            <button className="btn btn-danger btn-sm" disabled={busy || typed !== name || !code || reason.trim().length < 5}>Delete for good</button>
            <button type="button" className="btn btn-secondary btn-sm" onClick={() => setStep(0)}>Cancel</button>
          </div>
        </form>
      )}
    </div>
  );
}

function ProjectPanel({ id, onClose }: { id: string; onClose: () => void }) {
  const toast = useToast();
  const [d, setD] = useState<any>(null);
  const [tab, setTab] = useState("Environments");
  const [busy, setBusy] = useState("");
  const load = () => operator.projectDetail(id).then(setD).catch(() => setD(null));
  useEffect(() => { load(); }, [id]); // eslint-disable-line react-hooks/exhaustive-deps
  const run = async (key: string, fn: () => Promise<any>, ok: string) => {
    setBusy(key);
    try { await fn(); toast(ok, "success"); await load(); } catch (e) { toast(e instanceof Error ? e.message : "Failed", "error"); } finally { setBusy(""); }
  };
  if (!d) return <Drawer title="Project" onClose={onClose}><p className="muted">Loading…</p></Drawer>;
  const sub = d.subscription;
  return (
    <Drawer title={d.name} sub={`${d.stack}${d.version ? ` ${d.version}` : ""}${d.edition === "enterprise" ? " Enterprise" : ""} · ${d.database} · owner ${d.owner.email}`} onClose={onClose}>
      <div className="drawer-actions">
        <button className="btn btn-sm" disabled={!!busy} onClick={() => run("imp", async () => { const r = await operator.impersonateProject(id); window.open(r.url, "_blank", "noopener"); }, "Opened a signed-in tab as the owner. It is recorded in the audit log.")}>Open as owner</button>
        <a className="btn btn-secondary btn-sm" href={adminUrl(`/admin/projects/project/${id}/change/`)} target="_blank" rel="noreferrer">Open in the admin panel <ExternalLink size={12} /></a>
      </div>
      <div className="tabs" role="tablist" style={{ marginTop: 14 }}>
        {["Environments", "Billing", "Team & region", "Backups", "Activity"].map((t) => <button key={t} role="tab" aria-selected={tab === t} className={`tab${tab === t ? " active" : ""}`} onClick={() => setTab(t)}>{t}</button>)}
      </div>
      {tab === "Environments" && d.stack !== "odoo" && (
        <div className="drawer-actions" style={{ marginTop: 14 }}>
          <span className="faint">Version {d.version || "—"}:</span>
          <input className="input mono" style={{ maxWidth: 120 }} placeholder="new version" aria-label="New version" id="op-version" />
          <button className="btn btn-secondary btn-sm" disabled={!!busy} onClick={() => { const v = (document.getElementById("op-version") as HTMLInputElement).value.trim(); if (v) run("ver", () => operator.setProjectVersion(id, v), "Version saved. It applies from the next deploy."); }}>Change version</button>
        </div>
      )}
      {tab === "Environments" && d.environments.map((e: any) => (
        <div key={e.id} className="card card-pad env-op">
          <div className="env-detail-title"><span className={`env-kind kind-${e.kind}`}>{e.kind}</span><strong>{e.branch}</strong><StatusPill status={e.status} /></div>
          <dl className="env-detail-grid" style={{ gridTemplateColumns: "1fr 1fr" }}>
            <div><dt>Address</dt><dd>{e.url ? <a href={`https://${e.url}`} target="_blank" rel="noreferrer">{e.url}</a> : "none"}</dd></div>
            <div><dt>Server</dt><dd>{e.server ? `${e.server.name} · ${e.server.region}` : "not placed"}</dd></div>
            <div style={{ gridColumn: "1 / -1" }}><dt>Last deploy</dt><dd>{e.last_deploy ? <><StatusPill status={e.last_deploy.status} /> {e.last_deploy.message || "Manual deploy"} <span className="faint">{e.last_deploy.sha} · {ago(e.last_deploy.created)}</span></> : "never"}</dd></div>
          </dl>
          <div className="drawer-actions">
            <button className="btn btn-secondary btn-sm" disabled={!!busy || e.status === "running"} onClick={() => run(e.id + "s", () => operator.envAction(id, e.id, "start"), "Started")}>Start</button>
            <button className="btn btn-secondary btn-sm" disabled={!!busy} onClick={() => run(e.id + "r", () => operator.envAction(id, e.id, "redeploy"), "Redeploy queued")}>Redeploy</button>
            <button className="btn btn-danger btn-sm" disabled={!!busy || !["running", "sleeping"].includes(e.status)} onClick={() => { if (window.confirm(`Stop ${e.kind} ${e.branch} of ${d.name}? The site goes offline.`)) run(e.id + "x", () => operator.envAction(id, e.id, "stop"), "Stopped"); }}>Stop</button>
            <span className="faint">{e.backups} backups</span>
          </div>
          <form className="drawer-actions" onSubmit={(ev) => { ev.preventDefault(); const f = new FormData(ev.currentTarget); run(e.id + "z", () => operator.environmentSize(id, e.id, String(f.get("ram") || ""), String(f.get("cpu") || "")), "Saved. Redeploy it to apply."); }}>
            <span className="faint">Own size (blank = the plan's):</span>
            <input className="input" name="ram" type="number" min={128} defaultValue={e.ram_mb ?? ""} placeholder="MB" aria-label="Memory in MB" style={{ maxWidth: 100 }} />
            <input className="input" name="cpu" type="number" min={0.1} step={0.05} defaultValue={e.cpu || ""} placeholder="CPU" aria-label="CPU" style={{ maxWidth: 90 }} />
            <button className="btn btn-secondary btn-sm" disabled={!!busy}>Save size</button>
          </form>
        </div>
      ))}
      {tab === "Billing" && (sub ? (
        <div className="card card-pad">
          <dl className="env-detail-grid" style={{ gridTemplateColumns: "1fr 1fr" }}>
            <div><dt>Plan</dt><dd>{sub.plan}</dd></div><div><dt>Status</dt><dd><StatusPill status={sub.status} /></dd></div>
            <div><dt>Price</dt><dd>{money(sub.price_cents)} per {sub.period === "annual" ? "year (billed yearly)" : "month"}</dd></div>
            <div><dt>{sub.status === "trialing" ? "Trial ends" : "Paid until"}</dt><dd>{(sub.status === "trialing" ? sub.trial_ends_at : sub.current_period_end) ? new Date(sub.status === "trialing" ? sub.trial_ends_at : sub.current_period_end).toLocaleDateString() : "—"}</dd></div>
            <div style={{ gridColumn: "1 / -1" }}><dt>Extras</dt><dd>+{sub.extra_ram_gb} GB RAM · +{sub.extra_storage_gb} GB storage · +{sub.extra_staging} staging</dd></div>
          </dl>
          <div className="drawer-actions">
            <span className="faint">Extend the trial:</span>
            {[7, 14, 30].map((n) => <button key={n} className="btn btn-secondary btn-sm" disabled={!!busy} onClick={() => run("t" + n, () => operator.extendTrial(id, n), `Trial extended by ${n} days`)}>+{n} days</button>)}
          </div>
        </div>
      ) : <p className="muted">This project has no subscription.</p>)}
      {tab === "Team & region" && (
        <div className="card card-pad">
          <h3 style={{ marginTop: 0 }}>Team</h3>
          <ul className="role-chips">{d.members.map((m: any) => <li key={m.email}><strong>{m.email}</strong><span className="faint">{m.role}{m.github ? ` · GitHub ${m.github}` : ""}</span></li>)}</ul>
          <p className="faint">Owner: {d.owner.email} ({d.owner.workspace}). Repository: {d.repo || "none"}. Regions: {[...new Set(d.environments.map((e: any) => e.server?.region).filter(Boolean))].join(", ") || "none"}.</p>
        </div>
      )}
      {tab === "Backups" && (
        <div className="card card-pad">
          <ul className="role-chips">{d.environments.map((e: any) => <li key={e.id}><strong>{e.kind} {e.branch}</strong><span className="faint">{e.backups} backups</span></li>)}</ul>
          <p className="faint">Backups are {d.backups_open ? "open to the project's team" : "hidden from the project's team until they ask for access"}. Change that, answer requests and download in the admin panel.</p>
          <a className="btn btn-secondary btn-sm" href={adminUrl("/admin/environments/backuprecord/")} target="_blank" rel="noreferrer">Backups in the admin panel <ExternalLink size={12} /></a>
        </div>
      )}
      {tab === "Activity" && (
        <div className="card card-pad">
          {d.activity.length === 0 && <p className="muted">Nothing recorded yet.</p>}
          <ol className="activity-list">{d.activity.map((a: any, i: number) => <li key={i}><span className="activity-dot" /><div><code>{a.action}</code><div className="faint">{a.actor || "system"} · {ago(a.when)}</div></div></li>)}</ol>
        </div>
      )}
      <DeleteProjectBox id={id} name={d.name} onDone={onClose} />
    </Drawer>
  );
}

function UserPanel({ id, onClose, onOpenProject }: { id: string; onClose: () => void; onOpenProject: (id: string) => void }) {
  const toast = useToast();
  const [d, setD] = useState<any>(null);
  const load = () => operator.userDetail(id).then(setD).catch(() => setD(null));
  useEffect(() => { load(); }, [id]); // eslint-disable-line react-hooks/exhaustive-deps
  if (!d) return <Drawer title="User" onClose={onClose}><p className="muted">Loading…</p></Drawer>;
  const remove = async () => {
    try {
      const { blockers } = await operator.userDeleteBlockers(id);
      if (blockers.length) { toast(blockers.join(" "), "error"); return; }
      const typed = window.prompt(`This deletes the account for good. Type ${d.email} to confirm.`);
      if (typed === null) return;
      await operator.deleteUser(id, typed);
      toast("Account deleted", "success");
      onClose();
    } catch (e) { toast(e instanceof Error ? e.message : "Failed", "error"); }
  };
  const act = async (fn: () => Promise<any>, ok: string) => { try { await fn(); toast(ok, "success"); await load(); } catch (e) { toast(e instanceof Error ? e.message : "Failed", "error"); } };
  return (
    <Drawer title={d.email} sub={`${d.workspace || "no workspace"} · joined ${ago(d.joined)} · last sign-in ${ago(d.last_login)}`} onClose={onClose}>
      <div className="drawer-actions">
        {!d.is_staff && <button className="btn btn-sm" onClick={() => act(async () => { const r = await operator.impersonateUser(id); window.open(r.url, "_blank", "noopener"); }, "Opened a signed-in tab. It is recorded in the audit log.")}>Sign in as this user</button>}
        {!d.is_superuser && <button className={`btn btn-sm ${d.is_active ? "btn-danger" : "btn-secondary"}`} onClick={() => { if (!d.is_active || window.confirm(`Turn off ${d.email}? They cannot sign in until you turn them on again.`)) act(() => operator.setUserActive(id, !d.is_active), d.is_active ? "Turned off" : "Turned on"); }}>{d.is_active ? "Turn off" : "Turn on"}</button>}
        {!d.is_staff && !d.is_superuser && <button className="btn btn-secondary btn-sm" onClick={remove}>Delete account</button>}
        <a className="btn btn-secondary btn-sm" href={adminUrl(`/admin/accounts/user/${id}/change/`)} target="_blank" rel="noreferrer">Open in the admin panel <ExternalLink size={12} /></a>
      </div>
      <div className="card card-pad" style={{ marginTop: 14 }}>
        <dl className="env-detail-grid" style={{ gridTemplateColumns: "1fr 1fr" }}>
          <div><dt>Account</dt><dd>{d.is_active ? "On" : "Off"}{d.is_staff ? " · staff" : ""}{d.is_superuser ? " · superuser" : ""}</dd></div>
          <div><dt>Two-factor</dt><dd>{d.two_factor ? "On" : "Off"}</dd></div>
          <div><dt>Email verified</dt><dd>{d.email_verified ? "Yes" : "No"}</dd></div>
          <div><dt>Open support tickets</dt><dd>{d.tickets_open}</dd></div>
        </dl>
      </div>
      <h3 style={{ margin: "18px 0 8px" }}>Projects</h3>
      <ul className="role-chips">{d.projects.length === 0 && <li className="faint">None</li>}{d.projects.map((p: any) => <li key={p.id}><strong>{p.name}</strong><span className="faint">{p.stack}</span><button className="btn btn-secondary btn-sm" onClick={() => onOpenProject(p.id)}>Manage</button></li>)}</ul>
      {d.member_of.length > 0 && <><h3 style={{ margin: "18px 0 8px" }}>Member of</h3><ul className="role-chips">{d.member_of.map((p: any) => <li key={p.id}><strong>{p.name}</strong><span className="faint">{p.role}</span></li>)}</ul></>}
      <h3 style={{ margin: "18px 0 8px" }}>Browsers signed in from</h3>
      <ul className="role-chips">{d.devices.length === 0 && <li className="faint">None recorded</li>}{d.devices.map((v: any, i: number) => <li key={i}><strong>{v.label}</strong><span className="faint">last {ago(v.last_seen)}</span></li>)}</ul>
    </Drawer>
  );
}

function Payments() {
  const toast = useToast();
  const [status, setStatus] = useState("pending");
  const [n, setN] = useState(0);
  const rows = useList(() => operator.payments(status), [status, n]);
  const act = async (id: string, action: "approve" | "reject") => {
    const note = action === "reject" ? window.prompt("Why? The customer will read this.", "") : "";
    if (action === "reject" && note === null) return;
    try { await operator.paymentAction(id, action, note ?? ""); toast(action === "approve" ? "Approved. The project is paid and the customer was told." : "Rejected. The customer was told.", "success"); setN((x) => x + 1); } catch (e) { toast(e instanceof Error ? e.message : "Failed", "error"); }
  };
  return (
    <>
      <div className="view-toggle" role="group" aria-label="Payment status" style={{ marginBottom: 14 }}>
        {[["pending", "Waiting"], ["approved", "Approved"], ["rejected", "Rejected"], ["", "All"]].map(([k, l]) => <button key={k} type="button" className={status === k ? "active" : ""} onClick={() => setStatus(k)}>{l}</button>)}
      </div>
      <Table head={["Sent", "Project", "For", "Reference", "Amount", "Status", ""]} rows={(rows ?? []).map((p) => [
        ago(p.sent), <strong>{p.project}</strong>, <>{p.months} month{p.months === 1 ? "" : "s"}<div className="faint">{p.by}</div></>, p.reference || "—", money(p.amount_cents),
        <span className={`pill pill-${p.status === "approved" ? "success" : p.status === "pending" ? "warning" : "danger"}`}>{p.status}</span>,
        <span style={{ whiteSpace: "nowrap" }}>
          <button className="btn btn-ghost btn-sm" onClick={() => downloadFile(p.receipt_url.replace(/^\/api/, ""), "receipt").catch((e) => toast(e instanceof Error ? e.message : "Could not open the receipt", "error"))}>Receipt</button>
          {p.status === "pending" && <> <button className="btn btn-sm" onClick={() => act(p.id, "approve")}>Approve</button> <button className="btn btn-secondary btn-sm" onClick={() => act(p.id, "reject")}>Reject</button></>}
        </span>,
      ])} />
      <p className="faint">Your bank details and the payment methods are edited in the admin panel under Bank transfer methods.</p>
    </>
  );
}

function Notify() {
  const toast = useToast();
  const [f, setF] = useState({ audience: "all", emails: "", title: "", message: "", level: "info", link: "", send_email: false });
  const [busy, setBusy] = useState(false);
  const [n, setN] = useState(0);
  const sent = useList(() => operator.broadcasts(), [n]);
  const set = (k: string, v: any) => setF((x) => ({ ...x, [k]: v }));
  return (
    <div className="ops-two">
      <form className="card card-pad" onSubmit={async (e) => {
        e.preventDefault();
        if (!window.confirm("Send this now?")) return;
        setBusy(true);
        try {
          const r = await operator.notify(f);
          toast(`Sent to ${r.people} ${r.people === 1 ? "person" : "people"}${r.bells ? `, ${r.bells} bell notification${r.bells === 1 ? "" : "s"}` : ""}${f.send_email ? `, ${r.emailed} e-mailed${r.email_failed ? `, ${r.email_failed} failed` : ""}` : ""}.`, "success");
          setF({ ...f, title: "", message: "", link: "" }); setN((x) => x + 1);
        } catch (err) { toast(err instanceof Error ? err.message : "Could not send", "error"); } finally { setBusy(false); }
      }}>
        <h2 style={{ marginTop: 0 }}>New notification</h2>
        <div className="form-field"><label>Send to</label>
          <select className="input" value={f.audience} onChange={(e) => set("audience", e.target.value)}>
            <option value="all">Every active customer</option><option value="owners">Workspace owners only</option><option value="staff">Platform staff only</option><option value="people">Specific people…</option>
          </select></div>
        {f.audience === "people" && <div className="form-field"><label>E-mail addresses</label><textarea className="input" rows={2} value={f.emails} onChange={(e) => set("emails", e.target.value)} placeholder="one@example.com, two@example.com" /></div>}
        <div className="form-field"><label>Title</label><input className="input" required maxLength={200} value={f.title} onChange={(e) => set("title", e.target.value)} placeholder="Scheduled maintenance tonight at 02:00 UTC" /></div>
        <div className="form-field"><label>Message <span className="faint">(optional)</span></label><textarea className="input" rows={3} value={f.message} onChange={(e) => set("message", e.target.value)} placeholder="Apps stay online; deployments are paused for about 10 minutes." /></div>
        <div style={{ display: "flex", gap: 12 }}>
          <div className="form-field" style={{ flex: 1 }}><label>Importance</label><select className="input" value={f.level} onChange={(e) => set("level", e.target.value)}><option value="info">Information</option><option value="warning">Warning</option><option value="critical">Critical</option></select></div>
          <div className="form-field" style={{ flex: 2 }}><label>Link <span className="faint">(optional)</span></label><input className="input" value={f.link} onChange={(e) => set("link", e.target.value)} placeholder="/help or https://status.example.com" /></div>
        </div>
        <label className="check-row" style={{ margin: "6px 0 14px" }}><input type="checkbox" checked={f.send_email} onChange={(e) => set("send_email", e.target.checked)} /> Also send it by e-mail</label>
        <p className="faint">The bell notification appears on every project the people own or belong to. People without a project get only the e-mail.</p>
        <button className="btn" disabled={busy || !f.title.trim()}>{busy ? "Sending…" : "Send"}</button>
      </form>
      <div>
        <h2 style={{ marginTop: 0 }}>Sent</h2>
        <Table head={["When", "Message", "To", "Result"]} rows={(sent ?? []).map((b) => [
          <>{ago(b.when)}<div className="faint">{b.by}</div></>,
          <><span className={`pill pill-${b.level === "critical" ? "danger" : b.level === "warning" ? "warning" : "success"}`}>{b.level}</span> <strong>{b.title}</strong>{b.body && <div className="faint">{b.body.slice(0, 80)}</div>}</>,
          <>{b.people}<div className="faint">{b.audience}</div></>, <>{b.bells} bells{b.emailed || b.email_failed ? <div className="faint">{b.emailed} e-mailed{b.email_failed ? `, ${b.email_failed} failed` : ""}</div> : null}</>,
        ])} />
      </div>
    </div>
  );
}

function Invoices() {
  const toast = useToast();
  const [status, setStatus] = useState("");
  const [q, setQ] = useState("");
  const [days, setDays] = useState(0);
  const [data, setData] = useState<{ results: any[]; paid_cents: number } | null>(null);
  const [n, setN] = useState(0);
  const [form, setForm] = useState<null | { customer: string; title: string; note: string; due_date: string; send: boolean; lines: { description: string; quantity: string; unit_price: string }[] }>(null);
  useEffect(() => { operator.invoices({ status, q, days }).then(setData).catch(() => setData({ results: [], paid_cents: 0 })); }, [status, q, days, n]);
  return (
    <>
      <div className="inbox-tools">
        <SearchBox value={q} onChange={setQ} placeholder="Search customer, project or number…" />
        <select className="input" aria-label="Status" value={status} onChange={(e) => setStatus(e.target.value)} style={{ maxWidth: 150 }}><option value="">Any status</option><option value="paid">Paid</option><option value="pending">Pending</option><option value="failed">Failed</option><option value="void">Cancelled</option></select>
        <select className="input" aria-label="Date" value={days} onChange={(e) => setDays(Number(e.target.value))} style={{ maxWidth: 150 }}><option value={0}>Any date</option><option value={30}>Last 30 days</option><option value={90}>Last 90 days</option><option value={365}>Last year</option></select>
        <div className="card ops-kpi" style={{ padding: "8px 14px" }}><div className="stat-tile-label">Paid in this view</div><strong>{money(data?.paid_cents ?? 0)}</strong></div>
        <button className="btn btn-secondary btn-sm" onClick={async () => { try { await downloadFile(`/operator/invoices/export/?status=${status}&q=${encodeURIComponent(q)}&days=${days}`, "invoices.csv"); } catch { toast("Could not export", "error"); } }}>Export CSV</button>
        <button className="btn btn-sm" onClick={() => setForm({ customer: "", title: "", note: "", due_date: "", send: true, lines: [{ description: "", quantity: "1", unit_price: "" }] })}>Create an invoice</button>
      </div>
      <Table head={["Invoice", "Customer", "For", "Paid with", "Amount", "Status"]} rows={(data?.results ?? []).map((r) => [
        <><code>{r.number}</code><div className="faint">{new Date(r.date).toLocaleDateString()}</div></>, r.customer || "—", r.for || "—", r.paid_with || "—", money(r.amount_cents),
        <span className={`pill pill-${r.status === "paid" ? "success" : r.status === "failed" || r.status === "void" ? "danger" : "warning"}`}>{r.status}</span>,
      ])} />
      {form && (
        <Drawer title="Create an invoice" sub="Written by you for one customer. They get the PDF by e-mail." onClose={() => setForm(null)}>
          <form onSubmit={async (e) => {
            e.preventDefault();
            try { const r = await operator.createInvoice({ ...form, lines: form.lines.map((l) => ({ description: l.description, quantity: Number(l.quantity), unit_price: l.unit_price })) }); toast(`Created ${r.number} for ${money(r.amount_cents)}${r.sent ? " and sent it" : ""}.`, "success"); setForm(null); setN((x) => x + 1); }
            catch (err) { toast(err instanceof Error ? err.message : "Could not create it", "error"); }
          }}>
            <div className="form-field"><label>Customer e-mail</label><input className="input" required type="email" value={form.customer} onChange={(e) => setForm({ ...form, customer: e.target.value })} placeholder="the e-mail they sign in with" /></div>
            <div className="form-field"><label>Title</label><input className="input" required maxLength={140} value={form.title} onChange={(e) => setForm({ ...form, title: e.target.value })} placeholder="Odoo setup and training" /></div>
            <h3>Lines</h3>
            {form.lines.map((l, i) => (
              <div key={i} className="invoice-line">
                <input className="input" required placeholder="Description" value={l.description} onChange={(e) => setForm({ ...form, lines: form.lines.map((x, j) => (j === i ? { ...x, description: e.target.value } : x)) })} />
                <input className="input" required type="number" min="0.01" step="0.01" placeholder="Qty" value={l.quantity} onChange={(e) => setForm({ ...form, lines: form.lines.map((x, j) => (j === i ? { ...x, quantity: e.target.value } : x)) })} />
                <input className="input" required type="number" min="0" step="0.01" placeholder="Price" value={l.unit_price} onChange={(e) => setForm({ ...form, lines: form.lines.map((x, j) => (j === i ? { ...x, unit_price: e.target.value } : x)) })} />
                {form.lines.length > 1 && <button type="button" className="btn btn-ghost btn-sm" aria-label="Remove line" onClick={() => setForm({ ...form, lines: form.lines.filter((_, j) => j !== i) })}>×</button>}
              </div>
            ))}
            <button type="button" className="btn btn-secondary btn-sm" onClick={() => setForm({ ...form, lines: [...form.lines, { description: "", quantity: "1", unit_price: "" }] })}>Add a line</button>
            <p><strong>Total: {money(Math.round(form.lines.reduce((s, l) => s + (Number(l.quantity) || 0) * (Number(l.unit_price) || 0), 0) * 100))}</strong></p>
            <div className="form-field"><label>Due date <span className="faint">(optional; reminders follow it)</span></label><input className="input" type="date" value={form.due_date} onChange={(e) => setForm({ ...form, due_date: e.target.value })} /></div>
            <div className="form-field"><label>Note <span className="faint">(payment terms, bank reference)</span></label><textarea className="input" rows={3} value={form.note} onChange={(e) => setForm({ ...form, note: e.target.value })} /></div>
            <label className="check-row"><input type="checkbox" checked={form.send} onChange={(e) => setForm({ ...form, send: e.target.checked })} /> E-mail it to the customer now</label>
            <p><button className="btn">Create invoice</button></p>
          </form>
        </Drawer>
      )}
    </>
  );
}

function BackupRequests() {
  const toast = useToast();
  const [status, setStatus] = useState("pending");
  const [n, setN] = useState(0);
  const rows = useList(() => operator.backupRequests(status), [status, n]);
  const act = async (id: string, action: "grant" | "decline") => {
    const reply = window.prompt(action === "grant" ? "A note for the customer (optional):" : "Why? The customer will read this.", "");
    if (reply === null) return;
    try { await operator.replyBackupRequest(id, action, reply); toast(action === "grant" ? "Access given for 30 days. They were told." : "Declined. They were told.", "success"); setN((x) => x + 1); } catch (e) { toast(e instanceof Error ? e.message : "Failed", "error"); }
  };
  return (
    <>
      <Note title="Backups of a project can be hidden">When a project's backups are hidden from its team (a switch on the project in the admin panel), customers see how backups are kept and can send a request. You answer here. Granting gives that person every backup of the project for 30 days.</Note>
      <div className="view-toggle" role="group" aria-label="Request status" style={{ marginBottom: 14 }}>{[["pending", "Waiting"], ["granted", "Granted"], ["declined", "Declined"], ["", "All"]].map(([k, l]) => <button key={k} type="button" className={status === k ? "active" : ""} onClick={() => setStatus(k)}>{l}</button>)}</div>
      <Table head={["When", "Project", "Asked by", "Message", "Status", ""]} rows={(rows ?? []).map((r) => [
        ago(r.when), <strong>{r.project}</strong>, r.by, r.message || "—",
        <><span className={`pill pill-${r.status === "granted" ? "success" : r.status === "pending" ? "warning" : "danger"}`}>{r.status}</span>{r.reply && <div className="faint">{r.reply.slice(0, 70)}</div>}</>,
        r.status === "pending" ? <span style={{ whiteSpace: "nowrap" }}><button className="btn btn-sm" onClick={() => act(r.id, "grant")}>Give access</button> <button className="btn btn-secondary btn-sm" onClick={() => act(r.id, "decline")}>Decline</button></span> : "",
      ])} />
    </>
  );
}

function Chart({ points, valueKey, max, unit, color }: { points: any[]; valueKey: string; max: number; unit: string; color: string }) {
  if (points.length < 2) return <div className="chart-empty faint">Not enough samples yet</div>;
  const W = 520, H = 110, top = Math.max(max, 1);
  const xs = (i: number) => (i / (points.length - 1)) * W;
  const ys = (v: number) => H - Math.min(v / top, 1) * (H - 8) - 4;
  const d = points.map((p, i) => `${i ? "L" : "M"}${xs(i).toFixed(1)},${ys(p[valueKey]).toFixed(1)}`).join(" ");
  const last = points[points.length - 1][valueKey];
  return (
    <svg viewBox={`0 0 ${W} ${H}`} className="chart" role="img" aria-label={`${unit} over time, now ${Math.round(last)}`}>
      <path d={`${d} L${W},${H} L0,${H} Z`} fill={color} opacity="0.18" /><path d={d} fill="none" stroke={color} strokeWidth="2.5" />
    </svg>
  );
}

function Infrastructure() {
  const [range, setRange] = useState("24h");
  const [d, setD] = useState<any>(null);
  useEffect(() => { setD(null); operator.infrastructure(range).then(setD).catch(() => setD({ regions: [], series: [], cloud_accounts: [], dns: null })); }, [range]);
  if (!d) return <p className="muted">Loading…</p>;
  return (
    <>
      <div className="view-toggle" role="group" aria-label="Range" style={{ marginBottom: 14 }}>{["1h", "6h", "24h", "3d", "7d"].map((r) => <button key={r} type="button" className={range === r ? "active" : ""} onClick={() => setRange(r)}>{r === "3d" ? "3 days" : r === "7d" ? "7 days" : r.replace("h", " hour" + (r === "1h" ? "" : "s"))}</button>)}</div>
      {d.series.length === 0 && <p className="muted">No active servers.</p>}
      {d.series.map((s: any) => (
        <div key={s.id} className="card card-pad" style={{ marginBottom: 14 }}>
          <h3 style={{ marginTop: 0 }}>{s.name} <span className="faint" style={{ fontWeight: 500 }}>{s.cpus} cores · {(s.ram_mb / 1024).toFixed(1)} GB RAM</span></h3>
          <div className="ops-two">
            <div><div className="stat-tile-label">CPU used by customer apps (cores x 100%)</div><Chart points={s.points} valueKey="cpu" max={s.cpus * 100} unit="CPU" color="var(--brand)" /></div>
            <div><div className="stat-tile-label">Memory used by customer apps (MB)</div><Chart points={s.points} valueKey="ram_mb" max={s.ram_mb} unit="memory" color="var(--success)" /></div>
            {([["cpu", "CPU"], ["ram", "Memory"], ["disk", "Disk"]] as const).map(([k, l]) => (
              <div key={k}><div className="stat-tile-label">{l} of the whole server{s.load?.length ? `: ${Math.round(s.load[s.load.length - 1][k])}%` : ""}</div><Chart points={s.load ?? []} valueKey={k} max={100} unit={`${l} percent`} color="var(--brand)" /></div>
            ))}
          </div>
        </div>
      ))}
      <h3>Regions</h3>
      <p className="muted">What customers can choose, who serves it, and what runs there.</p>
      <Table head={["Region", "Provider", "Servers", "Apps", "Price adjustment", "Customers"]} rows={d.regions.map((r: any) => [
        <><strong>{r.label}</strong> <code>{r.code}</code>{r.problem && <div className="faint" style={{ color: "var(--danger)" }}>{r.problem}</div>}</>, r.provider || "—", r.servers, r.environments, r.adjustment_cents ? money(r.adjustment_cents) + "/mo" : "none",
        <span className={`pill pill-${r.active && r.provider ? "success" : "danger"}`}>{r.active && r.provider ? "can pick" : "hidden"}</span>,
      ])} />
      <h3>Cloud accounts</h3>
      <Table head={["Account", "Provider", "Active", "Key set"]} rows={d.cloud_accounts.map((a: any) => [<strong>{a.name}</strong>, a.provider, a.active ? "yes" : "no", a.has_token ? "yes" : "no"])} />
      <h3>Extra backup storages</h3>
      {d.storages?.length ? <Table head={["Storage", "Type", "Copies", "State"]} rows={d.storages.map((b: any) => [<strong>{b.name}</strong>, b.kind, b.copies, b.last_error ? <span style={{ color: "var(--danger)" }}>{b.last_error}</span> : !b.active ? "off" : b.last_ok_at ? `worked ${ago(b.last_ok_at)}` : "not used yet"])} /> : <p className="muted">None. <a href={adminUrl("/admin/infrastructure/backupstorage/")} target="_blank" rel="noreferrer">Add one</a> so that backups survive the loss of this server.</p>}
      <h3>DNS</h3>
      {d.dns ? <><p>{d.dns.provider} for <code>{d.dns.zone || "(no domain yet)"}</code>: {d.dns.enabled ? "on" : "off"}{d.dns.last_error ? <span style={{ color: "var(--danger)" }}> · last error: {d.dns.last_error}</span> : null}</p><Dns /></> : <p className="muted">Not set up. Project addresses on their own servers are not created automatically.</p>}
    </>
  );
}

function Dns() {
  const toast = useToast();
  const rows = useList(() => operator.dnsRecords(), []);
  const act = async (action: "test" | "sync") => { try { toast((await operator.dnsAction(action)).message, "success"); } catch (e) { toast(e instanceof Error ? e.message : "It did not work", "error"); } };
  return (
    <>
      <div className="drawer-actions"><button className="btn btn-secondary btn-sm" onClick={() => act("test")}>Test</button><button className="btn btn-secondary btn-sm" onClick={() => act("sync")}>Sync every address</button></div>
      {!!rows?.length && <Table head={["Address", "Points to", "Project"]} rows={rows.map((r) => [<code>{r.name}</code>, r.ip, r.project || "—"])} />}
    </>
  );
}

function Contact() {
  const toast = useToast();
  const [status, setStatus] = useState("open");
  const [open, setOpen] = useState<any>(null);
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [n, setN] = useState(0);
  const rows = useList(() => operator.contactMessages(status), [status, n]);
  const answer = async (body: string) => {
    setBusy(true);
    try { await operator.answerContact(open.id, body); toast(body ? `Sent to ${open.email}.` : "Filed.", "success"); setOpen(null); setText(""); setN((x) => x + 1); } catch (e) { toast(e instanceof Error ? e.message : "It did not work", "error"); } finally { setBusy(false); }
  };
  return (
    <>
      <div className="view-toggle" role="group" aria-label="Message status" style={{ marginBottom: 14 }}>{[["open", "Waiting"], ["all", "All"]].map(([k, l]) => <button key={k} type="button" className={status === k ? "active" : ""} onClick={() => setStatus(k)}>{l}</button>)}</div>
      <Table head={["When", "From", "Message", ""]} rows={(rows ?? []).map((m) => [ago(m.when), <><strong>{m.name}</strong><div className="faint">{m.email}</div></>, m.message.slice(0, 140), <button className="btn btn-secondary btn-sm" onClick={() => { setText(""); setOpen(m); }}>{m.handled_at ? "Read" : "Answer"}</button>])} />
      {open && (
        <Drawer title={open.name} sub={open.email} onClose={() => setOpen(null)}>
          <div className="bubble" style={{ whiteSpace: "pre-wrap" }}>{open.message}</div>
          <textarea className="input" rows={6} style={{ marginTop: 12 }} aria-label="Answer" value={text} onChange={(e) => setText(e.target.value)} placeholder="Write an answer. It is sent by e-mail, with their message below it." />
          <div className="drawer-actions"><button className="btn btn-sm" disabled={busy || !text.trim()} onClick={() => answer(text.trim())}>Send</button>{!open.handled_at && <button className="btn btn-secondary btn-sm" disabled={busy} onClick={() => answer("")}>File without an answer</button>}</div>
        </Drawer>
      )}
    </>
  );
}

function Logs() {
  const [process, setProcess] = useState("");
  const [level, setLevel] = useState("");
  const [q, setQ] = useState("");
  const [rows, setRows] = useState<any[] | null>(null);
  const [problem, setProblem] = useState("");
  const [n, setN] = useState(0);
  useEffect(() => { operator.logs({ process, level, q }).then((r) => { setRows(r.results); setProblem(""); }).catch((e) => { setRows([]); setProblem(e instanceof Error ? e.message : "Not available"); }); }, [process, level, q, n]);
  return (
    <>
      <Note title="What the platform itself is doing">The newest lines of the web server, the workers, the scheduler and the shell, newest first. Passwords and tokens are blanked. Logs of a customer's app are on that project.</Note>
      <div className="deploy-tools">
        <select className="input" aria-label="Part" value={process} onChange={(e) => setProcess(e.target.value)}>{[["", "Every part"], ["web", "Web"], ["worker", "Worker"], ["console-worker", "Console worker"], ["scheduler", "Scheduler"], ["shell", "Shell"]].map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select>
        <select className="input" aria-label="Level" value={level} onChange={(e) => setLevel(e.target.value)}>{[["", "Every level"], ["warning", "Warnings and errors"], ["error", "Errors"]].map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select>
        <input className="input" type="search" aria-label="Search the logs" placeholder="Search" value={q} onChange={(e) => setQ(e.target.value)} />
        <button className="btn btn-secondary btn-sm" onClick={() => setN(n + 1)}>Refresh</button>
      </div>
      {problem && <p className="error-text">{problem}</p>}
      {rows?.length === 0 && !problem && <p className="muted">Nothing here.</p>}
      {!!rows?.length && <div className="platform-logs">{rows.map((r, i) => <div key={i} className={`log-${r.level}`}><span className="faint">{new Date(r.t * 1000).toLocaleString()} {r.process} {r.logger}</span><pre>{r.text}</pre></div>)}</div>}
    </>
  );
}

function Support() {
  const toast = useToast();
  const [status, setStatus] = useState("open");
  const [open, setOpen] = useState<string | null>(null);
  const [t, setT] = useState<any>(null);
  const [reply, setReply] = useState("");
  const [n, setN] = useState(0);
  const rows = useList(() => operator.tickets(status), [status, n]);
  useEffect(() => { if (open) operator.ticket(open).then(setT).catch(() => setT(null)); else setT(null); }, [open, n]);
  const [mine, setMine] = useState(false);
  const assign = async (who: string) => {
    try { await operator.assignTicket(open!, who); toast(who ? "Assigned." : "Unassigned.", "success"); setN((x) => x + 1); } catch (e) { toast(e instanceof Error ? e.message : "Could not assign", "error"); }
  };
  const note = async () => {
    try { await operator.replyTicket(open!, reply, false, true); toast("Note saved. The customer cannot see it.", "success"); setReply(""); setN((x) => x + 1); } catch (e) { toast(e instanceof Error ? e.message : "Could not save the note", "error"); }
  };
  const send = async (close: boolean) => {
    try { await operator.replyTicket(open!, reply, close); toast(close ? "Replied and closed." : "Replied.", "success"); setReply(""); setN((x) => x + 1); } catch (e) { toast(e instanceof Error ? e.message : "Could not reply", "error"); }
  };
  return (
    <>
      <div className="view-toggle" role="group" aria-label="Ticket status" style={{ marginBottom: 14 }}>{[["open", "Open"], ["answered", "Answered"], ["closed", "Closed"], ["", "All"]].map(([k, l]) => <button key={k} type="button" className={status === k ? "active" : ""} onClick={() => setStatus(k)}>{l}</button>)}</div>
      <label className="check-row" style={{ marginBottom: 10 }}><input type="checkbox" checked={mine} onChange={(e) => setMine(e.target.checked)} /> Only tickets nobody has taken yet</label>
      <Table head={["Ticket", "Customer", "Project", "Priority", "Taken by", "Status", "Updated", ""]} rows={(rows ?? []).filter((r) => !mine || !r.assigned_to).map((r) => [
        <strong>{r.subject}</strong>, r.customer, r.project || "—", r.priority, r.assigned_to || <span className="faint">nobody</span>, <span className={`pill pill-${r.status === "open" ? "warning" : r.status === "closed" ? "neutral" : "success"}`}>{r.status}</span>, ago(r.updated),
        <><button className="btn btn-secondary btn-sm" onClick={() => setOpen(r.id)}>Open</button>{r.rating ? <span className="faint"> {r.rating}/5</span> : null}</>,
      ])} />
      {open && (
        <Drawer title={t?.subject ?? "Ticket"} sub={t ? `${t.customer}${t.project ? ` · ${t.project}` : ""} · ${t.status}${t.rating ? ` · rated ${t.rating}/5` : ""}` : ""} onClose={() => setOpen(null)}>
          {!t ? <p className="muted">Loading…</p> : (
            <>
              <div className="thread">{t.messages.map((m: any, i: number) => <div key={i} className={`bubble${m.from_staff ? " staff" : ""}`} style={m.internal ? { borderStyle: "dashed" } : undefined}><div className="faint">{m.internal ? "Internal note (staff only)" : m.from_staff ? "Support" : m.who} · {ago(m.when)}</div><div style={{ whiteSpace: "pre-wrap" }}>{m.body}</div></div>)}</div>
              <p className="faint" style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}>Taken by: <strong>{t.assigned_to || "nobody"}</strong>
                <button className="btn btn-secondary btn-sm" type="button" onClick={() => assign("me")}>Take it</button>
                {t.assigned_to && <button className="btn btn-secondary btn-sm" type="button" onClick={() => assign("")}>Release</button>}</p>
              {t.rating_comment && <p className="faint">Customer said: “{t.rating_comment}”</p>}
              <textarea className="input" rows={4} value={reply} onChange={(e) => setReply(e.target.value)} placeholder="Write a reply. The customer gets it by e-mail." />
              <div className="drawer-actions"><button className="btn btn-sm" disabled={!reply.trim()} onClick={() => send(false)}>Reply</button><button className="btn btn-secondary btn-sm" disabled={!reply.trim()} onClick={() => send(true)}>Reply and close</button><button className="btn btn-secondary btn-sm" disabled={!reply.trim()} onClick={note} title="Saved for staff only. The customer is not told.">Save as internal note</button></div>
            </>
          )}
        </Drawer>
      )}
    </>
  );
}

function Overview() {
  const toast = useToast();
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
        <button type="button" className="btn btn-secondary btn-sm" style={{ marginRight: 8 }} onClick={async () => { try { const r = await operator.testEmail(); toast(r.message, r.sent ? "success" : "info"); } catch (e) { toast(e instanceof Error ? e.message : "Sending failed", "error"); } }}>Send a test email to me</button>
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

function Users({ openUser }: { openUser: (id: string) => void }) {
  const [q, setQ] = useState("");
  const rows = useList(() => operator.users(q), [q]);
  return (
    <>
      <SearchBox value={q} onChange={setQ} placeholder="Search by email…" />
      <Table head={["User", "Workspace", "Projects", "Joined", "Last sign-in", ""]} rows={(rows ?? []).map((u) => [
        <><strong>{u.email}</strong>{u.is_staff && <span className="pill pill-info" style={{ marginLeft: 8 }}>staff</span>}{!u.is_active && <span className="pill pill-danger" style={{ marginLeft: 8 }}>off</span>}</>,
        u.workspace || "—", u.projects, ago(u.joined), ago(u.last_login),
        <button className="btn btn-secondary btn-sm" onClick={() => openUser(u.id)}>Open</button>,
      ])} />
    </>
  );
}

function Projects({ openProject }: { openProject: (id: string) => void }) {
  const [status, setStatus] = useState("");
  const [q, setQ] = useState("");
  const rows = useList(() => operator.projects(status, q), [status, q]);
  const filters = [["", "All"], ["active", "Paid"], ["trialing", "On trial"], ["awaiting_payment", "Not paid yet"], ["past_due", "Payment failed"], ["suspended", "Stopped"]];
  return (
    <>
      <div className="inbox-tools">
        <SearchBox value={q} onChange={setQ} placeholder="Search projects…" />
        <div className="view-toggle" role="group" aria-label="Filter by billing">
          {filters.map(([k, l]) => <button key={k} type="button" className={status === k ? "active" : ""} onClick={() => setStatus(k)}>{l}</button>)}
        </div>
      </div>
      <Table head={["Project", "Owner", "Status", "Plan", "Per month", "Server", ""]} rows={(rows ?? []).map((p) => [
        <><strong>{p.name}</strong><div className="faint">{p.stack}{p.version ? ` ${p.version}` : ""}{p.edition === "enterprise" ? " · Enterprise" : ""}</div></>,
        p.owner, <span className={`pill pill-${p.status === "active" ? "success" : p.status === "trialing" ? "info" : "warning"}`}>{p.status || "—"}</span>, p.plan || "—", money(p.price_cents), p.server || "—",
        <button className="btn btn-secondary btn-sm" onClick={() => openProject(p.id)}>Manage</button>,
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
  const toast = useToast();
  const [n, setN] = useState(0);
  const rows = useList(() => operator.servers(), [n]);
  const [regions, setRegions] = useState<any[]>([]);
  useEffect(() => { operator.infrastructure("1h").then((d) => setRegions(d.regions)).catch(() => {}); }, []);
  const act = async (what: () => Promise<{ message: string }>) => { try { toast((await what()).message, "success"); } catch (e) { toast(e instanceof Error ? e.message : "It did not work", "error"); } setN((x) => x + 1); };
  const power = async (s: any, on: boolean, force = false): Promise<void> => {
    if (!on && !force && !window.confirm(`Switch ${s.name} off at the provider? The provider goes on charging for it.`)) return;
    try { await operator.serverPower(s.id, on, force); toast(on ? "Starting. It can take a minute." : "Switching off.", "success"); setN((x) => x + 1); }
    catch (e) {
      const text = e instanceof Error ? e.message : "It did not work";
      if (!on && !force && s.environments && window.confirm(`${text}\n\nSwitch it off anyway?`)) return power(s, on, true);
      toast(text, "error");
    }
  };
  return (
    <>
      <Note title="The machines that run your customers' apps">Add servers, take snapshots and create cloud servers in the admin panel. This list shows what is promised to customers against what is installed.</Note>
      <Table head={["Server", "Where", "Status", "RAM promised", "Free disk", "Apps", "Cost", ""]} rows={(rows ?? []).map((s) => [
        <><strong>{s.name}</strong><div className="faint">{s.ip}{s.dedicated ? " · dedicated" : ""}</div></>, <>{s.provider}<select className="input" aria-label={`Region of ${s.name}`} value={s.region} style={{ minWidth: 110, padding: "4px 6px" }} onChange={(e) => act(async () => { await operator.serverRegion(s.id, e.target.value); return { message: "Region saved." }; })}>{!regions.some((r) => r.code === s.region) && <option value={s.region}>{s.region}</option>}{regions.map((r) => <option key={r.code} value={r.code}>{r.label}</option>)}</select></>,
        <><span className={`pill pill-${s.status === "active" ? "success" : "neutral"}`}>{s.status}</span>{s.draining && <span className="pill pill-warning" style={{ marginLeft: 6 }} title="No new environments are placed here">draining</span>}</>,
        <div className="meter" title={`${s.ram_used_pct}% of ${(s.ram_mb / 1024).toFixed(1)} GB`}><div style={{ width: `${s.ram_used_pct}%` }} className={s.ram_used_pct > 85 ? "hot" : ""} /><span>{s.ram_used_pct}%</span></div>,
        `${s.free_disk_gb} of ${s.disk_gb} GB`, s.environments, s.monthly_cost_cents ? money(s.monthly_cost_cents) : "—",
        <div className="drawer-actions" style={{ margin: 0 }}>
          <button className="btn btn-secondary btn-sm" title={s.draining ? "New projects may come here again" : "New projects go to other servers. What runs here stays."} onClick={() => act(() => operator.serverAction(s.id, s.draining ? "resume" : "drain"))}>{s.draining ? "Resume" : "Drain"}</button>
          <button className="btn btn-secondary btn-sm" title="Remove unused images and old build cache" onClick={() => act(() => operator.serverAction(s.id, "clean"))}>Clean</button>
          {s.cloud && <button className="btn btn-secondary btn-sm" onClick={() => power(s, s.status !== "active")}>{s.status === "active" ? "Switch off" : "Switch on"}</button>}
        </div>,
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
  const [projectId, setProjectId] = useState<string | null>(null);
  const [userId, setUserId] = useState<string | null>(null);
  const body = useMemo(() => ({
    overview: <Overview />, infra: <Infrastructure />, users: <Users openUser={setUserId} />, projects: <Projects openProject={setProjectId} />, billing: <Billing />, invoices: <Invoices />,
    backups: <BackupRequests />, payments: <Payments />, servers: <Servers />, support: <Support />, contact: <Contact />, logs: <Logs />, notify: <Notify />, audit: <Audit />, setup: <Setup />,
  })[tab], [tab]);
  return (
    <div className="page">
      <h1>Admin</h1>
      <p className="muted">Everything on the platform: customers, projects, servers and money. Open a user or a project to see everything about it and act on it. Bigger changes are made in the admin panel.</p>
      <div className="tabs" role="tablist" aria-label="Admin sections" style={{ marginTop: 16 }}>
        {TABS.map(([k, l]) => <button key={k} role="tab" aria-selected={tab === k} className={`tab${tab === k ? " active" : ""}`} onClick={() => setTab(k)}>{l}</button>)}
      </div>
      {body}
      {projectId && <ProjectPanel id={projectId} onClose={() => setProjectId(null)} />}
      {userId && <UserPanel id={userId} onClose={() => setUserId(null)} onOpenProject={(id) => { setUserId(null); setProjectId(id); }} />}
    </div>
  );
}
