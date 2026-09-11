// docs/user/01-getting-started.md step 1.
import { ArrowLeft, CheckCircle2, KeyRound, MailCheck, Rocket } from "lucide-react";
import { useState, type FormEvent } from "react";
import { Link, useNavigate } from "react-router-dom";
import { auth } from "../api/endpoints";
import { ApiError } from "../api/client";
import { useBranding } from "../context/BrandingContext";
import { GoogleSignInButton } from "../components/GoogleSignInButton";

type Mode = "password" | "code-request" | "code-verify";

export function SignupPage() {
  const brand = useBranding();
  const navigate = useNavigate();
  const [mode, setMode] = useState<Mode>("password");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [code, setCode] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [done, setDone] = useState(false);

  const onSubmit = async (e: FormEvent) => {
    e.preventDefault();
    setError(null);
    setSubmitting(true);
    try {
      await auth.signup(email, password);
      setDone(true);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Something went wrong");
    } finally {
      setSubmitting(false);
    }
  };

  const onRequestCode = async (e: FormEvent) => {
    e.preventDefault();
    setError(null);
    setSubmitting(true);
    try {
      await auth.requestEmailCode(email);
      setMode("code-verify");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not send the signup code.");
    } finally {
      setSubmitting(false);
    }
  };

  const onVerifyCode = async (e: FormEvent) => {
    e.preventDefault();
    setError(null);
    setSubmitting(true);
    try {
      await auth.verifyEmailCode(email, code);
      navigate("/dashboard");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "That code is invalid or has expired.");
    } finally {
      setSubmitting(false);
    }
  };

  const onGoogleCredential = async (credential: string) => {
    setError(null);
    try {
      await auth.google(credential);
      navigate("/dashboard");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Google sign-in failed.");
    }
  };

  return (
    <div className="auth-shell">
      <div className="auth-visual">
        <div className="auth-visual-brand">
          {brand.logo_url ? <img src={brand.logo_url} alt="" /> : <Rocket size={22} />}
          {brand.product_name}
        </div>
        <h2>Deploy your first project in minutes.</h2>
        <p className="auth-visual-sub">
          Odoo, Node.js, Django, FastAPI, Flask, or a plain Dockerfile — production and staging
          provisioned automatically, with a {brand.trial_days}-day trial on every plan.
        </p>
        <ul>
          <li><CheckCircle2 size={17} />No server or DevOps knowledge required</li>
          <li><CheckCircle2 size={17} />GitHub App connection, not a personal token</li>
          <li><CheckCircle2 size={17} />Cancel or upgrade any time before the trial ends</li>
        </ul>
        <div className="public-console auth-visual-console" aria-label="Platform preview">
          <div className="console-top">
            <span />
            <span />
            <span />
          </div>
          <div className="console-line" style={{ animationDelay: "0.1s" }}>repository connected</div>
          <div className="console-line success" style={{ animationDelay: "0.35s" }}>production provisioned</div>
          <div className="console-line" style={{ animationDelay: "0.6s" }}>staging environment ready</div>
          <div className="console-line success" style={{ animationDelay: "0.85s" }}>ssl certificate issued</div>
        </div>
      </div>
      <div className="auth-form-side">
      <div className="auth-card">
        <Link to="/" className="auth-back-link">
          <ArrowLeft size={14} />
          Back to home
        </Link>
        <div className="auth-brand">
          {brand.logo_url ? (
            <img src={brand.logo_url} alt="" height={26} />
          ) : (
            <Rocket size={22} color="var(--brand)" />
          )}
          {brand.product_name}
        </div>

        {done ? (
          <div className="card card-pad" style={{ textAlign: "center" }}>
            <div className="empty-icon" style={{ margin: "0 auto 14px" }}>
              <MailCheck size={20} />
            </div>
            <h2 style={{ marginBottom: 6 }}>Check your email</h2>
            <p className="muted" style={{ marginBottom: 14 }}>
              We sent a verification link to <strong>{email}</strong>. Confirm it before signing
              in.
            </p>
            <Link to="/login">Go to login →</Link>
          </div>
        ) : mode === "code-request" ? (
          <div className="card card-pad">
            <h2 style={{ marginBottom: 4 }}>Sign up with a code</h2>
            <p className="muted" style={{ marginBottom: 18 }}>
              No password to remember — we'll email you a 6-digit code that creates your account.
            </p>
            <form onSubmit={onRequestCode}>
              <div className="form-field">
                <label>Email</label>
                <input className="input" type="email" required value={email} onChange={(e) => setEmail(e.target.value)} autoFocus />
              </div>
              {error && <p className="error-text" style={{ marginBottom: 10 }}>{error}</p>}
              <button className="btn" type="submit" disabled={submitting} style={{ width: "100%", justifyContent: "center" }}>
                {submitting ? "Sending…" : "Send signup code"}
              </button>
            </form>
            <p className="muted" style={{ marginTop: 16, textAlign: "center" }}>
              <a href="#" onClick={(e) => { e.preventDefault(); setMode("password"); setError(null); }}>
                Use a password instead
              </a>
            </p>
          </div>
        ) : mode === "code-verify" ? (
          <div className="card card-pad">
            <h2 style={{ marginBottom: 4 }}>Enter your code</h2>
            <p className="muted" style={{ marginBottom: 18 }}>
              Sent to <strong>{email}</strong>. It expires in 10 minutes.
            </p>
            <form onSubmit={onVerifyCode}>
              <div className="form-field">
                <label>6-digit code</label>
                <input
                  className="input"
                  inputMode="numeric"
                  pattern="[0-9]{6}"
                  maxLength={6}
                  required
                  value={code}
                  onChange={(e) => setCode(e.target.value.replace(/\D/g, ""))}
                  autoFocus
                />
              </div>
              {error && <p className="error-text" style={{ marginBottom: 10 }}>{error}</p>}
              <button className="btn" type="submit" disabled={submitting} style={{ width: "100%", justifyContent: "center" }}>
                {submitting ? "Verifying…" : "Verify and create account"}
              </button>
            </form>
            <p className="muted" style={{ marginTop: 16, textAlign: "center" }}>
              <a href="#" onClick={(e) => { e.preventDefault(); setMode("code-request"); setCode(""); setError(null); }}>
                Send a new code
              </a>
            </p>
          </div>
        ) : (
          <div className="card card-pad">
            <h2 style={{ marginBottom: 4 }}>Create your account</h2>
            <p className="muted" style={{ marginBottom: 18 }}>
              Deploy your first project in minutes.
            </p>
            <GoogleSignInButton text="signup_with" onCredential={onGoogleCredential} />
            {!brand.google_oauth_enabled && (
              <p className="muted" style={{ fontSize: "0.8rem", textAlign: "center", marginBottom: 10 }}>
                Google signup isn't enabled in the Ops Panel yet.
              </p>
            )}
            <button
              className="btn btn-secondary"
              type="button"
              style={{ width: "100%", justifyContent: "center", marginBottom: 14, marginTop: brand.google_oauth_enabled ? 10 : 0 }}
              onClick={() => {
                setMode("code-request");
                setError(null);
              }}
            >
              <KeyRound size={15} />
              Sign up with an email code
            </button>
            <div className="auth-divider"><span>Email signup</span></div>
            <form onSubmit={onSubmit}>
              <div className="form-field">
                <label>Email</label>
                <input
                  className="input"
                  type="email"
                  required
                  value={email}
                  onChange={(e) => setEmail(e.target.value)}
                />
              </div>
              <div className="form-field">
                <label>Password</label>
                <input
                  className="input"
                  type="password"
                  required
                  minLength={8}
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                />
              </div>
              {error && <p className="error-text" style={{ marginBottom: 10 }}>{error}</p>}
              <button className="btn" type="submit" disabled={submitting} style={{ width: "100%", justifyContent: "center" }}>
                {submitting ? "Creating account…" : "Sign up"}
              </button>
            </form>
            <p className="muted" style={{ marginTop: 16, textAlign: "center" }}>
              Already have an account? <Link to="/login">Log in</Link>
            </p>
          </div>
        )}
      </div>
      </div>
    </div>
  );
}
