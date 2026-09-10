import { AlertTriangle, X } from "lucide-react";

export interface ConfirmDialogProps {
  open: boolean;
  title: string;
  description: string;
  confirmLabel: string;
  tone?: "danger" | "normal";
  busy?: boolean;
  onConfirm: () => void;
  onCancel: () => void;
  /** Optional second action alongside Cancel/Confirm -- e.g. an alternate strategy (merge vs. rebase). */
  secondaryLabel?: string;
  onSecondary?: () => void;
}

export function ConfirmDialog({
  open,
  title,
  description,
  confirmLabel,
  tone = "normal",
  busy = false,
  onConfirm,
  onCancel,
  secondaryLabel,
  onSecondary,
}: ConfirmDialogProps) {
  if (!open) return null;

  return (
    <div className="modal-backdrop" role="presentation" onMouseDown={onCancel}>
      <div
        className="confirm-dialog"
        role="dialog"
        aria-modal="true"
        aria-labelledby="confirm-dialog-title"
        onMouseDown={(e) => e.stopPropagation()}
      >
        <button className="modal-close" type="button" onClick={onCancel} title="Close" disabled={busy}>
          <X size={15} />
        </button>
        <div className={`confirm-icon ${tone}`}>
          <AlertTriangle size={20} />
        </div>
        <h2 id="confirm-dialog-title">{title}</h2>
        <p className="muted">{description}</p>
        <div className="confirm-actions">
          <button type="button" className="btn btn-secondary" onClick={onCancel} disabled={busy}>
            Cancel
          </button>
          {secondaryLabel && onSecondary && (
            <button type="button" className="btn btn-secondary" onClick={onSecondary} disabled={busy}>
              {secondaryLabel}
            </button>
          )}
          <button type="button" className={`btn ${tone === "danger" ? "btn-danger" : ""}`} onClick={onConfirm} disabled={busy}>
            {busy ? "Working..." : confirmLabel}
          </button>
        </div>
      </div>
    </div>
  );
}
