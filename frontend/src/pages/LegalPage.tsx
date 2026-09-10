// Real /terms and /privacy pages -- these used to be a dead "(coming
// soon)" label in HomePage's footer with no page behind it. Content comes
// from BrandConfig.terms_of_service / .privacy_policy (Django admin ->
// Branding -> Legal), same runtime-branding pattern as everything else
// under useBranding() -- never hardcoded here.
import { Link } from "react-router-dom";
import { useBranding } from "../context/BrandingContext";

export function LegalPage({ kind }: { kind: "terms" | "privacy" }) {
  const brand = useBranding();
  const title = kind === "terms" ? "Terms of Service" : "Privacy Policy";
  const content = kind === "terms" ? brand.terms_of_service : brand.privacy_policy;

  return (
    <div className="page" style={{ maxWidth: 720 }}>
      <Link to="/" className="muted" style={{ fontSize: 13 }}>
        ← Back to home
      </Link>
      <h1 style={{ marginTop: 12, marginBottom: 4 }}>{title}</h1>
      <p className="muted" style={{ marginBottom: 24 }}>{brand.product_name}</p>
      {content ? (
        <div style={{ display: "flex", flexDirection: "column", gap: 14, lineHeight: 1.6 }}>
          {content.split(/\n\s*\n/).map((paragraph, i) => (
            <p key={i} style={{ whiteSpace: "pre-line" }}>
              {paragraph}
            </p>
          ))}
        </div>
      ) : (
        <p className="muted">This page hasn't been configured yet.</p>
      )}
    </div>
  );
}
