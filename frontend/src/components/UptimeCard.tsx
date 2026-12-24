import { Bell, Trash2 } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { environments as api } from "../api/endpoints";
import { ApiError } from "../api/client";
import type { AlertRule, UptimeSummary } from "../api/types";
import { useToast } from "../context/ToastContext";

const RANGES = ["1h", "24h", "7d", "14d"];
const METRIC_LABEL: Record<string, string> = { down: "Site is down", cpu: "CPU", memory: "Memory", disk: "Disk", response: "Slow answers" };
const START: Record<string, number> = { down: 3, response: 2000 };
const UNIT: Record<string, string> = { down: "failed checks in a row", cpu: "% or more", memory: "% or more", disk: "% or more", response: "ms or more" };

export function UptimeCard({ environmentId }: { environmentId: string }) {
  const toast = useToast();
  const [range, setRange] = useState("24h");
  const [uptime, setUptime] = useState<UptimeSummary | null>(null);
  const [rules, setRules] = useState<AlertRule[]>([]);
  const [metric, setMetric] = useState("cpu");
  const [threshold, setThreshold] = useState(85);

  const load = useCallback(() => {
    api.uptime(environmentId, range).then(setUptime).catch(() => setUptime(null));
    api.alertRules(environmentId).then(setRules).catch(() => setRules([]));
  }, [environmentId, range]);
  useEffect(load, [load]);

  const save = async () => {
    try {
      await api.saveAlertRule(environmentId, { metric, threshold });
      toast("Alert saved", "success");
      load();
    } catch (err) {
      toast(err instanceof ApiError ? err.message : "Could not save the alert.", "error");
    }
  };

  return (
    <div className="card card-pad" style={{ marginTop: 16 }}>
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 12 }}>
        <h2>Uptime and alerts</h2>
        <select className="input" aria-label="Time range" style={{ width: "auto" }} value={range} onChange={(e) => setRange(e.target.value)}>
          {RANGES.map((r) => <option key={r}>{r}</option>)}
        </select>
      </div>

      {!uptime || uptime.checks === 0 ? (
        <p className="muted">No checks yet. The site is probed every 5 minutes once it is running and has a domain.</p>
      ) : (
        <>
          <div style={{ display: "flex", gap: 24, marginBottom: 10 }}>
            <div><div style={{ fontSize: "1.6rem", fontWeight: 700 }}>{uptime.uptime_percent}%</div><div className="muted">uptime</div></div>
            <div><div style={{ fontSize: "1.6rem", fontWeight: 700 }}>{uptime.avg_response_ms ?? "-"} ms</div><div className="muted">average response</div></div>
            <div><div style={{ fontSize: "1.6rem", fontWeight: 700 }}>{uptime.checks}</div><div className="muted">checks</div></div>
          </div>
          <div style={{ display: "flex", gap: 2, height: 28 }} aria-label="Uptime history">
            {uptime.buckets.map((b) => (
              <div key={b.at} title={`${new Date(b.at).toLocaleString()} · ${b.ok ? "up" : "down"} · ${b.ms} ms`}
                style={{ flex: 1, borderRadius: 2, background: b.ok ? "var(--success, #22c55e)" : "var(--danger, #ef4444)" }} />
            ))}
          </div>
        </>
      )}

      <h3 style={{ display: "flex", gap: 6, alignItems: "center", margin: "20px 0 8px" }}><Bell size={15} /> Alerts</h3>
      <p className="muted" style={{ marginBottom: 10 }}>You are told in the notification bell, once per incident, and again when it recovers. A down alert is on by default (3 failed checks).</p>
      {rules.map((r) => (
        <div key={r.id} style={{ display: "flex", gap: 10, alignItems: "center", marginBottom: 6 }}>
          <span>{METRIC_LABEL[r.metric]} at {r.threshold} {UNIT[r.metric]}</span>
          {r.firing && <span className="pill pill-failed"><span className="pill-dot" />firing</span>}
          <button className="btn btn-secondary btn-sm" aria-label="Delete alert" onClick={() => api.deleteAlertRule(environmentId, r.id).then(load)}><Trash2 size={13} /></button>
        </div>
      ))}
      <div style={{ display: "flex", gap: 8, marginTop: 10, alignItems: "center" }}>
        <select className="input" aria-label="Alert metric" style={{ width: "auto" }} value={metric} onChange={(e) => { setMetric(e.target.value); setThreshold(START[e.target.value] ?? 85); }}>
          <option value="cpu">CPU</option><option value="memory">Memory</option><option value="disk">Disk</option><option value="response">Slow answers</option><option value="down">Site is down</option>
        </select>
        <input className="input" aria-label="Alert threshold" type="number" min={1} max={metric === "response" ? 30000 : 100} style={{ width: 90 }} value={threshold} onChange={(e) => setThreshold(Number(e.target.value))} />
        <span className="muted">{UNIT[metric]}</span>
        <button className="btn btn-sm" onClick={save}>Save alert</button>
      </div>
    </div>
  );
}
