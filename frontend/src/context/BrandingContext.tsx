import { useLocation } from "react-router-dom";
// docs/dev/11-branding-and-white-label.md: fetched once at root, applied
// as CSS custom properties -- "Runcify" in this codebase is only the
// engineering codename, this is what actually renders for the customer.
import { authorPerson } from "../author";
import { createContext, useContext, useEffect, useState, type ReactNode } from "react";
import { branding } from "../api/endpoints";
import type { Brand } from "../api/types";

const FALLBACK_BRAND: Brand = {
  product_name: "Runcify",
  logo_url: "",
  favicon_url: "",
  primary_color: "#e4491b",
  support_email: "support@runcify.com",
  default_environment_domain: "apps.runcify.com",
  google_oauth_enabled: false,
  google_oauth_client_id: "",
  currency_code: "USD",
  trial_days: 7,
  github_login_enabled: false,
  hero_title: "",
  hero_subtitle: "",
  faqs: [],
  page_seo: {},
  help_articles: [],
  features: [],
  comparison: { names: [], rows: [] },
  seo_title: "Runcify — Modern Developer PaaS for Odoo, Node.js, Python & Docker",
  seo_description:
    "Deploy Odoo, Node.js, Django, FastAPI, and Docker apps with git-push simplicity. Isolated production & staging environments, automated grandfather-father-son backups with one-click staging refresh, real-time metrics, and restricted SSH access.",
  seo_keywords:
    "odoo hosting, odoo sh alternative, nodejs paas, django cloud deployment, fastapi hosting, docker paas, git push deploy, automated staging refresh",
  seo_og_image_url: "",
  social_links: [],
  footer_links: [],
  footer_tagline: "",
  copyright_name: "",
  seo_twitter_handle: "",
  team_kicker: "",
  team_title: "",
  team_intro: "",
  contact_kicker: "",
  contact_title: "",
  contact_intro: "",
  contact_response_text: "",
  contact_enterprise_title: "",
  contact_enterprise_text: "",
  team_members: [],
  terms_of_service: "",
  privacy_policy: "",
};

function setMetaTag(attr: "name" | "property", key: string, content: string) {
  if (!content) return;
  let tag = document.querySelector<HTMLMetaElement>(`meta[${attr}='${key}']`);
  if (!tag) {
    tag = document.createElement("meta");
    tag.setAttribute(attr, key);
    document.head.appendChild(tag);
  }
  tag.setAttribute("content", content);
}

function updateStructuredData(brand: Brand) {
  const scriptTag = document.getElementById("structured-data");
  if (!scriptTag) return;
  try {
    const data = {
      "@context": "https://schema.org",
      "@graph": [
        {
          "@type": "SoftwareApplication",
          "name": brand.product_name,
          "applicationCategory": "DeveloperApplication",
          "operatingSystem": "Linux, Cloud",
          "description":
            brand.seo_description ||
            `High-performance developer Platform-as-a-Service for Odoo, Node.js, Django, FastAPI, and Docker deployments with isolated production/staging environments, git-push deploys, and automated backups.`,
          "offers": {
            "@type": "AggregateOffer",
            "priceCurrency": brand.currency_code || "USD",
            "lowPrice": "0",
            "offerCount": "3",
          },
          "creator": authorPerson(),
          "featureList": [
            "Git-push zero downtime deployments",
            "Multi-stack support for Odoo, Node.js, Django, FastAPI, Flask, Dockerfile",
            "Isolated branch-based environments (Production, Staging, Dev Previews)",
            "Automated Grandfather-Father-Son backups with protected restore",
            "1-click Staging Refresh with outbound email/webhook neutralization",
            "Real-time CPU, RAM, Disk, and Request telemetry",
            "Restricted non-root audited SSH access",
            "Automated TLS/SSL certificates and custom domains",
          ],
        },
        {
          "@type": "Organization",
          "name": brand.product_name,
          "url": typeof window !== "undefined" ? window.location.origin : "/",
          "logo": brand.logo_url || (typeof window !== "undefined" ? `${window.location.origin}/favicon.svg` : "/favicon.svg"),
          ...(brand.social_links?.length ? { "sameAs": brand.social_links.map((l) => l.url) } : {}),
          "contactPoint": {
            "@type": "ContactPoint",
            "contactType": "technical support",
            "email": brand.support_email || "support@runcify.com",
          },
        },
      ],
    };
    scriptTag.textContent = JSON.stringify(data, null, 2);
  } catch {
    // Ignore structured data update errors
  }
}

const BrandingContext = createContext<Brand>(FALLBACK_BRAND);

export function BrandingProvider({ children }: { children: ReactNode }) {
  const [brand, setBrand] = useState<Brand>(FALLBACK_BRAND);

  useEffect(() => {
    branding
      .get()
      .then((data) => {
        setBrand(data);
      })
      .catch(() => {
        // Keep the fallback -- docs/dev/11-branding-and-white-label.md:
        // "the app shouldn't fail to render just because this one call failed."
      });
  }, []);

  useEffect(() => {
    // The old built-in indigo counts as "not chosen": the theme's own accent shows unless the operator picked another colour.
    if (brand.primary_color && brand.primary_color.toLowerCase() !== "#4f46e5" && brand.primary_color.toLowerCase() !== "#e4491b") {
      document.documentElement.style.setProperty("--brand", brand.primary_color);
      document.documentElement.style.setProperty(
        "--brand-light",
        `color-mix(in srgb, ${brand.primary_color} 12%, var(--surface))`
      );
      document.documentElement.style.setProperty(
        "--brand-dark",
        `color-mix(in srgb, ${brand.primary_color} 75%, black)`
      );
      document.documentElement.style.setProperty(
        "--brand-glow",
        `color-mix(in srgb, ${brand.primary_color} 35%, transparent)`
      );
    }
    if (brand.favicon_url) {
      let link = document.querySelector<HTMLLinkElement>("link[rel~='icon']");
      if (!link) {
        link = document.createElement("link");
        link.rel = "icon";
        document.head.appendChild(link);
      }
      link.href = brand.favicon_url;
    }

    const dynamicTitle = brand.seo_title || `${brand.product_name} — Cloud Platform for Odoo, Node & Python`;
    document.title = dynamicTitle;

    setMetaTag("name", "title", dynamicTitle);
    setMetaTag("name", "description", brand.seo_description || FALLBACK_BRAND.seo_description);
    setMetaTag("name", "keywords", brand.seo_keywords || FALLBACK_BRAND.seo_keywords);
    setMetaTag("name", "author", brand.product_name);
    setMetaTag("property", "og:site_name", brand.product_name);
    // The built page ships with the original project's address; point it at whoever is actually serving it.
    const canonical = document.getElementById("canonical-url");
    if (canonical) canonical.setAttribute("href", window.location.origin + window.location.pathname);
    setMetaTag("property", "og:url", window.location.origin + window.location.pathname);
    setMetaTag("property", "og:title", dynamicTitle);
    setMetaTag("property", "og:description", brand.seo_description || FALLBACK_BRAND.seo_description);
    if (brand.seo_og_image_url || brand.logo_url) {
      setMetaTag("property", "og:image", brand.seo_og_image_url || brand.logo_url);
    }
    if (brand.seo_twitter_handle) setMetaTag("name", "twitter:site", `@${brand.seo_twitter_handle.replace(/^@/, "")}`);
    setMetaTag("name", "twitter:title", dynamicTitle);
    setMetaTag("name", "twitter:description", brand.seo_description || FALLBACK_BRAND.seo_description);
    if (brand.seo_og_image_url || brand.logo_url) {
      setMetaTag("name", "twitter:image", brand.seo_og_image_url || brand.logo_url);
    }

    updateStructuredData(brand);
  }, [brand]);

  return <BrandingContext.Provider value={brand}>{children}</BrandingContext.Provider>;
}

/** Title and description of the page being shown (Admin, Page SEO). Pages without an entry keep the general ones. */
export function PageSeo() {
  const brand = useBranding();
  const { pathname } = useLocation();
  useEffect(() => {
    const own = brand.page_seo?.[pathname];
    const title = own?.title || brand.seo_title || `${brand.product_name} — Cloud Platform for Odoo, Node & Python`;
    const description = own?.description || brand.seo_description || FALLBACK_BRAND.seo_description;
    document.title = title;
    setMetaTag("property", "og:title", title);
    setMetaTag("name", "twitter:title", title);
    setMetaTag("name", "description", description);
    setMetaTag("property", "og:description", description);
    setMetaTag("name", "twitter:description", description);
    setMetaTag("name", "robots", own?.hidden ? "noindex, nofollow" : "index, follow");
    document.getElementById("canonical-url")?.setAttribute("href", window.location.origin + pathname);
  }, [brand, pathname]);
  return null;
}

export function useBranding() {
  return useContext(BrandingContext);
}
