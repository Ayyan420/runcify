// docs/user/01-getting-started.md step 1.
import { ArrowLeft, CheckCircle2, GitBranch, KeyRound, MailCheck, Rocket } from "lucide-react";
import { useEffect, useState, type FormEvent } from "react";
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

  useEffect(() => {
    window.scrollTo(0, 0);
  }, []);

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

  const onGithub = async () => {
    setError(null);
    try {
      window.location.href = (await auth.githubUrl()).url;
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "GitHub sign-up is not available.");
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
              <strong>{brand.product_name}</strong> • High-Performance Developer PaaS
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
            {brand.github_login_enabled && (
              <button className="btn btn-secondary" type="button" onClick={onGithub} style={{ width: "100%", justifyContent: "center", marginTop: brand.google_oauth_enabled ? 10 : 0 }}>
                <GitBranch size={15} />
                Sign up with GitHub
              </button>
            )}
            <button
              className="btn btn-secondary"
              type="button"
              style={{ width: "100%", justifyContent: "center", marginBottom: 14, marginTop: brand.google_oauth_enabled || brand.github_login_enabled ? 10 : 0 }}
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
