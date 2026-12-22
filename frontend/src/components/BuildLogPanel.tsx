import { Terminal } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { environments as api } from "../api/endpoints";

/**
 * Live output of the current or latest deploy. Polls while the deploy is
 * running; shows nothing when there is no recent log (for example after the
 * cache expired, or with the simulated engine).
 */
export function BuildLogPanel({ environmentId }: { environmentId: string }) {
  const [lines, setLines] = useState<string[]>([]);
  const [state, setState] = useState<{ active: boolean; done: boolean; ok: boolean | null }>({ active: false, done: true, ok: null });
  const offset = useRef(0);
  const box = useRef<HTMLPreElement>(null);

  useEffect(() => {
    let stopped = false;
    let timer: ReturnType<typeof setTimeout>;
    offset.current = 0;
    setLines([]);

    const tick = async () => {
      try {
        const res = await api.buildLog(environmentId, offset.current);
        if (stopped) return;
        if (res.lines.length) setLines((cur) => [...cur, ...res.lines]);
        offset.current = res.next_offset;
        setState({ active: res.active, done: res.done, ok: res.ok });
        // Poll fast while building; slowly afterwards so a new deploy is noticed.
        timer = setTimeout(tick, res.active ? 1500 : 8000);
      } catch {
        if (!stopped) timer = setTimeout(tick, 15000);
      }
    };
    tick();
    return () => {
      stopped = true;
      clearTimeout(timer);
    };
  }, [environmentId]);

  useEffect(() => {
    if (box.current) box.current.scrollTop = box.current.scrollHeight;
  }, [lines]);

  if (lines.length === 0) return null;
  const label = state.active ? "Deploying…" : state.ok ? "Last deploy: succeeded" : state.ok === false ? "Last deploy: failed" : "Last deploy";
  return (
    <div className="card card-pad" style={{ marginBottom: 16 }}>
      <h3 style={{ display: "flex", gap: 6, alignItems: "center", marginBottom: 8 }}>
        <Terminal size={15} /> {label}
      </h3>
      <pre
        ref={box}
        style={{
          maxHeight: 280,
          overflow: "auto",
          margin: 0,
          padding: 12,
          borderRadius: 8,
          background: "#0b1020",
          color: "#d6deeb",
          fontSize: "0.78rem",
          whiteSpace: "pre-wrap",
          wordBreak: "break-word",
        }}
      >
        {lines.join("\n")}
      </pre>
    </div>
  );
}
