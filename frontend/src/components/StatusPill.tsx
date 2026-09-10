export function StatusPill({ status, label }: { status: string; label?: string }) {
  return (
    <span className={`pill pill-${status}`}>
      <span className="pill-dot" />
      {label ?? status.replace(/_/g, " ")}
    </span>
  );
}
