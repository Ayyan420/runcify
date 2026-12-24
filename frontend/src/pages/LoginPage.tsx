import { ArrowLeft, CheckCircle2, GitBranch, KeyRound, Rocket } from "lucide-react";
import { useEffect, useState, type FormEvent } from "react";
import { Link, useNavigate } from "react-router-dom";
import { auth } from "../api/endpoints";
import { ApiError, isAuthenticated } from "../api/client";
import { useBranding } from "../context/BrandingContext";
import { useToast } from "../context/ToastContext";
import { GoogleSignInButton } from "../components/GoogleSignInButton";
import { SsoTwoFactorForm } from "../components/SsoTwoFactorForm";

const verifyTried = new Set<string>();

type Mode = "password" | "forgot" | "code-request" | "code-verify";

export function LoginPage() {
  const brand = useBranding();
  const navigate = useNavigate();
  const toast = useToast();
  const [mode, setMode] = useState<Mode>("password");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [code, setCode] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [forgotSent, setForgotSent] = useState(false);
  // Set when the server says this account has two-factor sign-in on.
  const [totp, setTotp] = useState("");
  const [needsTotp, setNeedsTotp] = useState(false);
  const [ssoPending, setSsoPending] = useState<string | null>(null);

  const totpField = needsTotp && (
    <div className="form-field">
      <label>Authenticator code</label>
      <input
        className="input"
        autoComplete="one-time-code"
        placeholder="123456 or a recovery code"
        required
        value={totp}
        onChange={(e) => setTotp(e.target.value.trim())}
        autoFocus
      />
    </div>
  );
  const handleTotp = (err: unknown, fallback: string) => {
    if (err instanceof ApiError && err.code === "two_factor_required") {
      setNeedsTotp(true);
      setError(null);
    } else {
      setError(err instanceof ApiError ? err.message : fallback);
    }
  };

  useEffect(() => {
    window.scrollTo(0, 0);
    // Older invitation e-mails pointed here with ?invite=...
    const query = new URLSearchParams(window.location.search);
    const old = query.get("invite");
    if (old) navigate(`/invite?token=${encodeURIComponent(old)}`, { replace: true });
    // The link in the sign-up e-mail: /login?verify=<token>
    const verify = query.get("verify");
    if (verify && !verifyTried.has(verify)) {
      verifyTried.add(verify); // the effect can run twice in development; a token works once
      auth.verifyEmail(verify)
        .then(() => toast("Your e-mail address is verified. You can sign in now.", "success"))
        .catch((e) => toast(e instanceof ApiError ? e.message : "This verification link is not valid any more.", "error"))
        .finally(() => (isAuthenticated() ? navigate("/dashboard", { replace: true }) : window.history.replaceState(null, "", "/login")));
    }
  }, [navigate, toast]);

  const onSubmit = async (e: FormEvent) => {
    e.preventDefault();
    setError(null);
    setSubmitting(true);
    try {
      await auth.login(email, password, totp || undefined);
      navigate("/dashboard");
    } catch (err) {
      handleTotp(err, "Invalid email or password");
    } finally {
      setSubmitting(false);
    }
  };

  const onForgotSubmit = async (e: FormEvent) => {
    e.preventDefault();
    setError(null);
    setSubmitting(true);
    try {
      await auth.forgotPassword(email);
      setForgotSent(true);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not send reset link.");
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
      setError(err instanceof ApiError ? err.message : "Could not send the login code.");
    } finally {
      setSubmitting(false);
    }
  };

  const onVerifyCode = async (e: FormEvent) => {
    e.preventDefault();
    setError(null);
    setSubmitting(true);
    try {
      await auth.verifyEmailCode(email, code, totp || undefined);
      navigate("/dashboard");
    } catch (err) {
      handleTotp(err, "That code is invalid or has expired.");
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
      if (err instanceof ApiError && err.code === "two_factor_required" && typeof err.data?.pending_token === "string") {
        setSsoPending(err.data.pending_token);
      } else {
        setError(err instanceof ApiError ? err.message : "Google sign-in failed.");
      }
    }
  };

  const onGithub = async () => {
    setError(null);
    try {
      window.location.href = (await auth.githubUrl()).url;
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "GitHub sign-in is not available.");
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

        <div className="card card-pad">
          {ssoPending ? (
            <SsoTwoFactorForm pendingToken={ssoPending} onDone={() => navigate("/dashboard")} onCancel={() => setSsoPending(null)} />
          ) : mode === "forgot" ? (
            <>
              <h2 style={{ marginBottom: 18 }}>Reset your password</h2>
              {forgotSent ? (
                <p className="muted">
                  If an account exists for <strong>{email}</strong>, a reset link has been sent. Check your inbox.
                </p>
              ) : (
                <form onSubmit={onForgotSubmit}>
                  <div className="form-field">
                    <label>Email</label>
                    <input
                      className="input"
                      type="email"
                      required
                      value={email}
                      onChange={(e) => setEmail(e.target.value)}
                      autoFocus
                    />
                  </div>
                  {error && <p className="error-text" style={{ marginBottom: 10 }}>{error}</p>}
                  <button className="btn" type="submit" disabled={submitting} style={{ width: "100%", justifyContent: "center" }}>
                    {submitting ? "Sending…" : "Send reset link"}
                  </button>
                </form>
              )}
              <p className="muted" style={{ marginTop: 16, textAlign: "center" }}>
                <a
                  href="#"
                  onClick={(e) => {
                    e.preventDefault();
                    setMode("password");
                    setForgotSent(false);
                    setError(null);
                  }}
                >
                  Back to log in
                </a>
              </p>
            </>
          ) : mode === "code-request" ? (
            <>
              <h2 style={{ marginBottom: 4 }}>Log in with a code</h2>
              <p className="muted" style={{ marginBottom: 18 }}>We'll email you a 6-digit code — no password needed.</p>
              <form onSubmit={onRequestCode}>
                <div className="form-field">
                  <label>Email</label>
                  <input
                    className="input"
                    type="email"
                    required
                    value={email}
                    onChange={(e) => setEmail(e.target.value)}
                    autoFocus
                  />
                </div>
                {error && <p className="error-text" style={{ marginBottom: 10 }}>{error}</p>}
                <button className="btn" type="submit" disabled={submitting} style={{ width: "100%", justifyContent: "center" }}>
                  {submitting ? "Sending…" : "Send login code"}
                </button>
              </form>
              <p className="muted" style={{ marginTop: 16, textAlign: "center" }}>
                <a href="#" onClick={(e) => { e.preventDefault(); setMode("password"); setError(null); }}>
                  Use a password instead
                </a>
              </p>
            </>
          ) : mode === "code-verify" ? (
            <>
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
                {totpField}
                {error && <p className="error-text" style={{ marginBottom: 10 }}>{error}</p>}
                <button className="btn" type="submit" disabled={submitting} style={{ width: "100%", justifyContent: "center" }}>
                  {submitting ? "Verifying…" : "Verify and log in"}
                </button>
              </form>
              <p className="muted" style={{ marginTop: 16, textAlign: "center" }}>
                <a href="#" onClick={(e) => { e.preventDefault(); setMode("code-request"); setCode(""); setError(null); }}>
                  Send a new code
                </a>
              </p>
            </>
          ) : (
            <>
              <h2 style={{ marginBottom: 18 }}>Log in</h2>
              <GoogleSignInButton text="signin_with" onCredential={onGoogleCredential} />
              {brand.github_login_enabled && (
                <button className="btn btn-secondary" type="button" onClick={onGithub} style={{ width: "100%", justifyContent: "center", marginTop: 10 }}>
                  <GitBranch size={15} />
                  Continue with GitHub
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
                Log in with an email code
              </button>
              <div className="auth-divider"><span>Email &amp; password</span></div>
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
                  <div style={{ display: "flex", justifyContent: "space-between", alignItems: "baseline" }}>
                    <label>Password</label>
                    <a
                      href="#"
                      style={{ fontSize: "0.8rem" }}
                      onClick={(e) => {
                        e.preventDefault();
                        setMode("forgot");
                        setError(null);
                      }}
                    >
                      Forgot password?
                    </a>
                  </div>
                  <input
                    className="input"
                    type="password"
                    required
                    value={password}
                    onChange={(e) => setPassword(e.target.value)}
                  />
                </div>
                {totpField}
                {error && <p className="error-text" style={{ marginBottom: 10 }}>{error}</p>}
                <button className="btn" type="submit" disabled={submitting} style={{ width: "100%", justifyContent: "center" }}>
                  {submitting ? "Logging in…" : "Log in"}
                </button>
              </form>
              <p className="muted" style={{ marginTop: 16, textAlign: "center" }}>
                Don't have an account? <Link to="/signup">Sign up</Link>
              </p>
            </>
          )}
        </div>
      </div>
      </div>
    </div>
  );
}
