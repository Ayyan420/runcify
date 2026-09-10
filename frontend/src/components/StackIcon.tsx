import { Blocks, Container, FlaskConical, Hexagon, Layers, Zap, type LucideIcon } from "lucide-react";
import type { Stack } from "../api/types";

const LABELS: Record<Stack, string> = {
  odoo: "Odoo",
  node: "Node.js",
  python_django: "Django",
  python_fastapi: "FastAPI",
  python_flask: "Flask",
  dockerfile: "Dockerfile",
};

const COLORS: Record<Stack, string> = {
  odoo: "#714B67",
  node: "#3c873a",
  python_django: "#0c4b33",
  python_fastapi: "#009485",
  python_flask: "#8a8a94",
  dockerfile: "#2496ed",
};

const ICONS: Record<Stack, LucideIcon> = {
  odoo: Blocks,
  node: Hexagon,
  python_django: Layers,
  python_fastapi: Zap,
  python_flask: FlaskConical,
  dockerfile: Container,
};

export function stackLabel(stack: Stack) {
  return LABELS[stack] ?? stack;
}

export function stackColor(stack: Stack) {
  return COLORS[stack] ?? "var(--brand)";
}

export function StackIcon({ stack, size = 20 }: { stack: Stack; size?: number }) {
  const Icon = ICONS[stack] ?? Blocks;
  return <Icon size={size} color={COLORS[stack] ?? "var(--brand)"} strokeWidth={2} />;
}
