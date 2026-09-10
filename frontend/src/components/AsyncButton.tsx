// Wraps a plain <button> for any action that fires a backend request.
// Fixes a real, repeated bug: buttons across the dashboard (credential
// submit, cancel, deploy, merge/rebase, restore, invite, etc.) gave no
// visual feedback while the request was in flight, and stayed clickable,
// so a slow response invited the user to click again -- firing the same
// mutation (invite, deploy, restore, payment) more than once.
//
// This button tracks its own in-flight state from the promise its onClick
// returns: it disables itself and swaps in a spinner the instant it's
// clicked, and re-enables only after the promise settles (or immediately,
// for a synchronous/non-promise onClick). A second click while pending is
// ignored outright, so this also holds even if the caller forgets to
// disable anything itself.
import { Loader2 } from "lucide-react";
import { forwardRef, useState } from "react";
import type { ButtonHTMLAttributes } from "react";

interface AsyncButtonProps extends Omit<ButtonHTMLAttributes<HTMLButtonElement>, "onClick"> {
  onClick?: (e: React.MouseEvent<HTMLButtonElement>) => unknown | Promise<unknown>;
  pendingLabel?: React.ReactNode;
}

export const AsyncButton = forwardRef<HTMLButtonElement, AsyncButtonProps>(
  ({ onClick, pendingLabel, children, disabled, ...rest }, ref) => {
    const [pending, setPending] = useState(false);

    const handleClick = async (e: React.MouseEvent<HTMLButtonElement>) => {
      if (pending || !onClick) return;
      const result = onClick(e);
      if (result && typeof (result as Promise<unknown>).then === "function") {
        setPending(true);
        try {
          await result;
        } finally {
          setPending(false);
        }
      }
    };

    return (
      <button ref={ref} {...rest} disabled={disabled || pending} aria-busy={pending} onClick={handleClick}>
        {pending ? (
          <>
            <Loader2 size={14} className="spin" />
            {pendingLabel ?? children}
          </>
        ) : (
          children
        )}
      </button>
    );
  },
);
AsyncButton.displayName = "AsyncButton";
