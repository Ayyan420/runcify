import { useEffect, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { projects as projectsApi } from "../api/endpoints";
import { ApiError, clearTokens, isAuthenticated } from "../api/client";
import { useBranding } from "../context/BrandingContext";

const KEY = "runcify.pendingInvite";

/** The page an invitation e-mail opens: says what the invitation is for, then lets the person join. */
export function InvitePage() {
  const brand = useBranding();
  const navigate = useNavigate();
  const [params] = useSearchParams();
  const token = params.get("token") || params.get("invite") || sessionStorage.getItem(KEY) || "";
  const [info, setInfo] = useState<Awaited<ReturnType<typeof projectsApi.invitationPreview>> | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const authed = isAuthenticated();

  useEffect(() => {
    if (!token) { setError("This invitation link is not valid."); return; }
    sessionStorage.setItem(KEY, token);
    projectsApi.invitationPreview(token).then(setInfo).catch((e) => setError(e instanceof ApiError ? e.message : "Could not open this invitation."));
  }, [token]);

  const join = async () => {
    setBusy(true);
    setError(null);
    try {
      const res = await projectsApi.acceptInvitation(token);
      sessionStorage.removeItem(KEY);
      navigate(`/projects/${res.project_id}`);
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Could not join the project.");
    } finally {
      setBusy(false);
    }
  };

  const unusable = info && (info.expired || info.accepted);

  return (
    <div className="auth-page">
      <div className="auth-card card card-pad" style={{ maxWidth: 480, margin: "10vh auto" }}>
        <h1 style={{ marginTop: 0 }}>{info ? `Join ${info.project_name}` : "Invitation"}</h1>
        {!info && !error && <p className="muted">Loading…</p>}
        {error && <p className="form-error">{error}</p>}
        {info && (
          <>
            <p style={{ marginBottom: 12 }}>
              {info.invited_by} invited <strong>{info.email}</strong> to the project <strong>{info.project_name}</strong> on {brand.product_name} as <strong>{info.role_label}</strong>.
            </p>
            {info.accepted && <p className="muted">This invitation was already used.</p>}
            {info.expired && !info.accepted && <p className="muted">This invitation has expired. Ask {info.invited_by} to send a new one.</p>}
            {!unusable && authed && (
              <>
                <button className="btn btn-primary" onClick={join} disabled={busy}>{busy ? "Joining…" : "Join the project"}</button>
                <p className="muted small" style={{ marginTop: 12 }}>
                  Signed in as the wrong person? <button className="link-btn" onClick={() => { clearTokens(); window.location.reload(); }}>Sign out</button> and use {info.email}.
                </p>
              </>
            )}
            {!unusable && !authed && (
              <>
                <p className="muted" style={{ margin: "12px 0" }}>{info.has_account ? "Sign in with that e-mail address to join." : "Create an account with that e-mail address to join."}</p>
                <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
                  <Link className={`btn ${info.has_account ? "btn-primary" : "btn-secondary"}`} to="/login">Sign in</Link>
                  <Link className={`btn ${info.has_account ? "btn-secondary" : "btn-primary"}`} to="/signup">Create account</Link>
                </div>
              </>
            )}
          </>
        )}
      </div>
    </div>
  );
}

export const pendingInviteKey = KEY;
