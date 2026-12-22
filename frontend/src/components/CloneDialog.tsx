import { Copy, X } from "lucide-react";
import { useState } from "react";

/** Asks for the new project's name. Replaces the browser's window.prompt. */
export function CloneDialog({ open, defaultName, busy, onSubmit, onCancel }: {
  open: boolean;
  defaultName: string;
  busy: boolean;
  onSubmit: (name: string) => void;
  onCancel: () => void;
}) {
  const [name, setName] = useState(defaultName);
  if (!open) return null;
  const valid = name.trim().length > 0;

  return (
    <div className="modal-backdrop" role="presentation" onMouseDown={busy ? undefined : onCancel}>
      <form
        className="confirm-dialog"
        role="dialog"
        aria-modal="true"
        aria-labelledby="clone-title"
        onMouseDown={(e) => e.stopPropagation()}
        onKeyDown={(e) => e.key === "Escape" && !busy && onCancel()}
        onSubmit={(e) => { e.preventDefault(); if (valid && !busy) onSubmit(name.trim()); }}
      >
        <button className="modal-close" type="button" onClick={onCancel} title="Close" disabled={busy}><X size={15} /></button>
        <div className="confirm-icon normal"><Copy size={20} /></div>
        <h2 id="clone-title">Clone this project</h2>
        <p className="muted">Creates a new project with the same repository, stack and settings. Data and secret values are not copied, and it starts with its own free trial.</p>
        <label htmlFor="clone-name" style={{ display: "block", margin: "14px 0 6px", fontWeight: 600, fontSize: "0.85rem" }}>Name of the new project</label>
        <input id="clone-name" className="input" autoFocus maxLength={60} value={name} onChange={(e) => setName(e.target.value)} />
        <div className="confirm-actions">
          <button type="button" className="btn btn-secondary" onClick={onCancel} disabled={busy}>Cancel</button>
          <button type="submit" className="btn" disabled={!valid || busy}>{busy ? "Cloning..." : "Clone project"}</button>
        </div>
      </form>
    </div>
  );
}
