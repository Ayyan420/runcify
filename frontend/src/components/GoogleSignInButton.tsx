import { useEffect, useRef } from "react";
import { useBranding } from "../context/BrandingContext";

declare global {
  interface Window {
    google?: {
      accounts: {
        id: {
          initialize: (config: { client_id: string; callback: (response: { credential: string }) => void }) => void;
          renderButton: (parent: HTMLElement, options: Record<string, unknown>) => void;
        };
      };
    };
  }
}

let scriptPromise: Promise<void> | null = null;

function loadGoogleIdentityScript(): Promise<void> {
  if (window.google?.accounts?.id) return Promise.resolve();
  if (!scriptPromise) {
    scriptPromise = new Promise((resolve, reject) => {
      const script = document.createElement("script");
      script.src = "https://accounts.google.com/gsi/client";
      script.async = true;
      script.defer = true;
      script.onload = () => resolve();
      script.onerror = () => reject(new Error("Could not load Google Sign-In."));
      document.head.appendChild(script);
    });
  }
  return scriptPromise;
}

/**
 * Real Google Identity Services button -- renders only when the Ops Panel
 * has google_oauth_enabled + a client ID set, and posts the resulting ID
 * token to POST /auth/google/ (accounts/views.py's GoogleLoginView, which
 * verifies it with Google before issuing our own JWTs).
 */
export function GoogleSignInButton({ onCredential, text }: { onCredential: (credential: string) => void; text: "signin_with" | "signup_with" }) {
  const brand = useBranding();
  const containerRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!brand.google_oauth_enabled || !brand.google_oauth_client_id) return;
    let cancelled = false;

    loadGoogleIdentityScript()
      .then(() => {
        if (cancelled || !containerRef.current || !window.google) return;
        window.google.accounts.id.initialize({
          client_id: brand.google_oauth_client_id,
          callback: (response) => onCredential(response.credential),
        });
        window.google.accounts.id.renderButton(containerRef.current, {
          theme: "outline",
          size: "large",
          width: 320,
          text,
        });
      })
      .catch(() => {
        // Leave the container empty -- the caller's own "Continue with
        // Google" fallback UI covers the not-configured/failed-to-load case.
      });

    return () => {
      cancelled = true;
    };
  }, [brand.google_oauth_enabled, brand.google_oauth_client_id, onCredential, text]);

  if (!brand.google_oauth_enabled || !brand.google_oauth_client_id) return null;
  return <div ref={containerRef} style={{ display: "flex", justifyContent: "center" }} />;
}
