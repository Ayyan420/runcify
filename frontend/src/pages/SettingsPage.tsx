import { CreditCard, KeyRound, Receipt, Terminal, Trash2 } from "lucide-react";
import { useEffect, useState, type FormEvent } from "react";
import { auth, billing, sshKeys } from "../api/endpoints";
import type { Invoice, SSHKey } from "../api/types";
import { ApiError } from "../api/client";
import { Breadcrumbs } from "../components/Breadcrumbs";
import { ConfirmDialog } from "../components/ConfirmDialog";
import { EmptyState } from "../components/EmptyState";
import { Skeleton } from "../components/Skeleton";
import { StatusPill } from "../components/StatusPill";
import { useToast } from "../context/ToastContext";

function ChangePasswordCard() {
  const toast = useToast();
  const [current, setCurrent] = useState("");
  const [next, setNext] = useState("");
  const [confirm, setConfirm] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  const onSubmit = async (e: FormEvent) => {
    e.preventDefault();
    setError(null);
    if (next !== confirm) {
      setError("New passwords don't match.");
      return;
    }
    setSubmitting(true);
    try {
      await auth.changePassword(current, next);
      toast("Password changed", "success");
      setCurrent("");
      setNext("");
      setConfirm("");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not change password.");
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="card card-pad">
      <h2 style={{ display: "flex", alignItems: "center", gap: 8, marginBottom: 14 }}>
        <KeyRound size={17} />
        Change password
      </h2>
      <form onSubmit={onSubmit}>
        <div className="form-field">
          <label>Current password</label>
          <input className="input" type="password" required value={current} onChange={(e) => setCurrent(e.target.value)} />
        </div>
        <div className="form-field">
          <label>New password</label>
          <input className="input" type="password" required minLength={8} value={next} onChange={(e) => setNext(e.target.value)} />
        </div>
        <div className="form-field">
          <label>Confirm new password</label>
          <input className="input" type="password" required value={confirm} onChange={(e) => setConfirm(e.target.value)} />
        </div>
        {error && <p className="error-text" style={{ marginBottom: 10 }}>{error}</p>}
        <button className="btn" type="submit" disabled={submitting}>
          {submitting ? "Changing…" : "Change password"}
        </button>
      </form>
    </div>
  );
}

function SSHKeysCard() {
  const toast = useToast();
  const [keys, setKeys] = useState<SSHKey[] | null>(null);
  const [label, setLabel] = useState("");
  const [publicKey, setPublicKey] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [deleteTarget, setDeleteTarget] = useState<SSHKey | null>(null);
  const [deleting, setDeleting] = useState(false);

  const load = () => sshKeys.list().then((res) => setKeys(res.results));

  useEffect(() => {
    load();
  }, []);

  const onSubmit = async (e: FormEvent) => {
    e.preventDefault();
    setError(null);
    setSubmitting(true);
    try {
      await sshKeys.add(label.trim() || "Unnamed key", publicKey.trim());
      setLabel("");
      setPublicKey("");
      toast("SSH key added", "success");
      load();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not add key.");
    } finally {
      setSubmitting(false);
    }
  };

  const remove = async () => {
    if (!deleteTarget) return;
    setDeleting(true);
    try {
      await sshKeys.remove(deleteTarget.id);
      toast("SSH key removed", "success");
      setDeleteTarget(null);
      load();
    } catch (err) {
      toast(err instanceof ApiError ? err.message : "Could not remove key.", "error");
    } finally {
      setDeleting(false);
    }
  };

  return (
    <div className="card card-pad">
      <h2 style={{ display: "flex", alignItems: "center", gap: 8, marginBottom: 6 }}>
        <Terminal size={17} />
        SSH keys
      </h2>
      <p className="muted" style={{ marginBottom: 14 }}>
        Register a public key to get real, full-shell SSH access to environments you're authorized
        for — non-root, no sudo, every session audit-logged.
      </p>

      {!keys ? (
        <Skeleton height={60} />
      ) : keys.length === 0 ? (
        <p className="muted" style={{ marginBottom: 14 }}>
          No SSH keys yet.
        </p>
      ) : (
        <div style={{ marginBottom: 14 }}>
          {keys.map((k) => (
            <div key={k.id} className="ssh-key-row">
              <div>
                <div style={{ fontWeight: 600 }}>{k.label}</div>
                <div className="muted mono" style={{ fontSize: "0.75rem" }}>{k.fingerprint}</div>
              </div>
              <button className="btn-icon btn-ghost" onClick={() => setDeleteTarget(k)} title="Remove key">
                <Trash2 size={15} />
              </button>
            </div>
          ))}
        </div>
      )}

      <form onSubmit={onSubmit}>
        <div className="form-field">
          <label>Label</label>
          <input className="input" placeholder="e.g. work laptop" value={label} onChange={(e) => setLabel(e.target.value)} />
        </div>
        <div className="form-field">
          <label>Public key</label>
          <textarea
            className="input mono"
            rows={3}
            placeholder="ssh-ed25519 AAAA..."
            required
            value={publicKey}
            onChange={(e) => setPublicKey(e.target.value)}
          />
        </div>
        {error && <p className="error-text" style={{ marginBottom: 10 }}>{error}</p>}
        <button className="btn" type="submit" disabled={submitting}>
          {submitting ? "Adding…" : "Add key"}
        </button>
      </form>
      <ConfirmDialog
        open={Boolean(deleteTarget)}
        title="Remove SSH key?"
        description={
          deleteTarget
            ? `"${deleteTarget.label}" (${deleteTarget.fingerprint}) will no longer be able to open a shell session. This can't be undone.`
            : ""
        }
        confirmLabel="Remove key"
        tone="danger"
        busy={deleting}
        onCancel={() => {
          if (!deleting) setDeleteTarget(null);
        }}
        onConfirm={remove}
      />
    </div>
  );
}

function BillingHistoryCard() {
  const [invoices, setInvoices] = useState<Invoice[] | null>(null);

  useEffect(() => {
    billing.listInvoices().then((res) => setInvoices(res.results));
  }, []);

  return (
    <div className="card card-pad" style={{ gridColumn: "span 2" }}>
      <h2 style={{ display: "flex", alignItems: "center", gap: 8, marginBottom: 14 }}>
        <Receipt size={17} />
        Billing history
      </h2>

      {!invoices ? (
        <Skeleton height={80} />
      ) : invoices.length === 0 ? (
        <EmptyState
          icon={CreditCard}
          title="No billing history yet"
          description="Invoices appear here once a project converts from trial to a paid subscription."
        />
      ) : (
        <table>
          <thead>
            <tr>
              <th>Project</th>
              <th>Amount</th>
              <th>Status</th>
              <th>Date</th>
            </tr>
          </thead>
          <tbody>
            {invoices.map((inv) => (
              <tr key={inv.id}>
                <td>{inv.project_name}</td>
                <td>${(inv.amount_cents / 100).toFixed(2)}</td>
                <td><StatusPill status={inv.status === "paid" ? "succeeded" : "failed"} label={inv.status} /></td>
                <td className="muted">{new Date(inv.created_at).toLocaleDateString()}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </div>
  );
}

export function SettingsPage() {
  const [me, setMe] = useState<{ email: string; workspace_name: string | null; email_verified: boolean } | null>(
    null
  );

  useEffect(() => {
    auth.me().then(setMe).catch(() => {});
  }, []);

  return (
    <div className="page" style={{ maxWidth: 1080 }}>
      <Breadcrumbs items={[{ label: "Projects", to: "/dashboard" }, { label: "Settings" }]} />
      <h1 style={{ marginBottom: 24 }}>Settings</h1>

      <div className="settings-grid">
        <div className="settings-row-2col">
          <div className="card card-pad">
            <h2 style={{ marginBottom: 14 }}>Account</h2>
            {me ? (
              <>
                <div className="form-field">
                  <label>Email</label>
                  <div>{me.email}</div>
                </div>
                <div className="form-field">
                  <label>Workspace</label>
                  <div>{me.workspace_name}</div>
                </div>
              </>
            ) : (
              <p className="muted">Loading…</p>
            )}
          </div>

          <ChangePasswordCard />
        </div>

        <SSHKeysCard />
        <BillingHistoryCard />

        <div className="card card-pad">
          <h2 style={{ marginBottom: 6 }}>Team</h2>
          <p className="muted">
            Team members are managed per project, with roles (admin, developer, tester, billing
            viewer). Open a project and use its <strong>Team</strong> tab to invite people —
            they'll only see the project they're invited to.
          </p>
        </div>
      </div>
    </div>
  );
}
