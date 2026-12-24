import { ExternalLink, GitCommitHorizontal, History, LogIn, Undo2, X } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { ApiError } from "../api/client";
import { environments as api } from "../api/endpoints";
import type { Commit, Deployment } from "../api/types";
import { useToast } from "../context/ToastContext";
import { BuildLogPanel } from "./BuildLogPanel";
import { ConfirmDialog } from "./ConfirmDialog";
import { EmptyState } from "./EmptyState";
import { Note } from "./Guide";
import { Skeleton } from "./Skeleton";
import { StatusPill } from "./StatusPill";

export const TRIGGER_LABEL: Record<Deployment["triggered_by"], string> = {
  push: "Push", manual: "By hand", rollback: "Automatic rollback", migration: "Server move", commit: "Chosen commit", version: "Earlier version",
};
const FILTERS = [["", "All"], ["live", "Succeeded"], ["failed", "Failed"], ["running", "In progress"]];
const PAGE = 25;
const when = (iso: string) => new Date(iso).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });

export function DeploymentsTab({ environmentId }: { environmentId: string }) {
  const toast = useToast();
  const [rows, setRows] = useState<Deployment[] | null>(null);
  const [count, setCount] = useState(0);
  const [page, setPage] = useState(1);
  const [status, setStatus] = useState("");
  const [text, setText] = useState("");
  const [q, setQ] = useState("");
  const [live, setLive] = useState("");
  const [busy, setBusy] = useState("");
  const [picking, setPicking] = useState(false);
  const [back, setBack] = useState<Deployment | null>(null);
  const [round, setRound] = useState(0);
  const fail = (err: unknown, fallback: string) => toast(err instanceof ApiError ? err.message : fallback, "error");

  useEffect(() => { const t = setTimeout(() => { setQ(text.trim()); setPage(1); }, 300); return () => clearTimeout(t); }, [text]);
  useEffect(() => { setPage(1); }, [environmentId]);
  useEffect(() => {
    let current = true;
    api.deployments(environmentId, { page, status, q }).then((r) => { if (current) { setRows(r.results); setCount(r.count); } }).catch(() => { if (current) setRows([]); });
    return () => { current = false; };
  }, [environmentId, page, status, q, round]);
  useEffect(() => { api.deployments(environmentId, { status: "live" }).then((r) => setLive(r.results[0]?.id ?? "")).catch(() => setLive("")); }, [environmentId, round]);
  // While something is being built, the list keeps itself up to date.
  const building = rows?.some((d) => ["queued", "building", "testing", "deploying"].includes(d.status));
  useEffect(() => { if (!building) return; const t = setInterval(() => setRound((n) => n + 1), 5000); return () => clearInterval(t); }, [building]);

  const connect = async (id: string) => {
    setBusy(id);
    try {
      const res = await api.connect(environmentId);
      window.open(res.url, "_blank", "noopener,noreferrer");
      if (!res.sso) toast("Opened the app. Signing in as its admin is not available for this stack.", "info");
    } catch (err) { fail(err, "Could not connect."); } finally { setBusy(""); }
  };
  const goBack = async () => {
    if (!back) return;
    setBusy(back.id);
    try {
      await api.returnTo(environmentId, back.id);
      toast("Going back to that version. Follow it in the build log.", "success");
      setBack(null); setPage(1); setRound((n) => n + 1);
    } catch (err) { fail(err, "Could not go back."); } finally { setBusy(""); }
  };

  if (!rows) return <Skeleton height={120} />;
  const pages = Math.max(1, Math.ceil(count / PAGE));
  const plain = !status && !q;
  return (
    <>
      <Note title="How a deploy works">
        Every push to this environment's branch builds a new version in its own container. It must pass its health check before traffic moves to it; if the build or the check fails, the version that was running keeps running. You can also deploy an older commit, or go back to a version that was live before.
      </Note>
      <BuildLogPanel environmentId={environmentId} />
      <div className="deploy-tools">
        <input className="input" type="search" aria-label="Search deployments" placeholder="Search message, author or commit" value={text} onChange={(e) => setText(e.target.value)} />
        <select className="input" aria-label="Status" value={status} onChange={(e) => { setStatus(e.target.value); setPage(1); }}>{FILTERS.map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select>
        <button className="btn btn-secondary btn-sm" onClick={() => setPicking(true)}><GitCommitHorizontal size={14} /> Deploy a commit</button>
      </div>
      {rows.length === 0 ? (
        <EmptyState icon={History} title={plain ? "No deployments yet" : "Nothing found"} description={plain ? "Push a commit or press Redeploy to see history here." : "Try another word or status."} />
      ) : (
        <div className="card">
          <table>
            <thead><tr><th>Commit</th><th>Status</th><th>Trigger</th><th>When</th><th></th></tr></thead>
            <tbody>
              {rows.map((d) => (
                <tr key={d.id}>
                  <td>
                    {d.commit_url ? <a className="mono" href={d.commit_url} target="_blank" rel="noreferrer">{d.git_commit_sha.slice(0, 7)}</a> : <span className="mono">{d.git_commit_sha.slice(0, 7)}</span>}
                    {d.commit_message && <div className="faint commit-message">{d.commit_message}</div>}
                    {d.commit_author && <div className="faint">by {d.commit_author}</div>}
                  </td>
                  <td><StatusPill status={d.status} />{d.id === live && <div className="faint">live now</div>}</td>
                  <td>{TRIGGER_LABEL[d.triggered_by] ?? d.triggered_by}</td>
                  <td className="muted">{when(d.created_at)}</td>
                  <td>
                    {d.id === live && <button className="btn-ghost btn-sm" onClick={() => connect(d.id)} disabled={busy === d.id}><LogIn size={13} /> {busy === d.id ? "Connecting…" : "Connect"}</button>}
                    {d.status === "succeeded" && d.id !== live && <button className="btn-ghost btn-sm" onClick={() => setBack(d)} disabled={!!busy}><Undo2 size={13} /> Go back to this</button>}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {pages > 1 && (
        <div className="deploy-tools" style={{ justifyContent: "center", marginTop: 12 }}>
          <button className="btn btn-secondary btn-sm" disabled={page <= 1} onClick={() => setPage(page - 1)}>Newer</button>
          <span className="faint">Page {page} of {pages}</span>
          <button className="btn btn-secondary btn-sm" disabled={page >= pages} onClick={() => setPage(page + 1)}>Older</button>
        </div>
      )}
      {picking && <CommitPicker environmentId={environmentId} onClose={() => setPicking(false)} onStarted={() => { setPicking(false); setPage(1); setRound((n) => n + 1); }} />}
      <ConfirmDialog
        open={!!back}
        title="Go back to this version?"
        description={back ? `${back.git_commit_sha.slice(0, 7)}${back.commit_message ? ` "${back.commit_message.split("\n")[0]}"` : ""} from ${when(back.created_at)} becomes the live version. Only the code goes back: your database and files stay as they are now. The next push deploys the newest code again.` : ""}
        confirmLabel="Go back"
        busy={!!busy}
        onCancel={() => setBack(null)}
        onConfirm={goBack}
      />
    </>
  );
}

function CommitPicker({ environmentId, onClose, onStarted }: { environmentId: string; onClose: () => void; onStarted: () => void }) {
  const toast = useToast();
  const [commits, setCommits] = useState<Commit[] | null>(null);
  const [more, setMore] = useState(false);
  const [live, setLive] = useState("");
  const [page, setPage] = useState(1);
  const [problem, setProblem] = useState("");
  const [find, setFind] = useState("");
  const [busy, setBusy] = useState("");

  const load = useCallback((n: number) => {
    api.commits(environmentId, n)
      .then((r) => { setCommits((old) => (n === 1 ? r.commits : [...(old ?? []), ...r.commits])); setMore(r.more); setLive(r.live); setPage(n); })
      .catch((err) => { setCommits((old) => old ?? []); setProblem(err instanceof ApiError ? err.message : "Could not read the commits."); });
  }, [environmentId]);
  useEffect(() => load(1), [load]);

  const deploy = async (sha: string) => {
    setBusy(sha);
    try { await api.deploy(environmentId, sha); toast("Deploy started. Follow it in the build log.", "success"); onStarted(); }
    catch (err) { toast(err instanceof ApiError ? err.message : "Could not start the deploy.", "error"); setBusy(""); }
  };
  const word = find.trim().toLowerCase();
  const shown = (commits ?? []).filter((c) => !word || c.sha.startsWith(word) || `${c.message} ${c.author}`.toLowerCase().includes(word));
  const typed = /^[0-9a-f]{7,40}$/.test(word) && shown.length === 0;

  return (
    <div className="modal-backdrop" role="presentation" onMouseDown={busy ? undefined : onClose}>
      <div className="confirm-dialog commit-picker" role="dialog" aria-modal="true" aria-labelledby="commits-title" onMouseDown={(e) => e.stopPropagation()} onKeyDown={(e) => e.key === "Escape" && !busy && onClose()}>
        <button className="modal-close" type="button" onClick={onClose} title="Close" disabled={!!busy}><X size={15} /></button>
        <h2 id="commits-title">Deploy a commit</h2>
        <p className="muted">Builds exactly that commit. Your database stays as it is. The next push deploys the newest code again.</p>
        <input className="input" autoFocus aria-label="Find a commit" placeholder="Filter, or paste a commit id" value={find} onChange={(e) => setFind(e.target.value)} />
        {problem && <p className="error-text">{problem}</p>}
        {!commits ? <Skeleton height={160} /> : (
          <ul className="commit-list">
            {shown.map((c) => (
              <li key={c.sha}>
                <div>
                  <div className="commit-message">{c.message || "(no message)"}</div>
                  <div className="faint"><span className="mono">{c.sha.slice(0, 7)}</span> · {c.author}{c.date ? ` · ${when(c.date)}` : ""}{c.url && <> · <a href={c.url} target="_blank" rel="noreferrer" aria-label="Open on GitHub"><ExternalLink size={11} /></a></>}</div>
                </div>
                {c.sha === live ? <span className="faint">live now</span> : <button className="btn btn-secondary btn-sm" disabled={!!busy} onClick={() => deploy(c.sha)}>{busy === c.sha ? "Starting…" : "Deploy"}</button>}
              </li>
            ))}
            {typed && <li><div>Commit <span className="mono">{word.slice(0, 12)}</span></div><button className="btn btn-secondary btn-sm" disabled={!!busy} onClick={() => deploy(word)}>{busy ? "Starting…" : "Deploy"}</button></li>}
            {!shown.length && !typed && !problem && <li className="muted">{word ? "Nothing found in the commits loaded so far." : "No commits. Connect this project to GitHub to choose one."}</li>}
          </ul>
        )}
        {more && <button className="btn btn-secondary btn-sm" type="button" onClick={() => load(page + 1)}>Show older commits</button>}
      </div>
    </div>
  );
}
