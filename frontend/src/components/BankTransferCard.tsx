import { Landmark } from "lucide-react";
import { useCallback, useEffect, useState, type FormEvent } from "react";
import { bankTransfer, projects as projectsApi } from "../api/endpoints";
import { ApiError } from "../api/client";
import type { ManualMethod, ManualPayment, Project } from "../api/types";
import { useToast } from "../context/ToastContext";

const usd = (cents: number) => `$${(cents / 100).toFixed(2)}`;

export function BankTransferCard() {
  const toast = useToast();
  const [methods, setMethods] = useState<ManualMethod[] | null>(null);
  const [payments, setPayments] = useState<ManualPayment[]>([]);
  const [projects, setProjects] = useState<Project[]>([]);
  const [projectId, setProjectId] = useState("");
  const [months, setMonths] = useState(1);
  const [methodId, setMethodId] = useState("");
  const [reference, setReference] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [amount, setAmount] = useState<number | null>(null);
  const [busy, setBusy] = useState(false);

  const subId = projects.find((p) => p.id === projectId)?.subscription?.id;

  const load = useCallback(() => {
    bankTransfer
      .methods()
      .then((m) => {
        setMethods(m);
        if (m[0]) setMethodId((cur) => cur || m[0].id);
      })
      .catch(() => setMethods([]));
    bankTransfer.mine().then(setPayments).catch(() => setPayments([]));
    projectsApi
      .list()
      .then((r) => {
        setProjects(r.results);
        setProjectId((cur) => cur || r.results[0]?.id || "");
      })
      .catch(() => {});
  }, []);
  useEffect(load, [load]);
  useEffect(() => {
    setAmount(null);
    if (subId) bankTransfer.quote(subId, months).then((q) => setAmount(q.amount_cents)).catch(() => setAmount(null));
  }, [subId, months]);

  // The operator has not enabled bank transfer.
  if (!methods || methods.length === 0) return null;

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (!subId || !file) return;
    const form = new FormData();
    form.set("method", methodId);
    form.set("months", String(months));
    form.set("reference", reference);
    form.set("receipt", file);
    setBusy(true);
    try {
      await bankTransfer.submit(subId, form);
      toast("Receipt sent. We'll confirm it shortly.", "success");
      setFile(null);
      setReference("");
      load();
    } catch (err) {
      toast(err instanceof ApiError ? err.message : "Could not send the receipt.", "error");
    } finally {
      setBusy(false);
    }
  };

  const method = methods.find((m) => m.id === methodId);
  return (
    <div className="card card-pad" style={{ gridColumn: "span 2" }}>
      <h2 style={{ display: "flex", alignItems: "center", gap: 8, marginBottom: 6 }}>
        <Landmark size={17} /> Pay by bank transfer
      </h2>
      <p className="muted" style={{ marginBottom: 14 }}>
        Pay by bank, then upload the receipt. Your project is extended once we confirm it (30 days per month paid).
      </p>
      {method && (
        <div style={{ background: "var(--brand-light)", border: "1px solid var(--border-strong)", borderRadius: 10, padding: 14, marginBottom: 16 }}>
          <strong>1. Send {amount ? usd(amount) : "the amount"} to</strong>
          <pre style={{ whiteSpace: "pre-wrap", margin: "8px 0", fontFamily: "var(--font-mono, monospace)", fontSize: "0.9rem" }}>{method.instructions}</pre>
          <button
            type="button"
            className="btn btn-secondary btn-sm"
            onClick={() => navigator.clipboard?.writeText(method.instructions).then(() => toast("Bank details copied", "success"))}
          >
            Copy details
          </button>
        </div>
      )}
      <strong style={{ display: "block", marginBottom: 8 }}>2. Tell us about the payment</strong>
      <form onSubmit={submit} style={{ display: "grid", gap: 10, gridTemplateColumns: "repeat(auto-fit, minmax(200px, 1fr))" }}>
        <div className="form-field">
          <label>Project</label>
          <select className="input" value={projectId} onChange={(e) => setProjectId(e.target.value)}>
            {projects.map((p) => (
              <option key={p.id} value={p.id}>
                {p.name}
              </option>
            ))}
          </select>
        </div>
        <div className="form-field">
          <label>Months</label>
          <select className="input" value={months} onChange={(e) => setMonths(Number(e.target.value))}>
            {[1, 3, 6, 12].map((m) => (
              <option key={m} value={m}>
                {m}
              </option>
            ))}
          </select>
        </div>
        {methods.length > 1 && (
          <div className="form-field">
            <label>Bank</label>
            <select className="input" value={methodId} onChange={(e) => setMethodId(e.target.value)}>
              {methods.map((m) => (
                <option key={m.id} value={m.id}>
                  {m.title}
                </option>
              ))}
            </select>
          </div>
        )}
        <div className="form-field">
          <label>Transfer reference</label>
          <input className="input" value={reference} onChange={(e) => setReference(e.target.value)} maxLength={120} />
        </div>
        <div className="form-field">
          <label>Receipt (image or PDF, 5 MB)</label>
          <input
            className="input"
            type="file"
            accept="image/jpeg,image/png,image/webp,application/pdf"
            required
            onChange={(e) => setFile(e.target.files?.[0] ?? null)}
          />
        </div>
        <div style={{ alignSelf: "end" }}>
          <button className="btn" type="submit" disabled={busy || !file || !subId}>
            {busy ? "Sending…" : `I paid${amount ? ` ${usd(amount)}` : ""}`}
          </button>
        </div>
      </form>
      {payments.length > 0 && (
        <table>
          <thead>
            <tr>
              <th>Project</th>
              <th>Amount</th>
              <th>Months</th>
              <th>Status</th>
              <th>Date</th>
              <th />
            </tr>
          </thead>
          <tbody>
            {payments.map((p) => (
              <tr key={p.id}>
                <td>{p.project_name}</td>
                <td>{usd(p.amount_cents)}</td>
                <td>{p.months}</td>
                <td>
                  {p.status}
                  {p.reviewer_note ? ` · ${p.reviewer_note}` : ""}
                </td>
                <td className="muted">{new Date(p.created_at).toLocaleDateString()}</td>
                <td>
                  {p.status === "pending" && (
                    <button className="btn btn-secondary btn-sm" onClick={() => bankTransfer.cancel(p.id).then(load)}>
                      Cancel
                    </button>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </div>
  );
}
