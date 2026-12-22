import { LifeBuoy, Send } from "lucide-react";
import { useCallback, useEffect, useState, type FormEvent } from "react";
import { support, projects as projectsApi } from "../api/endpoints";
import { ApiError, downloadFile } from "../api/client";
import type { Project, SupportTicket } from "../api/types";
import { Breadcrumbs } from "../components/Breadcrumbs";
import { EmptyState } from "../components/EmptyState";
import { Skeleton } from "../components/Skeleton";
import { useToast } from "../context/ToastContext";

const statusLabel: Record<SupportTicket["status"], string> = { open: "Open", answered: "Answered", closed: "Closed" };

function NewTicket({ projects, onCreated }: { projects: Project[]; onCreated: (t: SupportTicket) => void }) {
  const toast = useToast();
  const [subject, setSubject] = useState("");
  const [message, setMessage] = useState("");
  const [priority, setPriority] = useState("normal");
  const [project, setProject] = useState("");
  const [files, setFiles] = useState<File[]>([]);
  const [busy, setBusy] = useState(false);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    try {
      const t = await support.open({ subject, message, priority, project: project || null }, files);
      toast("Ticket sent. We'll reply by email and here.", "success");
      setSubject(""); setMessage(""); setFiles([]);
      onCreated(t);
    } catch (err) {
      toast(err instanceof ApiError ? err.message : "Could not send the ticket.", "error");
    } finally {
      setBusy(false);
    }
  };

  return (
    <form className="card card-pad" onSubmit={submit}>
      <h2 style={{ marginBottom: 14 }}>New ticket</h2>
      <div className="form-field">
        <label>Subject</label>
        <input className="input" required maxLength={200} value={subject} onChange={(e) => setSubject(e.target.value)} />
      </div>
      <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 12 }}>
        <div className="form-field">
          <label>Project (optional)</label>
          <select className="input" value={project} onChange={(e) => setProject(e.target.value)}>
            <option value="">None</option>
            {projects.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
          </select>
        </div>
        <div className="form-field">
          <label>Priority</label>
          <select className="input" value={priority} onChange={(e) => setPriority(e.target.value)}>
            <option value="low">Low</option>
            <option value="normal">Normal</option>
            <option value="high">High</option>
            <option value="urgent">Urgent</option>
          </select>
        </div>
      </div>
      <div className="form-field">
        <label>What happened?</label>
        <textarea className="input" rows={5} required maxLength={10000} value={message} onChange={(e) => setMessage(e.target.value)} />
      </div>
      <div className="form-field">
        <label>Screenshots or logs (up to 3 files, 5 MB each)</label>
        <input className="input" type="file" multiple accept="image/*,application/pdf,text/plain,.log,.txt" onChange={(e) => setFiles(Array.from(e.target.files ?? []).slice(0, 3))} />
      </div>
      <button className="btn" type="submit" disabled={busy}><Send size={14} /> {busy ? "Sending…" : "Send ticket"}</button>
    </form>
  );
}

function Thread({ id, onChanged }: { id: string; onChanged: () => void }) {
  const toast = useToast();
  const [ticket, setTicket] = useState<SupportTicket | null>(null);
  const [reply, setReply] = useState("");
  const [replyFiles, setReplyFiles] = useState<File[]>([]);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    setTicket(null);
    support.get(id).then(setTicket).catch(() => toast("Could not load the ticket.", "error"));
  }, [id, toast]);

  const run = async (fn: () => Promise<SupportTicket>) => {
    setBusy(true);
    try {
      setTicket(await fn());
      setReply("");
      onChanged();
    } catch (err) {
      toast(err instanceof ApiError ? err.message : "Something went wrong.", "error");
    } finally {
      setBusy(false);
    }
  };

  if (!ticket) return <Skeleton height={160} />;
  return (
    <div className="card card-pad">
      <h2 style={{ marginBottom: 4 }}>{ticket.subject}</h2>
      <p className="muted" style={{ marginBottom: 14 }}>
        {statusLabel[ticket.status]} · {ticket.priority} priority{ticket.project_name ? ` · ${ticket.project_name}` : ""}
      </p>
      <div style={{ display: "grid", gap: 10, marginBottom: 14 }}>
        {ticket.messages?.map((m) => (
          <div key={m.id} className="card card-pad" style={{ marginLeft: m.is_staff_reply ? 0 : 32, marginRight: m.is_staff_reply ? 32 : 0 }}>
            <div className="muted" style={{ fontSize: "0.78rem", marginBottom: 4 }}>
              {m.is_staff_reply ? "Support" : "You"} · {new Date(m.created_at).toLocaleString()}
            </div>
            <div style={{ whiteSpace: "pre-wrap" }}>{m.body}</div>
            {m.attachments?.length > 0 && (
              <div style={{ marginTop: 8, display: "flex", gap: 6, flexWrap: "wrap" }}>
                {m.attachments.map((a) => (
                  <button key={a.id} className="btn btn-secondary btn-sm" onClick={() => downloadFile(`/support/attachments/${a.id}/`, a.name).catch(() => toast("Could not download the file.", "error"))}>
                    {a.name} ({Math.max(1, Math.round(a.size / 1024))} KB)
                  </button>
                ))}
              </div>
            )}
          </div>
        ))}
      </div>
      {ticket.status === "closed" ? (
        <div className="muted">
          <p>Closed. {ticket.rating ? "Thanks for rating." : "How was the help?"} Reply below to reopen it.</p>
          <div className="star-row" role="radiogroup" aria-label="Rate this help">
            {[1, 2, 3, 4, 5].map((n) => (
              <button key={n} type="button" role="radio" aria-checked={ticket.rating === n} aria-label={`${n} star${n > 1 ? "s" : ""}`} className={`star${(ticket.rating ?? 0) >= n ? " on" : ""}`} onClick={() => run(() => support.rate(id, n, ticket.rating_comment ?? ""))}>★</button>
            ))}
          </div>
          {ticket.rating_comment ? <p className="faint">“{ticket.rating_comment}”</p> : null}
        </div>
      ) : null}
      <form onSubmit={(e) => { e.preventDefault(); run(() => support.reply(id, reply, replyFiles).then((t) => { setReplyFiles([]); return t; })); }}>
        <textarea className="input" rows={3} required placeholder="Write a reply…" value={reply} onChange={(e) => setReply(e.target.value)} />
        <input className="input" style={{ marginTop: 6 }} type="file" multiple accept="image/*,application/pdf,text/plain,.log,.txt" onChange={(e) => setReplyFiles(Array.from(e.target.files ?? []).slice(0, 3))} />
        <div style={{ display: "flex", gap: 8, marginTop: 8 }}>
          <button className="btn" type="submit" disabled={busy || !reply.trim()}>Reply</button>
          {ticket.status !== "closed" && (
            <>
              <select className="input" style={{ width: "auto" }} defaultValue="" onChange={(e) => run(() => support.close(id, e.target.value ? Number(e.target.value) : undefined))} disabled={busy}>
                <option value="" disabled>Close ticket…</option>
                <option value="5">Close, 5 stars</option>
                <option value="4">Close, 4 stars</option>
                <option value="3">Close, 3 stars</option>
                <option value="2">Close, 2 stars</option>
                <option value="1">Close, 1 star</option>
              </select>
            </>
          )}
        </div>
      </form>
    </div>
  );
}

export function SupportPage() {
  const [tickets, setTickets] = useState<SupportTicket[] | null>(null);
  const [projects, setProjects] = useState<Project[]>([]);
  const [selected, setSelected] = useState<string | null>(null);
  const [creating, setCreating] = useState(false);

  const load = useCallback(() => support.list().then((r) => setTickets(r.results)), []);
  useEffect(() => {
    load();
    projectsApi.list().then((r) => setProjects(r.results)).catch(() => {});
  }, [load]);

  return (
    <div className="page" style={{ maxWidth: 1080 }}>
      <Breadcrumbs items={[{ label: "Projects", to: "/dashboard" }, { label: "Support" }]} />
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 20 }}>
        <h1>Support</h1>
        <button className="btn" onClick={() => { setCreating(true); setSelected(null); }}>New ticket</button>
      </div>
      <div style={{ display: "grid", gridTemplateColumns: "minmax(240px, 340px) 1fr", gap: 16, alignItems: "start" }}>
        <div className="card card-pad">
          {!tickets ? (
            <Skeleton height={120} />
          ) : tickets.length === 0 ? (
            <EmptyState icon={LifeBuoy} title="No tickets yet" description="Open one and we'll answer by email and here." />
          ) : (
            <div style={{ display: "grid", gap: 6 }}>
              {tickets.map((t) => (
                <button
                  key={t.id}
                  className={`btn btn-secondary ${selected === t.id ? "active" : ""}`}
                  style={{ justifyContent: "space-between", textAlign: "left" }}
                  onClick={() => { setSelected(t.id); setCreating(false); }}
                >
                  <span style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{t.subject}</span>
                  <span className="muted" style={{ fontSize: "0.75rem" }}>{statusLabel[t.status]}</span>
                </button>
              ))}
            </div>
          )}
        </div>
        {selected ? (
          <Thread id={selected} onChanged={load} />
        ) : creating || (tickets && tickets.length === 0) ? (
          <NewTicket projects={projects} onCreated={(t) => { setCreating(false); setSelected(t.id); load(); }} />
        ) : (
          <div className="card card-pad muted">Pick a ticket to read it, or open a new one.</div>
        )}
      </div>
    </div>
  );
}
