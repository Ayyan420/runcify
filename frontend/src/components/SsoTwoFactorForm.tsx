import { useState, type FormEvent } from "react";
import { auth } from "../api/endpoints";
import { ApiError } from "../api/client";

/** Asks for the authenticator code after Google or GitHub sign-in, for accounts that turned on two-factor. */
export function SsoTwoFactorForm({ pendingToken, onDone, onCancel }: { pendingToken: string; onDone: () => void; onCancel: () => void }) {
  const [code, setCode] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await auth.ssoTwoFactor(pendingToken, code.trim());
      onDone();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "That code is not valid.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <form onSubmit={submit}>
      <h2 style={{ marginBottom: 6 }}>Two-factor code</h2>
      <p className="muted" style={{ marginBottom: 14 }}>Enter the code from your authenticator app, or a recovery code.</p>
      <div className="form-field">
        <label>Code</label>
        <input className="input" autoFocus autoComplete="one-time-code" required value={code} onChange={(e) => setCode(e.target.value)} />
      </div>
      {error && <p className="error-text" style={{ marginBottom: 10 }}>{error}</p>}
      <button className="btn" type="submit" disabled={busy} style={{ width: "100%", justifyContent: "center" }}>
        {busy ? "Checking…" : "Continue"}
      </button>
      <p className="muted" style={{ marginTop: 16, textAlign: "center" }}>
        <a href="#" onClick={(e) => { e.preventDefault(); onCancel(); }}>Back to log in</a>
      </p>
    </form>
  );
}
