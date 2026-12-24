import { MailCheck } from "lucide-react";
import { useState } from "react";
import { ApiError } from "../api/client";
import { auth } from "../api/endpoints";

/** Shown on every page until the address is confirmed: without it no project can be created. */
export function ConfirmEmailNote({ email }: { email: string }) {
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);
  const again = async () => {
    setBusy(true);
    try {
      const res = await auth.resendVerification();
      setMessage(res.verified ? "Your address is confirmed already. Reload the page." : "Sent. Look in your spam folder too.");
    } catch (err) {
      setMessage(err instanceof ApiError && err.status === 429 ? "You asked several times already. Try again in an hour." : err instanceof ApiError ? err.message : "The e-mail could not be sent.");
    } finally {
      setBusy(false);
    }
  };
  return (
    <div className="confirm-email" role="status">
      <MailCheck size={18} aria-hidden />
      <span>Confirm your e-mail address to create projects. We sent a link to {email}.</span>
      {message ? <span className="faint">{message}</span> : <button type="button" className="btn btn-sm" onClick={again} disabled={busy}>{busy ? "Sending…" : "Send it again"}</button>}
    </div>
  );
}
