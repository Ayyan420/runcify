import { useEffect, useRef, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { auth } from "../api/endpoints";
import { ApiError } from "../api/client";
import { SsoTwoFactorForm } from "../components/SsoTwoFactorForm";

/** GitHub sends the browser back here with ?code and ?state after "Continue with GitHub". */
export function GithubLoginCallbackPage() {
  const [params] = useSearchParams();
  const navigate = useNavigate();
  const [error, setError] = useState<string | null>(null);
  const [pending, setPending] = useState<string | null>(null);
  const started = useRef(false); // the code is single use; React strict mode must not run this twice

  useEffect(() => {
    if (started.current) return;
    started.current = true;
    const code = params.get("code");
    const state = params.get("state");
    if (!code || !state) {
      setError("GitHub did not send a sign-in code. Try again.");
      return;
    }
    auth
      .github(code, state)
      .then(() => navigate("/dashboard", { replace: true }))
      .catch((err) => {
        if (err instanceof ApiError && err.code === "two_factor_required" && typeof err.data?.pending_token === "string") {
          setPending(err.data.pending_token);
        } else {
          setError(err instanceof ApiError ? err.message : "GitHub sign-in failed.");
        }
      });
  }, [params, navigate]);

  return (
    <div className="auth-shell">
      <div className="auth-form-side" style={{ margin: "0 auto" }}>
        <div className="auth-card">
          <div className="card card-pad">
            {pending ? (
              <SsoTwoFactorForm pendingToken={pending} onDone={() => navigate("/dashboard", { replace: true })} onCancel={() => navigate("/login")} />
            ) : error ? (
              <>
                <h2 style={{ marginBottom: 8 }}>GitHub sign-in failed</h2>
                <p className="error-text" style={{ marginBottom: 14 }}>{error}</p>
                <Link to="/login" className="btn">Back to log in</Link>
              </>
            ) : (
              <p className="muted">Signing you in with GitHub…</p>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
