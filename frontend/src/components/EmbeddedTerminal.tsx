import { useEffect, useRef } from "react";
import { Terminal as XTerm } from "@xterm/xterm";
import { FitAddon } from "@xterm/addon-fit";
import "@xterm/xterm/css/xterm.css";
import { environments as environmentsApi } from "../api/endpoints";

// Auto-connects the moment it mounts -- no command shown, no click
// needed, matching the "walk up to a real terminal" flow the dashboard
// is meant to give (the actual security boundary lives entirely
// server-side in environments/termd.py + shell_target()'s isolated
// no-sudo container; this component is just the wire to it).
export function EmbeddedTerminal({ environmentId }: { environmentId: string }) {
  const containerRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const el = containerRef.current;
    if (!el) return;

    const term = new XTerm({
      convertEol: true,
      cursorBlink: true,
      fontSize: 13,
      fontFamily: "'JetBrains Mono', ui-monospace, monospace",
      theme: {
        background: "#0d0d14",
        foreground: "#f0f0f7",
        cursor: "#ff8a5c",
        selectionBackground: "#ff8a5c55",
      },
    });
    const fit = new FitAddon();
    term.loadAddon(fit);
    term.open(el);
    fit.fit();

    let ws: WebSocket | null = null;
    let cancelled = false;
    let resizeObserver: ResizeObserver | null = null;

    const sendResize = () => {
      if (ws && ws.readyState === WebSocket.OPEN) {
        ws.send(JSON.stringify({ type: "resize", cols: term.cols, rows: term.rows }));
      }
    };

    environmentsApi
      .shellTicket(environmentId)
      .then(({ ticket, ws_url }) => {
        if (cancelled) return;
        const url = `${ws_url}${ws_url.includes("?") ? "&" : "?"}ticket=${encodeURIComponent(ticket)}`;
        ws = new WebSocket(url);
        ws.binaryType = "arraybuffer";

        let gotOutput = false;
        ws.onopen = () => {
          fit.fit();
          sendResize();
          term.write("\x1b[90mStarting your shell... the first time can take a minute while the sandbox is prepared.\x1b[0m\r\n");
        };
        ws.onmessage = (event) => {
          if (!gotOutput) {
            gotOutput = true;
            term.write("\x1b[2K\r\x1b[1A\x1b[2K\r"); // wipe the waiting line once the real prompt arrives
          }
          if (typeof event.data === "string") {
            term.write(event.data);
          } else {
            term.write(new Uint8Array(event.data));
          }
        };
        ws.onclose = (event) => {
          term.write(`\r\n\x1b[90m[session ended${event.reason ? `: ${event.reason}` : ""}]\x1b[0m\r\n`);
        };
        ws.onerror = () => {
          term.write("\r\n\x1b[31m[could not reach the shell gateway - it may be off, or this environment is not running]\x1b[0m\r\n");
        };

        // Sent as binary, not text -- text frames are reserved for JSON
        // control messages (resize) on the backend, and a keystroke
        // string can itself be valid JSON (e.g. "1", "true"), which would
        // make a text-frame keystroke ambiguous with a control message.
        const encoder = new TextEncoder();
        term.onData((data) => {
          if (ws && ws.readyState === WebSocket.OPEN) ws.send(encoder.encode(data));
        });

        resizeObserver = new ResizeObserver(() => {
          fit.fit();
          sendResize();
        });
        resizeObserver.observe(el);
      })
      .catch((err) => {
        if (!cancelled) term.write(`\x1b[31mCould not start shell session: ${err.message ?? err}\x1b[0m\r\n`);
      });

    return () => {
      cancelled = true;
      resizeObserver?.disconnect();
      ws?.close();
      term.dispose();
    };
  }, [environmentId]);

  return <div ref={containerRef} className="embedded-terminal" />;
}
