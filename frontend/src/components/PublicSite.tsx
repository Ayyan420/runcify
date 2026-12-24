import { useEffect, useState } from "react";
import { useLocation, useNavigate } from "react-router-dom";
import { useBranding } from "../context/BrandingContext";

const PUBLIC = ["/", "/help", "/terms", "/privacy"];
const CHOICE = "runcify:statistics";

/** When the operator gives the website an address of its own (SITE_DOMAIN), each page opens on the right one. With one address this does nothing. */
export function AddressSplit() {
  const { site_url: site, console_url: panel } = useBranding();
  const { pathname, search, hash } = useLocation();
  const navigate = useNavigate();
  useEffect(() => {
    if (!site || !panel || site === panel) return;
    if (window.location.origin === site && !PUBLIC.includes(pathname)) window.location.replace(panel + pathname + search + hash);
    if (window.location.origin === panel && pathname === "/") navigate("/dashboard", { replace: true });
  }, [site, panel, pathname, search, hash, navigate]);
  return null;
}

function script(src: string) {
  const tag = document.createElement("script");
  tag.async = true;
  tag.src = src;
  document.head.appendChild(tag);
}

/** Google Analytics, Tag Manager and the Meta pixel: public pages only, and only after the visitor agrees. */
export function VisitorStatistics() {
  const { google_analytics_id: ga, google_tag_manager_id: gtm, meta_pixel_id: pixel } = useBranding();
  const { pathname } = useLocation();
  const [choice, setChoice] = useState(() => { try { return localStorage.getItem(CHOICE) ?? ""; } catch { return "no"; } });
  const wanted = !!(ga || gtm || pixel) && PUBLIC.includes(pathname);

  useEffect(() => {
    const w = window as any;
    if (!wanted || choice !== "yes" || w.runcifyStatistics) return;
    w.runcifyStatistics = true;
    w.dataLayer = w.dataLayer || [];
    if (ga && /^G-[A-Z0-9]+$/.test(ga)) {
      w.gtag = function () { w.dataLayer.push(arguments); }; // eslint-disable-line prefer-rest-params
      w.gtag("js", new Date());
      w.gtag("config", ga);
      script(`https://www.googletagmanager.com/gtag/js?id=${ga}`);
    }
    if (gtm && /^GTM-[A-Z0-9]+$/.test(gtm)) {
      w.dataLayer.push({ "gtm.start": Date.now(), event: "gtm.js" });
      script(`https://www.googletagmanager.com/gtm.js?id=${gtm}`);
    }
    if (pixel && /^[0-9]+$/.test(pixel)) {
      const fbq: any = (w.fbq = function () { fbq.callMethod ? fbq.callMethod.apply(fbq, arguments) : fbq.queue.push(arguments); }); // eslint-disable-line prefer-rest-params
      fbq.push = fbq; fbq.loaded = true; fbq.version = "2.0"; fbq.queue = [];
      script("https://connect.facebook.net/en_US/fbevents.js");
      fbq("init", pixel);
      fbq("track", "PageView");
    }
  }, [wanted, choice, ga, gtm, pixel]);

  if (!wanted || choice) return null;
  const answer = (value: "yes" | "no") => { try { localStorage.setItem(CHOICE, value); } catch { /* asked again next time */ } setChoice(value); };
  return (
    <div className="statistics-question" role="region" aria-label="Visitor statistics">
      <span>May we count visits with cookies, to improve this site?</span>
      <button className="btn btn-secondary btn-sm" onClick={() => answer("no")}>No</button>
      <button className="btn btn-secondary btn-sm" onClick={() => answer("yes")}>Yes</button>
    </div>
  );
}
