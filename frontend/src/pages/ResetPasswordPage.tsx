import { ArrowLeft, CheckCircle2, KeyRound, Rocket } from "lucide-react";
import { useEffect, useState, type FormEvent } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { auth } from "../api/endpoints";
import { ApiError } from "../api/client";
import { useBranding } from "../context/BrandingContext";

export function ResetPasswordPage() {
  const brand = useBranding();
  const [params] = useSearchParams();
  const token = params.get("token") ?? "";
  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [done, setDone] = useState(false);

  useEffect(() => {
    window.scrollTo(0, 0);
  }, []);

  const onSubmit = async (e: FormEvent) => {
    e.preventDefault();
    setError(null);
    if (password !== confirm) {
      setError("Passwords don't match.");
      return;
    }
    setSubmitting(true);
    try {
      await auth.resetPassword(token, password);
      setDone(true);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "This reset link is invalid or has expired.");
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="auth-shell">
      <div className="auth-visual">
        <div className="auth-visual-top">
          <Link to="/" className="auth-back-link">
            <ArrowLeft size={14} />
            Back to home
          </Link>
          <Link to="/" className="auth-visual-brand">
            {brand.logo_url ? <img src={brand.logo_url} alt="" /> : <Rocket size={20} />}
            <span>{brand.product_name}</span>
          </Link>
        </div>

        <div className="auth-visual-content">
          <div className="hero-kicker-pill" style={{ marginBottom: 18 }}>
            <span className="kicker-pulse-dot" />
            <span className="kicker-text">
              <strong>{brand.product_name}</strong> • Account Security
            </span>
          </div>
          <h2>From push to production in minutes.</h2>
          <p className="auth-visual-sub">
            Connect your GitHub repo — {brand.product_name} auto-detects your stack, builds dependencies, runs migrations, and provisions production + staging with SSL. {brand.trial_days}-day free trial on every plan.
          </p>
          <ul className="auth-feature-list">
            <li><CheckCircle2 size={16} /> Supports Odoo, Node.js, Django, FastAPI, Flask &amp; Docker</li>
            <li><CheckCircle2 size={16} /> GitHub App — no SSH keys or personal tokens needed</li>
            <li><CheckCircle2 size={16} /> Production + staging + SSL, live in one push</li>
          </ul>
          <div className="public-console auth-visual-console" aria-label="Platform preview">
            <div className="console-top">
              <span />
              <span />
              <span />
            </div>
            <div className="console-line">repository connected</div>
            <div className="console-line success">production provisioned</div>
            <div className="console-line">staging environment ready</div>
            <div className="console-line success">ssl certificate issued</div>
          </div>
          <div className="auth-visual-stacks">
            <span>Supported Runtimes:</span>
            <div className="auth-stack-tags">
               <span className="auth-tag">Odoo 17·18·19</span>
               <span className="auth-tag">Node.js · Any npm App</span>
               <span className="auth-tag">Python Django/FastAPI</span>
               <span className="auth-tag">Flask</span>
               <span className="auth-tag">Dockerfile</span>
            </div>
          </div>
        </div>
      </div>
      <div className="auth-form-side">
        <div className="auth-card">
          <div className="auth-form-top-bar mobile-only">
            <Link to="/" className="auth-brand flex-link">
              {brand.logo_url ? (
                <img src={brand.logo_url} alt="" height={26} />
              ) : (
                <Rocket size={22} color="var(--brand)" />
              )}
              <span style={{ fontWeight: 800 }}>{brand.product_name}</span>
            </Link>
            <Link to="/" className="auth-back-link">
              <ArrowLeft size={14} />
              Back to home
            </Link>
          </div>

          <div className="card card-pad">
            {done ? (
              <>
                <h2 style={{ display: "flex", alignItems: "center", gap: 8, marginBottom: 14 }}>
                  <CheckCircle2 size={20} color="var(--success)" />
                  Password updated
                </h2>
                <p className="muted" style={{ marginBottom: 16 }}>You can now log in with your new password.</p>
                <Link className="btn" to="/login" style={{ width: "100%", justifyContent: "center" }}>
                  Go to log in
                </Link>
              </>
            ) : !token ? (
              <>
                <h2 style={{ marginBottom: 14 }}>Invalid link</h2>
                <p className="muted" style={{ marginBottom: 16 }}>
                  This reset link is missing its token. Request a new one from the log in page.
                </p>
                <Link className="btn btn-secondary" to="/login" style={{ width: "100%", justifyContent: "center" }}>
                  Back to log in
                </Link>
              </>
            ) : (
              <>
                <h2 style={{ display: "flex", alignItems: "center", gap: 8, marginBottom: 18 }}>
                  <KeyRound size={18} />
                  Set a new password
                </h2>
                <form onSubmit={onSubmit}>
                  <div className="form-field">
                    <label>New password</label>
                    <input
                      className="input"
                      type="password"
                      required
                      minLength={8}
                      value={password}
                      onChange={(e) => setPassword(e.target.value)}
                      autoFocus
                    />
                  </div>
                  <div className="form-field">
                    <label>Confirm new password</label>
                    <input
                      className="input"
                      type="password"
                      required
                      value={confirm}
                      onChange={(e) => setConfirm(e.target.value)}
                    />
                  </div>
                  {error && <p className="error-text" style={{ marginBottom: 10 }}>{error}</p>}
                  <button className="btn" type="submit" disabled={submitting} style={{ width: "100%", justifyContent: "center" }}>
                    {submitting ? "Saving…" : "Reset password"}
                  </button>
                </form>
              </>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
