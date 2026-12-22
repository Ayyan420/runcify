import { Mail } from "lucide-react";
import { useEffect, useState } from "react";
import { notifications } from "../api/endpoints";
import { useToast } from "../context/ToastContext";

type Pref = { kind: string; label: string; email: boolean };

/** Which events are also sent by email. The dashboard bell always shows them. */
export function NotificationPreferencesCard() {
  const toast = useToast();
  const [prefs, setPrefs] = useState<Pref[] | null>(null);

  useEffect(() => {
    notifications.preferences().then(setPrefs).catch(() => setPrefs([]));
  }, []);

  const toggle = async (p: Pref) => {
    const before = prefs;
    setPrefs((cur) => cur && cur.map((x) => (x.kind === p.kind ? { ...x, email: !p.email } : x)));
    try {
      setPrefs(await notifications.setPreference(p.kind, !p.email));
    } catch {
      setPrefs(before);
      toast("Could not save that choice.", "error");
    }
  };

  return (
    <div className="card card-pad">
      <h2 style={{ display: "flex", gap: 8, alignItems: "center" }}><Mail size={18} /> Email notifications</h2>
      <p className="muted" style={{ marginBottom: 12 }}>
        Owners and admins of a project can get these by email. Everything always shows in the bell inside the app. Billing reminders (trial ending, payment overdue) are always emailed to the owner.
      </p>
      {!prefs ? (
        <p className="muted">Loading…</p>
      ) : (
        prefs.map((p) => (
          <label key={p.kind} style={{ display: "flex", alignItems: "center", gap: 10, padding: "6px 0", cursor: "pointer" }}>
            <input type="checkbox" checked={p.email} onChange={() => toggle(p)} />
            <span>{p.label}</span>
          </label>
        ))
      )}
    </div>
  );
}
