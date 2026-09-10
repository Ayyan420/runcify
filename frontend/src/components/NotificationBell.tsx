// Real, project-scoped dashboard notifications -- backend/notifications.
// Polls unread count so a backend event (backup failure, trial ending,
// payment failed, deployment failed) shows up here without a page reload.
import { AlertTriangle, Bell, CheckCheck, Info, XCircle } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { notifications as notificationsApi } from "../api/endpoints";
import type { AppNotification } from "../api/types";

const POLL_MS = 30000;

function timeAgo(iso: string): string {
  const seconds = Math.floor((Date.now() - new Date(iso).getTime()) / 1000);
  if (seconds < 60) return "just now";
  const minutes = Math.floor(seconds / 60);
  if (minutes < 60) return `${minutes}m ago`;
  const hours = Math.floor(minutes / 60);
  if (hours < 24) return `${hours}h ago`;
  return `${Math.floor(hours / 24)}d ago`;
}

function SeverityIcon({ severity }: { severity: AppNotification["severity"] }) {
  if (severity === "critical") return <XCircle size={16} className="notif-icon critical" />;
  if (severity === "warning") return <AlertTriangle size={16} className="notif-icon warning" />;
  return <Info size={16} className="notif-icon info" />;
}

export function NotificationBell() {
  const [open, setOpen] = useState(false);
  const [unreadCount, setUnreadCount] = useState(0);
  const [items, setItems] = useState<AppNotification[] | null>(null);
  const [panelPos, setPanelPos] = useState<{ top: number; left: number } | null>(null);
  const containerRef = useRef<HTMLDivElement>(null);
  const triggerRef = useRef<HTMLButtonElement>(null);

  const refreshCount = () => {
    notificationsApi.unreadCount().then((res) => setUnreadCount(res.unread_count)).catch(() => {});
  };

  useEffect(() => {
    refreshCount();
    const interval = setInterval(refreshCount, POLL_MS);
    return () => clearInterval(interval);
  }, []);

  useEffect(() => {
    if (!open) return;
    notificationsApi.list().then((res) => setItems(res.results)).catch(() => setItems([]));
  }, [open]);

  useEffect(() => {
    if (!open) return;
    const onClickOutside = (e: MouseEvent) => {
      if (containerRef.current && !containerRef.current.contains(e.target as Node)) setOpen(false);
    };
    document.addEventListener("mousedown", onClickOutside);
    return () => document.removeEventListener("mousedown", onClickOutside);
  }, [open]);

  const onMarkRead = async (n: AppNotification) => {
    if (n.read_at) return;
    await notificationsApi.markRead(n.id);
    setItems((current) => current?.map((x) => (x.id === n.id ? { ...x, read_at: new Date().toISOString() } : x)) ?? null);
    setUnreadCount((c) => Math.max(0, c - 1));
  };

  const onMarkAllRead = async () => {
    await notificationsApi.markAllRead();
    setItems((current) => current?.map((x) => ({ ...x, read_at: x.read_at ?? new Date().toISOString() })) ?? null);
    setUnreadCount(0);
  };

  const toggleOpen = () => {
    if (!open && triggerRef.current) {
      const rect = triggerRef.current.getBoundingClientRect();
      setPanelPos({ top: rect.bottom + 8, left: rect.left });
    }
    setOpen((v) => !v);
  };

  return (
    <div className="notif-bell-container" ref={containerRef}>
      <button ref={triggerRef} className="notif-bell-trigger" onClick={toggleOpen} title="Notifications">
        <Bell size={16} />
        {unreadCount > 0 && <span className="notif-badge">{unreadCount > 9 ? "9+" : unreadCount}</span>}
      </button>
      {open && panelPos && (
        <div className="notif-panel" style={{ top: panelPos.top, left: panelPos.left }}>
          <div className="notif-panel-header">
            <span>Notifications</span>
            {unreadCount > 0 && (
              <button className="notif-mark-all" onClick={onMarkAllRead}>
                <CheckCheck size={13} />
                Mark all read
              </button>
            )}
          </div>
          {!items ? (
            <div className="notif-empty">Loading…</div>
          ) : items.length === 0 ? (
            <div className="notif-empty">You're all caught up.</div>
          ) : (
            <div className="notif-list">
              {items.map((n) => (
                <Link
                  key={n.id}
                  to={`/projects/${n.project_id}`}
                  className={`notif-item ${n.read_at ? "" : "unread"}`}
                  onClick={() => onMarkRead(n)}
                >
                  <SeverityIcon severity={n.severity} />
                  <div className="notif-item-body">
                    <div className="notif-item-title">{n.title}</div>
                    <div className="notif-item-meta">
                      {n.project_name} · {timeAgo(n.created_at)}
                    </div>
                  </div>
                  {!n.read_at && <span className="notif-dot" />}
                </Link>
              ))}
            </div>
          )}
        </div>
      )}
    </div>
  );
}
