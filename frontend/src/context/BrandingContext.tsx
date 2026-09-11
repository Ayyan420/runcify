// docs/dev/11-branding-and-white-label.md: fetched once at root, applied
// as CSS custom properties -- "Runcify" in this codebase is only the
// engineering codename, this is what actually renders for the customer.
import { createContext, useContext, useEffect, useState, type ReactNode } from "react";
import { branding } from "../api/endpoints";
import type { Brand } from "../api/types";

const FALLBACK_BRAND: Brand = {
  product_name: "Runcify",
  logo_url: "",
  favicon_url: "",
  primary_color: "#4F46E5",
  support_email: "",
  default_environment_domain: "",
  google_oauth_enabled: false,
  google_oauth_client_id: "",
  currency_code: "USD",
  trial_days: 7,
  seo_title: "",
  seo_description: "",
  seo_keywords: "",
  seo_og_image_url: "",
  social_links: [],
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

const BrandingContext = createContext<Brand>(FALLBACK_BRAND);

export function BrandingProvider({ children }: { children: ReactNode }) {
  const [brand, setBrand] = useState<Brand>(FALLBACK_BRAND);

  useEffect(() => {
    branding
      .get()
      .then(setBrand)
      .catch(() => {
        // Keep the fallback -- docs/dev/11-branding-and-white-label.md:
        // "the app shouldn't fail to render just because this one call failed."
      });
  }, []);

  useEffect(() => {
    if (brand.primary_color) {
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
    document.title = brand.seo_title || brand.product_name;
    setMetaTag("name", "description", brand.seo_description);
    setMetaTag("name", "keywords", brand.seo_keywords);
    setMetaTag("property", "og:title", brand.seo_title || brand.product_name);
    setMetaTag("property", "og:description", brand.seo_description);
    if (brand.seo_og_image_url) setMetaTag("property", "og:image", brand.seo_og_image_url);
  }, [brand]);

  return <BrandingContext.Provider value={brand}>{children}</BrandingContext.Provider>;
}

export function useBranding() {
  return useContext(BrandingContext);
}
