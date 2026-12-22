import { TriangleAlert } from "lucide-react";
import { useState, type FormEvent } from "react";
import { useNavigate } from "react-router-dom";
import { projects as projectsApi } from "../api/endpoints";
import { ApiError } from "../api/client";
import type { Project } from "../api/types";
import { useToast } from "../context/ToastContext";

/** Leave (everyone but the owner) and permanent delete (owner only: name + emailed code). */
export function DangerZone({ project }: { project: Project }) {
  const toast = useToast();
  const navigate = useNavigate();
  const isOwner = project.current_user_role === "owner";
  const [step, setStep] = useState<"idle" | "code" | "leave">("idle");
  const [code, setCode] = useState("");
  const [name, setName] = useState("");
  const [busy, setBusy] = useState(false);

  const fail = (err: unknown, fallback: string) => toast(err instanceof ApiError ? err.message : fallback, "error");

  const requestCode = async () => {
    setBusy(true);
    try {
      await projectsApi.requestDelete(project.id);
      toast("We emailed a 6-digit code to the workspace owner.", "info");
      setStep("code");
    } catch (err) {
      fail(err, "Could not send the code.");
    } finally {
      setBusy(false);
    }
  };

  const confirmDelete = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    try {
      await projectsApi.remove(project.id, name, code);
      toast("Project deleted.", "success");
      navigate("/dashboard");
    } catch (err) {
      fail(err, "Could not delete the project.");
    } finally {
      setBusy(false);
    }
  };

  const confirmLeave = async () => {
    setBusy(true);
    try {
      await projectsApi.leave(project.id);
      toast("You left the project.", "success");
      navigate("/dashboard");
    } catch (err) {
      fail(err, "Could not leave the project.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="card card-pad" style={{ marginTop: 16, borderColor: "var(--danger, #ef4444)" }}>
      <h2 style={{ display: "flex", alignItems: "center", gap: 8, marginBottom: 6 }}>
        <TriangleAlert size={17} /> Danger zone
      </h2>

      {!isOwner ? (
        step === "leave" ? (
          <div>
            <p style={{ marginBottom: 10 }}>You will lose access to {project.name}. An owner can invite you again.</p>
            <button className="btn btn-danger" onClick={confirmLeave} disabled={busy}>
              Yes, leave
            </button>{" "}
            <button className="btn btn-secondary" onClick={() => setStep("idle")}>
              Cancel
            </button>
          </div>
        ) : (
          <button className="btn btn-secondary" onClick={() => setStep("leave")}>
            Leave project
          </button>
        )
      ) : step === "code" ? (
        <form onSubmit={confirmDelete}>
          <p className="muted" style={{ marginBottom: 10 }}>
            This permanently deletes the project, its environments and their data. Backups are removed with it.
          </p>
          <div className="form-field">
            <label>Type the project name: {project.name}</label>
            <input className="input" required value={name} onChange={(e) => setName(e.target.value)} />
          </div>
          <div className="form-field">
            <label>6-digit code from the email</label>
            <input
              className="input"
              inputMode="numeric"
              maxLength={6}
              required
              value={code}
              onChange={(e) => setCode(e.target.value.replace(/\D/g, ""))}
            />
          </div>
          <button className="btn btn-danger" type="submit" disabled={busy || name.trim() !== project.name.trim() || code.length !== 6}>
            Delete this project forever
          </button>{" "}
          <button className="btn btn-secondary" type="button" onClick={() => setStep("idle")}>
            Cancel
          </button>
        </form>
      ) : (
        <>
          <p className="muted" style={{ marginBottom: 10 }}>
            Deleting needs a code we email to the workspace owner, and the project's exact name.
          </p>
          <button className="btn btn-danger" onClick={requestCode} disabled={busy}>
            Delete project…
          </button>
        </>
      )}
    </div>
  );
}
