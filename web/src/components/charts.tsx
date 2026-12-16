// A fixed-height box that makes a Recharts chart fill its card's width.
import type { ReactElement } from "react";
import { ResponsiveContainer } from "recharts";

export function ChartBox({ height, children }: { height: number; children: ReactElement }) {
  return (
    <div style={{ height }} className="w-full">
      <ResponsiveContainer width="100%" height="100%">{children}</ResponsiveContainer>
    </div>
  );
}
