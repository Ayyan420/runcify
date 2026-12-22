import { AlertTriangle, ChevronDown, Info, Lightbulb } from "lucide-react";
import type { ReactNode } from "react";

/** A collapsible how-to: a title, a one-line summary, and the steps. Open by default when the reader probably needs it right now. */
export function Guide({ title, summary, defaultOpen = false, children }: { title: string; summary?: string; defaultOpen?: boolean; children: ReactNode }) {
  return (
    <details className="guide" open={defaultOpen}>
      <summary>
        <Lightbulb size={16} />
        <strong>{title}</strong>
        {summary && <span className="guide-sum">{summary}</span>}
        <ChevronDown size={16} className="guide-chev" />
      </summary>
      <div className="guide-body">{children}</div>
    </details>
  );
}

/** A short explanation that is always visible. tone "warn" is for things that can hurt. */
export function Note({ tone = "info", title, children }: { tone?: "info" | "warn"; title?: string; children: ReactNode }) {
  const Icon = tone === "warn" ? AlertTriangle : Info;
  return (
    <div className={`note note-${tone}`} role="note">
      <Icon size={16} />
      <div>
        {title && <strong>{title}</strong>}
        <div>{children}</div>
      </div>
    </div>
  );
}
