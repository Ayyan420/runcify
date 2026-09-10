export function Skeleton({ width = "100%", height = 14 }: { width?: string | number; height?: number }) {
  return <div className="skeleton" style={{ width, height }} />;
}

export function CardSkeleton() {
  return (
    <div className="card card-pad" style={{ display: "flex", flexDirection: "column", gap: 10 }}>
      <Skeleton width="60%" height={16} />
      <Skeleton width="40%" height={12} />
      <Skeleton width="30%" height={20} />
    </div>
  );
}
