import { Navigate } from "react-router-dom";
import { isAuthenticated } from "../api/client";
import type { ReactNode } from "react";

export function RequireAuth({ children }: { children: ReactNode }) {
  if (!isAuthenticated()) return <Navigate to="/login" replace />;
  return <>{children}</>;
}
