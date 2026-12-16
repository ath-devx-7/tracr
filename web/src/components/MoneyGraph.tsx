// The money graph: accounts as circles coloured by risk level, payments as arrows drawn left to right in the
// direction the money moved. Arrows on a traced trail (chain, loop or scatter-gather) take the one data hue.
import { useEffect, useRef } from "react";
import cytoscape from "cytoscape";
import dagre from "cytoscape-dagre";
import type { Level, Payment } from "../api";
import { rupees } from "../format";

cytoscape.use(dagre);

export type Selection = { kind: "account" | "payment"; id: string } | null;

const NODE_COLOUR: Record<Level | "outside", string> = { High: "#c4242a", Medium: "#d97706", Low: "#7c838c", outside: "#c3c8cf" };
const TRAIL = "#1d5fbf";
const OTHER = "#b8bec6";
const EDGE_LABEL_LIMIT = 40; // above this many payments, amounts show on hover/selection only

/** Cytoscape elements: one node per account, one edge per payment. */
function elements(payments: Payment[], levels: Record<string, Level>) {
  const accounts = new Set(payments.flatMap((p) => [p.from_account, p.to_account]));
  const nodes = [...accounts].map((id) => ({
    data: { id, label: id, colour: NODE_COLOUR[levels[id] ?? "outside"], member: id in levels ? 1 : 0 },
  }));
  const edges = payments.map((p) => ({
    data: { id: p.txn_id, source: p.from_account, target: p.to_account, label: rupees(p.amount), colour: p.trail ? TRAIL : OTHER, width: p.trail ? 2.5 : 1.5 },
  }));
  return [...nodes, ...edges];
}

export function MoneyGraph(props: {
  payments: Payment[];
  levels: Record<string, Level>;
  selected: Selection;
  onSelect: (selection: Selection) => void;
  height?: number;
}) {
  const box = useRef<HTMLDivElement>(null);
  const cy = useRef<cytoscape.Core | null>(null);
  const onSelect = useRef(props.onSelect);
  onSelect.current = props.onSelect; // always call the latest handler without rebuilding the graph

  // Build the graph whenever the payments change
  useEffect(() => {
    if (!box.current) return;
    const showLabels = props.payments.length <= EDGE_LABEL_LIMIT;
    const graph = cytoscape({
      container: box.current,
      elements: elements(props.payments, props.levels),
      layout: { name: "dagre", rankDir: "LR", nodeSep: 28, rankSep: 90, edgeSep: 8 } as cytoscape.LayoutOptions,
      minZoom: 0.2,
      maxZoom: 1.3, // small rings stay at a readable size instead of filling the panel
      style: [
        {
          selector: "node",
          style: {
            "background-color": "data(colour)", width: 22, height: 22, label: "data(label)",
            "font-family": "Geist Variable, system-ui, sans-serif", "font-size": 11, color: "#3d3d3d",
            "text-valign": "bottom", "text-margin-y": 5, "text-background-color": "#ffffff", "text-background-opacity": 0.85,
            "text-background-padding": "1px",
          },
        },
        { selector: "node[member = 1]", style: { width: 28, height: 28, color: "#0a0a0a", "font-weight": 500 } },
        {
          selector: "edge",
          style: {
            width: "data(width)", "line-color": "data(colour)", "target-arrow-color": "data(colour)",
            "target-arrow-shape": "triangle", "arrow-scale": 0.9, "curve-style": "bezier",
            label: showLabels ? "data(label)" : "", "font-family": "Geist Variable, system-ui, sans-serif",
            "font-size": 10, color: "#5f646b", "text-rotation": "autorotate", "text-margin-y": -7,
            "text-background-color": "#ffffff", "text-background-opacity": 0.85,
          },
        },
        { selector: "edge.picked", style: { label: "data(label)", "line-color": "#0a0a0a", "target-arrow-color": "#0a0a0a", width: 3, color: "#0a0a0a", "z-index": 10 } },
        { selector: "node.picked", style: { "border-width": 3, "border-color": "#0a0a0a" } },
        { selector: "edge.near", style: { label: "data(label)" } },
      ],
    });
    graph.on("tap", "node", (e) => onSelect.current({ kind: "account", id: e.target.id() }));
    graph.on("tap", "edge", (e) => onSelect.current({ kind: "payment", id: e.target.id() }));
    graph.on("tap", (e) => { if (e.target === graph) onSelect.current(null); });
    graph.on("mouseover", "node", (e) => e.target.connectedEdges().addClass("near"));
    graph.on("mouseout", "node", (e) => e.target.connectedEdges().removeClass("near"));
    cy.current = graph;
    return () => graph.destroy();
  }, [props.payments]); // levels arrive with the payments, so the payments alone decide a rebuild

  // Mark the selected account or payment
  useEffect(() => {
    const graph = cy.current;
    if (!graph) return;
    graph.elements().removeClass("picked");
    if (props.selected) graph.getElementById(props.selected.id).addClass("picked");
  }, [props.selected, props.payments]);

  return (
    <div className="relative">
      <div ref={box} style={{ height: props.height ?? 520 }} className="w-full" role="img" aria-label="Money graph of the accounts and payments in view" />
      <button
        type="button"
        onClick={() => cy.current?.fit(undefined, 24)}
        className="absolute right-3 top-3 h-8 rounded-md border border-control bg-surface px-2.5 text-[13px] hover:bg-raised"
      >
        Fit to view
      </button>
    </div>
  );
}

/** The graph's key: each swatch is drawn like the mark it explains. */
export function GraphKey({ trail = true, outside = "Outside the case" }: { trail?: boolean; outside?: string }) {
  const dot = (colour: string, label: string) => (
    <span className="inline-flex items-center gap-1.5 whitespace-nowrap">
      <span className="inline-block h-2.5 w-2.5 rounded-full" style={{ background: colour }} />
      {label}
    </span>
  );
  const line = (colour: string, width: number, label: string) => (
    <span className="inline-flex items-center gap-1.5 whitespace-nowrap">
      <span className="inline-block w-5" style={{ height: width, background: colour }} />
      {label}
    </span>
  );
  return (
    <div className="flex flex-wrap gap-x-4 gap-y-1 text-xs text-muted">
      {dot(NODE_COLOUR.High, "High")}
      {dot(NODE_COLOUR.Medium, "Medium")}
      {dot(NODE_COLOUR.outside, outside)}
      {trail && line(TRAIL, 2.5, "Traced money trail")}
      {line(OTHER, 1.5, trail ? "Other evidence payment" : "Payment")}
    </div>
  );
}
