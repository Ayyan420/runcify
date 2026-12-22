import { Bell, CheckCheck, Inbox } from "lucide-react";
import { useCallback, useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { notifications as notificationsApi } from "../api/endpoints";
import type { AppNotification } from "../api/types";
import { EmptyState } from "../components/EmptyState";

const ago = (iso: string) => {
  const s = Math.max(1, Math.round((Date.now() - new Date(iso).getTime()) / 1000));
  if (s < 3600) return `${Math.max(1, Math.round(s / 60))} min ago`;
  if (s < 86400) return `${Math.round(s / 3600)} h ago`;
  return new Date(iso).toLocaleDateString();
};

/** Every notification in one place: filter by unread or severity, search, open the project, mark read. */
export function InboxPage() {
  const [items, setItems] = useState<AppNotification[] | null>(null);
  const [only, setOnly] = useState<"all" | "unread" | "warning">("all");
  const [q, setQ] = useState("");
  const load = useCallback(() => notificationsApi.list().then((r) => setItems(r.results)).catch(() => setItems([])), []);
  useEffect(() => { load(); }, [load]);

  const shown = useMemo(() => {
    const words = q.toLowerCase().split(/\s+/).filter(Boolean);
    return (items ?? []).filter((n) => (only === "unread" ? !n.read_at : only === "warning" ? n.severity !== "info" : true) && words.every((w) => `${n.title} ${n.message} ${n.project_name}`.toLowerCase().includes(w)));
  }, [items, only, q]);

  return (
    <div className="page">
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "flex-end", gap: 12, flexWrap: "wrap" }}>
        <div>
          <h1>Inbox</h1>
          <p className="muted">Everything that happened to your projects.</p>
        </div>
        <button className="btn btn-secondary btn-sm" onClick={() => notificationsApi.markAllRead().then(load)}><CheckCheck size={14} /> Mark all read</button>
      </div>
      <div className="inbox-tools">
        <input className="input" placeholder="Search notifications…" aria-label="Search notifications" value={q} onChange={(e) => setQ(e.target.value)} />
        <div className="tabs" role="tablist">
          {(["all", "unread", "warning"] as const).map((k) => (
            <button key={k} role="tab" aria-selected={only === k} className={`tab${only === k ? " active" : ""}`} onClick={() => setOnly(k)}>{k === "all" ? "All" : k === "unread" ? "Unread" : "Needs attention"}</button>
          ))}
        </div>
      </div>
      {!items && <p className="muted">Loading…</p>}
      {items && shown.length === 0 && <EmptyState icon={Inbox} title="Nothing here" description={items.length ? "No notification matches your filter." : "You are all caught up."} />}
      <div className="inbox-list">
        {shown.map((n, i) => (
          <Link key={n.id} to={`/projects/${n.project_id}`} className={`card card-link inbox-item enter${n.read_at ? "" : " unread"}`} style={{ ["--i" as string]: Math.min(i, 10) }} onClick={() => !n.read_at && notificationsApi.markRead(n.id).then(load)}>
            <span className={`inbox-sev sev-${n.severity}`}><Bell size={15} /></span>
            <div style={{ flex: 1, minWidth: 0 }}>
              <div className="inbox-title">{n.title}</div>
              {n.message && <div className="muted inbox-msg">{n.message}</div>}
              <div className="faint">{n.project_name} · {ago(n.created_at)}</div>
            </div>
            {!n.read_at && <span className="notif-dot" />}
          </Link>
        ))}
      </div>
    </div>
  );
}
