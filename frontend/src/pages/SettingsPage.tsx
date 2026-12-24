import { Link } from "react-router-dom";
import { CreditCard, KeyRound, Receipt, ShieldCheck, Terminal, Trash2 } from "lucide-react";
import { useEffect, useState, type FormEvent } from "react";
import { auth, billing, sshKeys, twoFactor } from "../api/endpoints";
import type { CustomInvoice, Invoice, SSHKey } from "../api/types";
import { ApiError, downloadFile, setTokens } from "../api/client";
import { Breadcrumbs } from "../components/Breadcrumbs";
import { ConfirmDialog } from "../components/ConfirmDialog";
import { EmptyState } from "../components/EmptyState";
import { BankTransferCard } from "../components/BankTransferCard";
import { NotificationPreferencesCard } from "../components/NotificationPreferencesCard";
import { Skeleton } from "../components/Skeleton";
import { StatusPill } from "../components/StatusPill";
import { useToast } from "../context/ToastContext";

function ProfileCard() {
  const toast = useToast();
  const [first, setFirst] = useState("");
  const [last, setLast] = useState("");
  const [email, setEmail] = useState("");
  const [avatar, setAvatar] = useState("");
  const picture = async (file?: File) => {
    try {
      const res = file ? await auth.setAvatar(file) : await auth.removeAvatar();
      setAvatar(res.avatar);
      window.dispatchEvent(new CustomEvent("profile-changed"));
      toast(file ? "Picture saved" : "Picture removed", "success");
    } catch (err) {
      toast(err instanceof ApiError ? err.message : "Could not save the picture.", "error");
    }
  };
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    auth.me().then((me) => { setAvatar(me.avatar ?? ""); setFirst(me.first_name ?? ""); setLast(me.last_name ?? ""); setEmail(me.email); }).catch(() => {});
  }, []);
  const save = async (e: FormEvent) => {
    e.preventDefault();
    setError(null);
    try {
      await auth.updateProfile(first, last);
      toast("Profile saved", "success");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not save your name.");
    }
  };
  return (
    <div className="card card-pad">
      <h2 style={{ marginBottom: 14 }}>Your profile</h2>
      <div style={{ display: "flex", alignItems: "center", gap: 12, marginBottom: 14, flexWrap: "wrap" }}>
        {avatar ? <img src={avatar} alt="Your picture" width={56} height={56} style={{ borderRadius: 8, border: "1px solid var(--border)" }} /> : <div className="user-avatar" style={{ width: 56, height: 56, fontSize: 18 }}>{(first[0] ?? email[0] ?? "?").toUpperCase()}</div>}
        <label className="btn btn-secondary btn-sm">{avatar ? "Change picture" : "Add a picture"}
          <input type="file" accept="image/png,image/jpeg,image/webp,image/gif" aria-label="Profile picture" style={{ position: "absolute", width: 1, height: 1, opacity: 0 }} onChange={(e) => { const f = e.target.files?.[0]; e.target.value = ""; if (f) picture(f); }} />
        </label>
        {avatar && <button type="button" className="btn btn-ghost btn-sm" onClick={() => picture()}>Remove</button>}
      </div>
      <form onSubmit={save}>
        <div className="form-field"><label>E-mail</label><input className="input" value={email} disabled /></div>
        <div className="form-field"><label>First name</label><input className="input" maxLength={60} value={first} onChange={(e) => setFirst(e.target.value)} /></div>
        <div className="form-field"><label>Last name</label><input className="input" maxLength={60} value={last} onChange={(e) => setLast(e.target.value)} /></div>
        {error && <p className="form-error">{error}</p>}
        <button className="btn btn-primary btn-sm">Save profile</button>
      </form>
    </div>
  );
}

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
      const fresh = await auth.changePassword(current, next);
      setTokens(fresh.access, fresh.refresh);
      toast("Password changed. Every other device is signed out.", "success");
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

function TwoFactorCard() {
  const toast = useToast();
  const [status, setStatus] = useState<{ enabled: boolean; recovery_codes_left: number } | null>(null);
  const [setup, setSetup] = useState<{ secret: string; qr_code: string } | null>(null);
  const [code, setCode] = useState("");
  const [password, setPassword] = useState("");
  const [recovery, setRecovery] = useState<string[] | null>(null);
  const [disabling, setDisabling] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const load = () => twoFactor.status().then(setStatus);
  useEffect(() => {
    load();
  }, []);

  const run = async (fn: () => Promise<void>) => {
    setError(null);
    setBusy(true);
    try {
      await fn();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Something went wrong.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="card card-pad">
      <h2 style={{ display: "flex", alignItems: "center", gap: 8, marginBottom: 6 }}>
        <ShieldCheck size={17} />
        Two-factor sign-in
      </h2>
      <p className="muted" style={{ marginBottom: 14 }}>
        Ask for a code from an authenticator app (Google Authenticator, 1Password, Authy) every time you log in.
      </p>

      {!status ? (
        <Skeleton height={40} />
      ) : recovery ? (
        <div>
          <p style={{ marginBottom: 8 }}>
            Two-factor sign-in is on. Save these recovery codes now. Each works once, and they will not be shown again.
          </p>
          <pre className="card-pad" style={{ background: "var(--surface-2, #0001)", borderRadius: 8, marginBottom: 12 }}>
            {recovery.join("\n")}
          </pre>
          <button className="btn" onClick={() => navigator.clipboard?.writeText(recovery.join("\n")).then(() => toast("Copied", "success"))}>
            Copy codes
          </button>{" "}
          <button className="btn btn-secondary" onClick={() => { setRecovery(null); load(); }}>
            I saved them
          </button>
        </div>
      ) : status.enabled ? (
        disabling ? (
          <form
            onSubmit={(e) => {
              e.preventDefault();
              run(async () => {
                await twoFactor.disable(password, code);
                toast("Two-factor sign-in turned off", "success");
                setDisabling(false); setPassword(""); setCode("");
                await load();
              });
            }}
          >
            <div className="form-field">
              <label>Password</label>
              <input className="input" type="password" required value={password} onChange={(e) => setPassword(e.target.value)} />
            </div>
            <div className="form-field">
              <label>Authenticator or recovery code</label>
              <input className="input" required value={code} onChange={(e) => setCode(e.target.value.trim())} />
            </div>
            {error && <p className="error-text" style={{ marginBottom: 10 }}>{error}</p>}
            <button className="btn" type="submit" disabled={busy}>Turn off</button>{" "}
            <button className="btn btn-secondary" type="button" onClick={() => { setDisabling(false); setError(null); }}>Cancel</button>
          </form>
        ) : (
          <div>
            <p style={{ marginBottom: 10 }}>
              On. {status.recovery_codes_left} recovery code{status.recovery_codes_left === 1 ? "" : "s"} left.
            </p>
            <button className="btn btn-secondary" onClick={() => setDisabling(true)}>Turn off…</button>
          </div>
        )
      ) : setup ? (
        <form
          onSubmit={(e) => {
            e.preventDefault();
            run(async () => {
              const res = await twoFactor.confirm(code);
              setRecovery(res.recovery_codes);
              setSetup(null); setCode("");
            });
          }}
        >
          <p style={{ marginBottom: 8 }}>Scan this with your authenticator app, then enter the 6-digit code it shows.</p>
          <img src={setup.qr_code} alt="Authenticator QR code" width={180} height={180} style={{ background: "#fff", borderRadius: 8 }} />
          <p className="muted" style={{ margin: "8px 0 12px", wordBreak: "break-all" }}>Can't scan? Enter this key: {setup.secret}</p>
          <div className="form-field">
            <label>6-digit code</label>
            <input className="input" inputMode="numeric" maxLength={6} required value={code} onChange={(e) => setCode(e.target.value.replace(/\D/g, ""))} />
          </div>
          {error && <p className="error-text" style={{ marginBottom: 10 }}>{error}</p>}
          <button className="btn" type="submit" disabled={busy}>Turn on</button>{" "}
          <button className="btn btn-secondary" type="button" onClick={() => { setSetup(null); setCode(""); setError(null); }}>Cancel</button>
        </form>
      ) : (
        <>
          {error && <p className="error-text" style={{ marginBottom: 10 }}>{error}</p>}
          <button className="btn" disabled={busy} onClick={() => run(async () => setSetup(await twoFactor.setup()))}>
            Set up
          </button>
        </>
      )}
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
  const toast = useToast();
  const [invoices, setInvoices] = useState<Invoice[] | null>(null);
  const download = (inv: Invoice, kind: "pdf" | "receipt") =>
    downloadFile(`/billing/invoices/${inv.id}/${kind}/`, `${kind}-${inv.number}.pdf`).catch((err) =>
      toast(err instanceof ApiError ? err.message : "Download failed", "error")
    );

  const [custom, setCustom] = useState<CustomInvoice[]>([]);
  const downloadCustom = (inv: CustomInvoice, kind: "pdf" | "receipt") =>
    downloadFile(`/billing/custom-invoices/${inv.id}/${kind}/`, `${kind}-${inv.number}.pdf`).catch((err) =>
      toast(err instanceof ApiError ? err.message : "Download failed", "error")
    );

  useEffect(() => {
    billing.listInvoices().then((res) => setInvoices(res.results));
    billing.listCustomInvoices().then((res) => setCustom(res.results)).catch(() => {});
  }, []);

  return (
    <div className="card card-pad" style={{ gridColumn: "span 2" }}>
      <h2 style={{ display: "flex", alignItems: "center", gap: 8, marginBottom: 14 }}>
        <Receipt size={17} />
        Billing history
      </h2>

      {custom.length > 0 && (
        <div style={{ marginBottom: 18 }}>
          <h3 style={{ fontSize: 14, marginBottom: 8 }}>Invoices from us</h3>
          <table>
            <thead>
              <tr>
                <th>Invoice</th>
                <th>Amount</th>
                <th>Status</th>
                <th>Due</th>
                <th>Documents</th>
              </tr>
            </thead>
            <tbody>
              {custom.map((inv) => (
                <tr key={inv.id}>
                  <td>
                    {inv.title}
                    <div className="muted" style={{ fontSize: 12 }}>{inv.number}{inv.project_name ? ` · ${inv.project_name}` : ""}</div>
                  </td>
                  <td>{(inv.amount_cents / 100).toFixed(2)} {inv.currency}</td>
                  <td><StatusPill status={inv.status === "paid" ? "succeeded" : "pending"} label={inv.status === "paid" ? "paid" : "waiting for payment"} /></td>
                  <td className="muted">{inv.due_date ? new Date(inv.due_date).toLocaleDateString() : "—"}</td>
                  <td>
                    <button className="btn btn-secondary btn-sm" onClick={() => downloadCustom(inv, "pdf")}>Invoice</button>{" "}
                    {inv.status === "paid" && (
                      <button className="btn btn-secondary btn-sm" onClick={() => downloadCustom(inv, "receipt")}>Receipt</button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          {custom.some((i) => i.status === "pending") && (
            <p className="muted" style={{ fontSize: 13, marginTop: 8 }}>
              Pay an invoice by card on the <Link to="/invoices">Invoices</Link> page, if card payments are on. Or use the bank details in Pay by bank transfer above and put the invoice number as the reference.
            </p>
          )}
        </div>
      )}

      {!invoices ? (
        <Skeleton height={80} />
      ) : invoices.length === 0 && custom.length === 0 ? (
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
              <th>Documents</th>
            </tr>
          </thead>
          <tbody>
            {invoices.map((inv) => (
              <tr key={inv.id}>
                <td>{inv.project_name}</td>
                <td>${(inv.amount_cents / 100).toFixed(2)}</td>
                <td><StatusPill status={inv.status === "paid" ? "succeeded" : "failed"} label={inv.status} /></td>
                <td className="muted">{new Date(inv.created_at).toLocaleDateString()}</td>
                <td>
                  <button className="btn btn-secondary btn-sm" onClick={() => download(inv, "pdf")}>Invoice</button>{" "}
                  {inv.status === "paid" && (
                    <button className="btn btn-secondary btn-sm" onClick={() => download(inv, "receipt")}>Receipt</button>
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

          <ProfileCard />
          <ChangePasswordCard />
        </div>

        <TwoFactorCard />
        <NotificationPreferencesCard />
        <SSHKeysCard />
        <BankTransferCard />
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
