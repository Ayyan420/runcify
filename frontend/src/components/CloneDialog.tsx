import { Copy, X } from "lucide-react";
import { useEffect, useState } from "react";
import { branding, environments as environmentsApi } from "../api/endpoints";
import type { Backup, Environment, Project } from "../api/types";

export interface CloneChoice { name: string; stack_version?: string; backup_id?: string }

/** Asks for the new project's name, its version, and whether a backup's data should go in. */
export function CloneDialog({ open, project, environments, defaultName, busy, onSubmit, onCancel }: {
  open: boolean;
  project: Project;
  environments: Environment[];
  defaultName: string;
  busy: boolean;
  onSubmit: (choice: CloneChoice) => void;
  onCancel: () => void;
}) {
  const [name, setName] = useState(defaultName);
  const [versions, setVersions] = useState<string[]>([]);
  const [version, setVersion] = useState(project.stack_version);
  const [backups, setBackups] = useState<(Backup & { from: string })[]>([]);
  const [backupId, setBackupId] = useState("");
  useEffect(() => {
    if (!open) return;
    setBackupId(""); setVersion(project.stack_version);
    branding.stacks().then((r) => setVersions(r.results.find((s) => (project.stack_label ? s.label === project.stack_label : s.stack === project.stack))?.versions ?? [])).catch(() => setVersions([]));
    Promise.all(environments.map((e) => environmentsApi.backups(e.id).then((r) => r.results.map((b) => ({ ...b, from: e.kind === "production" ? "production" : `${e.kind} ${e.branch}` }))).catch(() => [])))
      .then((all) => setBackups(all.flat().sort((a, b) => b.created_at.localeCompare(a.created_at)).slice(0, 50)));
  }, [open]); // eslint-disable-line react-hooks/exhaustive-deps
  if (!open) return null;
  const valid = name.trim().length > 0;
  const fixed = project.stack === "odoo" && !!backupId; // an Odoo database only works in its own version
  const label = { display: "block", margin: "14px 0 6px", fontWeight: 600, fontSize: "0.85rem" } as const;

  return (
    <div className="modal-backdrop" role="presentation" onMouseDown={busy ? undefined : onCancel}>
      <form
        className="confirm-dialog"
        role="dialog"
        aria-modal="true"
        aria-labelledby="clone-title"
        onMouseDown={(e) => e.stopPropagation()}
        onKeyDown={(e) => e.key === "Escape" && !busy && onCancel()}
        onSubmit={(e) => { e.preventDefault(); if (valid && !busy) onSubmit({ name: name.trim(), stack_version: fixed ? undefined : version || undefined, backup_id: backupId || undefined }); }}
      >
        <button className="modal-close" type="button" onClick={onCancel} title="Close" disabled={busy}><X size={15} /></button>
        <div className="confirm-icon normal"><Copy size={20} /></div>
        <h2 id="clone-title">Clone this project</h2>
        <p className="muted">Creates a new project with the same repository, plan and settings. Secret values are never copied.</p>
        <label htmlFor="clone-name" style={label}>Name of the new project</label>
        <input id="clone-name" className="input" autoFocus maxLength={60} value={name} onChange={(e) => setName(e.target.value)} />
        <label htmlFor="clone-data" style={label}>Data</label>
        <select id="clone-data" className="input" value={backupId} onChange={(e) => setBackupId(e.target.value)}>
          <option value="">Start empty</option>
          {backups.map((b) => <option key={b.id} value={b.id}>Backup of {b.from}, {new Date(b.created_at).toLocaleString()}</option>)}
        </select>
        {backupId && <p className="hint">{project.stack === "odoo" ? "E-mail, payments and scheduled jobs are switched off in the copy." : "The copy holds your real customers' data, and as a production it can send e-mail. Check its settings before you use it."}</p>}
        {versions.length > 1 && <>
          <label htmlFor="clone-version" style={label}>Version</label>
          <select id="clone-version" className="input" disabled={fixed} value={fixed ? project.stack_version : version} onChange={(e) => setVersion(e.target.value)}>
            {!versions.includes(project.stack_version) && <option value={project.stack_version}>{project.stack_version || "same as now"}</option>}
            {versions.map((v) => <option key={v} value={v}>{v}</option>)}
          </select>
          {fixed && <p className="hint">An Odoo database only works in its own version.</p>}
        </>}
        <div className="confirm-actions">
          <button type="button" className="btn btn-secondary" onClick={onCancel} disabled={busy}>Cancel</button>
          <button type="submit" className="btn" disabled={!valid || busy}>{busy ? "Cloning..." : "Clone project"}</button>
        </div>
      </form>
    </div>
  );
}
