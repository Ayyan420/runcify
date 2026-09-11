import { Rocket, ShieldAlert } from "lucide-react";
import { useEffect, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { auth } from "../api/endpoints";
import { ApiError } from "../api/client";
import { useBranding } from "../context/BrandingContext";

// Landing point for the Ops Panel's "Login as this user" action
// (backend accounts/admin.py's impersonate_view redirects here with a
// single-use code). Exchanges it for real JWTs and drops straight into
// the dashboard -- there is nothing for the operator to do on this page
// except wait the half-second it takes.
export function ImpersonatePage() {
  const brand = useBranding();
  const { code } = useParams();
  const navigate = useNavigate();
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!code) {
      setError("This impersonation link is missing its code.");
      return;
    }
    auth
      .impersonateExchange(code)
      .then(() => navigate("/dashboard", { replace: true }))
      .catch((err) => {
        setError(err instanceof ApiError ? err.message : "This impersonation link is invalid or has expired.");
      });
  }, [code, navigate]);

  return (
    <div className="auth-shell">
      <div className="auth-visual">
        <div className="auth-visual-brand">
          {brand.logo_url ? <img src={brand.logo_url} alt="" /> : <Rocket size={22} />}
          {brand.product_name}
        </div>
        <h2>{error ? "Link expired" : "Signing you in…"}</h2>
        <p className="auth-visual-sub">
          {error ? "This link only works once, and only for a minute." : "Redirecting to the dashboard."}
        </p>
      </div>
      <div className="auth-form-side">
        <div className="auth-card">
          <div className="card card-pad">
            {error ? (
              <>
                <h2 style={{ display: "flex", alignItems: "center", gap: 8, marginBottom: 14 }}>
                  <ShieldAlert size={20} color="var(--danger)" />
                  Link expired
                </h2>
                <p className="muted" style={{ marginBottom: 16 }}>{error}</p>
                <Link className="btn" to="/login" style={{ width: "100%", justifyContent: "center" }}>
                  Back to log in
                </Link>
              </>
            ) : (
              <p className="muted">One moment…</p>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
