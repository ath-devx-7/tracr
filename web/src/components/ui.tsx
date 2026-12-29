// Small building blocks shared by every page: header, panels, pills, KPI strip, buttons and data states.
import type { ReactNode } from "react";
import { Link } from "react-router-dom";
import type { Level } from "../api";
import { PATTERNS, decisionLabel, patternName } from "../format";

/** The page title row: optional breadcrumb, the h1, one sentence about the data, and actions on the right. */
export function PageHeader(props: { title: ReactNode; sub?: ReactNode; crumb?: { to: string; label: string }; actions?: ReactNode }) {
  return (
    <header className="mb-6 flex flex-wrap items-end justify-between gap-4">
      <div className="min-w-0">
        {props.crumb && (
          <Link to={props.crumb.to} className="mb-1 inline-block text-[13px] text-muted hover:text-ink">
            ← {props.crumb.label}
          </Link>
        )}
        <h1 className="text-2xl font-semibold tracking-[-0.01em]">{props.title}</h1>
        {props.sub && <p className="mt-1 max-w-[760px] text-[15px] leading-[22px] text-muted">{props.sub}</p>}
      </div>
      {props.actions && <div className="flex flex-none items-center gap-2">{props.actions}</div>}
    </header>
  );
}

/** A white card with a 16px title, an optional right-hand note or action, and its content. */
export function Panel(props: { title?: ReactNode; aside?: ReactNode; children: ReactNode; className?: string; flush?: boolean }) {
  return (
    <section className={`min-w-0 rounded-xl border border-line bg-surface shadow-card ${props.className ?? ""}`}>
      {(props.title || props.aside) && (
        <div className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-2 px-5 pt-4">
          <h2 className="text-base font-semibold">{props.title}</h2>
          {props.aside && <div className="text-[13px] text-muted">{props.aside}</div>}
        </div>
      )}
      <div className={props.flush ? "pt-3" : "px-5 pb-5 pt-3"}>{props.children}</div>
    </section>
  );
}

const LEVEL_STYLE: Record<Level, string> = {
  High: "bg-[#ffedea] text-[#831c1e]",
  Medium: "bg-[#fff4e0] text-[#8a3b06]",
  Low: "bg-raised text-[#3d3d3d]",
};

/** Risk level as a pale pill with dark text of the same hue. */
export function LevelPill({ level }: { level: Level | null }) {
  if (!level) return <span className="text-muted">—</span>;
  return <span className={`inline-flex h-5 flex-none items-center rounded px-1.5 text-xs font-medium whitespace-nowrap ${LEVEL_STYLE[level]}`}>{level}</span>;
}

/** Analyst decision as a short pill; not reviewed stays plain grey text. */
export function DecisionPill({ decision }: { decision: string | null }) {
  const label = decisionLabel(decision);
  if (!decision) return <span className="whitespace-nowrap text-muted">{label}</span>;
  const style = label === "Escalated" ? LEVEL_STYLE.High : label === "Closed" ? "bg-[#dcfae5] text-[#04250e]" : LEVEL_STYLE.Medium;
  return <span className={`inline-flex h-5 items-center rounded px-1.5 text-xs font-medium whitespace-nowrap ${style}`}>{label}</span>;
}

/** A check's plain name as a neutral chip; hovering shows what it means. */
export function PatternChip({ code }: { code: string }) {
  return (
    <span title={PATTERNS[code]?.meaning} className="inline-flex h-6 flex-none items-center rounded border border-line bg-surface px-2 text-xs whitespace-nowrap text-[#3d3d3d]">
      {patternName(code)}
    </span>
  );
}

/** One container split into equal cells by 1px dividers: a label over each value. */
export function KpiStrip({ items }: { items: { label: string; value: ReactNode; note?: ReactNode }[] }) {
  return (
    <div className="grid grid-cols-2 gap-px overflow-hidden rounded-xl border border-line bg-line shadow-card md:grid-flow-col md:auto-cols-fr md:grid-cols-none [&>:last-child:nth-child(odd)]:col-span-2 md:[&>:last-child:nth-child(odd)]:col-span-1">
      {items.map((item) => (
        <div key={item.label} className="min-w-0 bg-surface px-4 py-4 md:px-5">
          <div className="text-[13px] text-muted">{item.label}</div>
          <div className="num mt-1 truncate text-[19px] leading-8 font-semibold tracking-[-0.01em] md:text-[26px]">{item.value}</div>
          {item.note && <div className="mt-0.5 truncate text-xs text-muted">{item.note}</div>}
        </div>
      ))}
    </div>
  );
}

/** Rupee amount with a small grey "Rs" before it. */
export function Money({ value, bold }: { value: string; bold?: boolean }) {
  return (
    <span className="num whitespace-nowrap">
      <span className="mr-1 text-[0.75em] font-normal text-muted">Rs</span>
      <span className={bold ? "font-bold" : undefined}>{value}</span>
    </span>
  );
}

/** Buttons: one near-black primary per screen, white secondary, plain text tertiary. */
export function Button(props: { kind?: "primary" | "secondary" | "text"; onClick?: () => void; disabled?: boolean; children: ReactNode; type?: "button" | "submit" }) {
  const kind = props.kind ?? "secondary";
  const style = {
    primary: "bg-ink text-white hover:bg-[#2a2a2a] active:bg-black",
    secondary: "border border-control bg-surface text-ink hover:bg-raised active:bg-active",
    text: "px-1 text-ink underline-offset-4 hover:underline",
  }[kind];
  return (
    <button
      type={props.type ?? "button"}
      onClick={props.onClick}
      disabled={props.disabled}
      className={`inline-flex h-9 items-center justify-center gap-2 rounded-md px-3.5 text-sm font-medium whitespace-nowrap transition-colors disabled:cursor-not-allowed disabled:opacity-60 ${style}`}
    >
      {props.children}
    </button>
  );
}

/** A grey bar the size of the text it stands in for, while data loads. */
export function Skeleton({ className }: { className?: string }) {
  return <span className={`block rounded bg-raised ${className ?? "h-4 w-full"}`} />;
}

/** The loading state of a whole page: the frame with grey bars where the blocks will be. */
export function PageLoading({ title }: { title: string }) {
  return (
    <div aria-busy="true">
      <PageHeader title={title} sub={<Skeleton className="mt-1 h-4 w-80" />} />
      <div className="grid gap-3">
        <Skeleton className="h-[86px] w-full rounded-lg" />
        <div className="grid gap-3 lg:grid-cols-3">
          <Skeleton className="h-72 rounded-lg lg:col-span-2" />
          <Skeleton className="h-72 rounded-lg" />
        </div>
      </div>
    </div>
  );
}

/** A failed load: what failed, in one sentence, and a retry. */
export function ErrorBox({ message, retry }: { message: string; retry?: () => void }) {
  return (
    <div role="alert" className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-[#f3c9c5] bg-[#fff6f5] px-4 py-3 text-sm">
      <span>
        <span className="font-medium text-[#831c1e]">Couldn't load this.</span> {message}. Is the API running? (<code className="font-mono text-[13px]">uvicorn api.main:app --port 8000</code>)
      </span>
      {retry && <Button kind="text" onClick={retry}>Retry</Button>}
    </div>
  );
}

/** An empty block keeps its frame and says why in one sentence. */
export function Empty({ children }: { children: ReactNode }) {
  return <div className="rounded-md border border-dashed border-control px-4 py-3 text-sm text-muted">{children}</div>;
}
