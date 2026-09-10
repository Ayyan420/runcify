export function BarChart({
  points,
  formatTooltip,
}: {
  points: number[];
  formatTooltip?: (value: number, index: number) => string;
}) {
  const max = Math.max(...points, 1);
  return (
    <div className="chart-bars">
      {points.map((v, i) => (
        <div
          key={i}
          className="chart-bar"
          style={{ height: `${Math.max((v / max) * 100, 2)}%` }}
          title={formatTooltip ? formatTooltip(v, i) : String(v)}
        />
      ))}
    </div>
  );
}
