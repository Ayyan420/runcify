// Real, project-scoped dashboard notifications -- backend/notifications.
// Polls unread count so a backend event (backup failure, trial ending,
// payment failed, deployment failed) shows up here without a page reload.
import { AlertTriangle, Bell, CheckCheck, Info, XCircle } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { Link } from "react-router-dom";
import { notifications as notificationsApi } from "../api/endpoints";
import type { AppNotification } from "../api/types";
import { AsyncButton } from "./AsyncButton";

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

// Synthesized two-tone chime via Web Audio API -- no external asset file
// to load/host, works offline, and needs nothing from the backend. Only
// plays on a real increase in unread count (never on first load, so
// opening the dashboard with existing unread notifications doesn't chime).
function playChime() {
  try {
    const AudioCtx = window.AudioContext || (window as unknown as { webkitAudioContext: typeof AudioContext }).webkitAudioContext;
    const ctx = new AudioCtx();
    const now = ctx.currentTime;
    [880, 1320].forEach((freq, i) => {
      const osc = ctx.createOscillator();
      const gain = ctx.createGain();
      osc.type = "sine";
      osc.frequency.value = freq;
      const start = now + i * 0.09;
      gain.gain.setValueAtTime(0, start);
      gain.gain.linearRampToValueAtTime(0.18, start + 0.02);
      gain.gain.exponentialRampToValueAtTime(0.0001, start + 0.32);
      osc.connect(gain).connect(ctx.destination);
      osc.start(start);
      osc.stop(start + 0.34);
    });
    setTimeout(() => ctx.close(), 700);
  } catch {
    // Browsers that block audio without a user gesture, or don't support
    // the Web Audio API at all, just silently get no sound -- the visual
    // badge is still there.
  }
}

export function NotificationBell() {
  const [open, setOpen] = useState(false);
  const [unreadCount, setUnreadCount] = useState(0);
  const [items, setItems] = useState<AppNotification[] | null>(null);
  const [panelPos, setPanelPos] = useState<{ top: number; left: number } | null>(null);
  const containerRef = useRef<HTMLDivElement>(null);
  const triggerRef = useRef<HTMLButtonElement>(null);
  const previousCountRef = useRef<number | null>(null);

  const refreshCount = () => {
    notificationsApi
      .unreadCount()
      .then((res) => {
        const previous = previousCountRef.current;
        if (previous !== null && res.unread_count > previous) playChime();
        previousCountRef.current = res.unread_count;
        setUnreadCount(res.unread_count);
      })
      .catch(() => {});
  };

  useEffect(() => {
    refreshCount();
    const interval = setInterval(refreshCount, POLL_MS);
    return () => clearInterval(interval);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    if (!open) return;
    notificationsApi.list().then((res) => setItems(res.results)).catch(() => setItems([]));
  }, [open]);

  useEffect(() => {
    if (!open) return;
    const onClickOutside = (e: MouseEvent) => {
      const target = e.target as Node;
      if (containerRef.current?.contains(target)) return;
      if (document.querySelector(".notif-panel")?.contains(target)) return;
      setOpen(false);
    };
    document.addEventListener("mousedown", onClickOutside);
    return () => document.removeEventListener("mousedown", onClickOutside);
  }, [open]);

  const onMarkRead = async (n: AppNotification) => {
    if (n.read_at) return;
    await notificationsApi.markRead(n.id);
    setItems((current) => current?.map((x) => (x.id === n.id ? { ...x, read_at: new Date().toISOString() } : x)) ?? null);
    setUnreadCount((c) => {
      const next = Math.max(0, c - 1);
      previousCountRef.current = next;
      return next;
    });
  };

  const onMarkAllRead = async () => {
    await notificationsApi.markAllRead();
    setItems((current) => current?.map((x) => ({ ...x, read_at: x.read_at ?? new Date().toISOString() })) ?? null);
    previousCountRef.current = 0;
    setUnreadCount(0);
  };

  const toggleOpen = () => {
    if (!open && triggerRef.current) {
      const rect = triggerRef.current.getBoundingClientRect();
      setPanelPos({ top: rect.bottom + 8, left: rect.left });
    }
    setOpen((v) => !v);
  };

  const panel = open && panelPos && (
    <div className="notif-panel" style={{ top: panelPos.top, left: panelPos.left }}>
      <div className="notif-panel-header">
        <span>Notifications</span>
        {unreadCount > 0 && (
          <AsyncButton className="notif-mark-all" onClick={onMarkAllRead} pendingLabel="Marking…">
            <CheckCheck size={13} />
            Mark all read
          </AsyncButton>
        )}
      </div>
      {!items ? (
        <div className="notif-empty">Loading…</div>
      ) : items.length === 0 ? (
        <div className="notif-empty">You're all caught up.</div>
      ) : (
        <div className="notif-list">
          <Link to="/inbox" className="notif-see-all">See everything in your inbox</Link>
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
  );

  return (
    <div className="notif-bell-container" ref={containerRef}>
      <button ref={triggerRef} className="notif-bell-trigger" onClick={toggleOpen} title="Notifications">
        <Bell size={16} />
        {unreadCount > 0 && <span className="notif-badge">{unreadCount > 9 ? "9+" : unreadCount}</span>}
      </button>
      {/* Portaled to document.body -- .app-sidebar is `position: sticky`,
          which establishes its own stacking context. A fixed-position
          descendant's z-index is only compared *within* that context, so
          it could still lose to a later sidebar sibling (e.g. the
          project list) despite z-index:200. Rendering outside the
          sidebar's subtree entirely avoids that class of bug altogether. */}
      {panel && createPortal(panel, document.body)}
    </div>
  );
}
