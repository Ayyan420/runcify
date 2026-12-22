import { useEffect } from "react";

let counter = 0;
const FIELDS = "input:not([type=hidden]):not([type=checkbox]):not([type=radio]), select, textarea";

/**
 * Many forms here write `<label>Name</label><input/>` without linking them, so screen readers announce
 * an unnamed field and tapping the label does not focus it. This links each such label to the field
 * that follows it, and gives any field still unnamed an aria-label from its placeholder. It runs once
 * on load and again whenever the page changes, so new forms are covered without touching each one.
 */
export function LabelLinker() {
  useEffect(() => {
    let frame = 0;
    const link = () => {
      frame = 0;
      document.querySelectorAll("label:not([for])").forEach((label) => {
        if (label.querySelector("input, select, textarea")) return; // already wrapped
        let el: Element | null = label.nextElementSibling;
        let field: HTMLElement | null = null;
        for (let hops = 0; el && hops < 3 && !field; hops++, el = el.nextElementSibling) {
          field = el.matches(FIELDS) ? (el as HTMLElement) : (el.querySelector(FIELDS) as HTMLElement | null);
        }
        // A label sharing a row with something else (e.g. "Password" + "Forgot password?"): the field follows the row.
        if (!field && label.parentElement) {
          const row = label.parentElement;
          const next = row.nextElementSibling;
          if (next && row.children.length > 1) field = next.matches(FIELDS) ? (next as HTMLElement) : (next.querySelector(FIELDS) as HTMLElement | null);
        }
        if (!field) return;
        if (!field.id) field.id = `auto-field-${++counter}`;
        label.setAttribute("for", field.id);
      });
      document.querySelectorAll<HTMLElement>(FIELDS).forEach((f) => {
        const hasName = f.getAttribute("aria-label") || f.getAttribute("aria-labelledby") || f.closest("label") || (f.id && document.querySelector(`label[for="${f.id}"]`));
        if (hasName) return;
        const hint = f.getAttribute("placeholder") || f.getAttribute("title") || f.getAttribute("name");
        if (hint) f.setAttribute("aria-label", hint);
      });
    };
    const schedule = () => {
      if (!frame) frame = requestAnimationFrame(link);
    };
    link();
    const observer = new MutationObserver(schedule);
    observer.observe(document.body, { childList: true, subtree: true });
    return () => {
      observer.disconnect();
      if (frame) cancelAnimationFrame(frame);
    };
  }, []);
  return null;
}
