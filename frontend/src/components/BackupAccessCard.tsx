import { useCallback, useEffect, useRef, useState, type FormEvent } from "react";
import { Lock } from "lucide-react";
import { ApiError } from "../api/client";
import { environments } from "../api/endpoints";
import { useToast } from "../context/ToastContext";
import { StatusPill } from "./StatusPill";

type Access = Awaited<ReturnType<typeof environments.backupAccess>>;

/** Shown on the Backups tab only when the platform team has hidden this project's backups. */
export function BackupAccessCard({ projectId, onChange }: { projectId: string; onChange?: (level: string) => void }) {
  const toast = useToast();
  const [info, setInfo] = useState<Access | null>(null);
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);

  const onChangeRef = useRef(onChange);
  onChangeRef.current = onChange;

  const load = useCallback(() => {
    environments.backupAccess(projectId).then((a) => { setInfo(a); onChangeRef.current?.(a.level); }).catch(() => {});
  }, [projectId]);

  useEffect(load, [load]);

  if (!info || info.level === "all") return null;
  const waiting = info.requests.some((r) => r.status === "pending");

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    try {
      await environments.requestBackupAccess(projectId, message.trim());
      setMessage("");
      toast("Request sent. We will answer here and by email.", "success");
      load();
    } catch (err) {
      toast(err instanceof ApiError ? err.message : "Could not send the request.", "error");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="card card-pad" style={{ marginBottom: 14 }}>
      <h3 style={{ display: "flex", alignItems: "center", gap: 8, marginBottom: 6 }}>
        <Lock size={16} /> {info.level === "some" ? "Only some backups are open to you" : "Backups of this project are not open to you"}
      </h3>
      <p className="muted" style={{ marginBottom: 12 }}>
        Backups are still being taken automatically. To see, download or restore them, tell the platform team what you need and why.
      </p>
      {!waiting && (
        <form onSubmit={submit} style={{ display: "grid", gap: 8 }}>
          <textarea className="input" rows={3} aria-label="What do you need" placeholder="For example: I need last Tuesday's data back after a bad import."
            value={message} onChange={(e) => setMessage(e.target.value)} required minLength={10} />
          <div><button className="btn" type="submit" disabled={busy || message.trim().length < 10}>{busy ? "Sending…" : "Request access"}</button></div>
        </form>
      )}
      {info.requests.length > 0 && (
        <div style={{ marginTop: 12 }}>
          {info.requests.slice(0, 3).map((r) => (
            <div key={r.id} style={{ borderTop: "1px solid var(--border)", paddingTop: 8, marginTop: 8 }}>
              <StatusPill status={r.status === "granted" ? "success" : r.status === "denied" ? "danger" : "pending"} label={r.status_label} />
              <span className="muted" style={{ marginLeft: 8, fontSize: 13 }}>{new Date(r.created_at).toLocaleDateString()}: {r.message}</span>
              {r.reply && <p style={{ margin: "6px 0 0", fontSize: 14 }}>Reply: {r.reply}</p>}
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
