// Rings: suspicious groups (tight communities scoring 50+) and money loops. Pick one to see its money graph.
import { useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { api, useData, type Level, type Ring } from "../api";
import { GraphKey, MoneyGraph, type Selection } from "../components/MoneyGraph";
import { Empty, ErrorBox, LevelPill, Money, PageHeader, PageLoading, Panel } from "../components/ui";
import { day, dayTime, rupees, rupeesExact } from "../format";

const KINDS = [
  { kind: "group", label: "Suspicious groups" },
  { kind: "loop", label: "Money loops" },
] as const;

/** How many members of a ring are at each level, in words: "3 High · 1 Medium". */
function levelSummary(ring: Ring): string {
  const counts = (["High", "Medium", "Low"] as Level[]).map((level) => [level, ring.members.filter((m) => m.level === level).length] as const);
  return counts.filter(([, n]) => n > 0).map(([level, n]) => `${n} ${level}`).join(" · ");
}

export function Rings() {
  const { data, error, reload } = useData(api.rings, "rings");
  const [kind, setKind] = useState<Ring["kind"]>("group");
  const [pickedId, setPickedId] = useState<string | null>(null);
  const [selected, setSelected] = useState<Selection>(null);
  const shown = useMemo(() => (data ?? []).filter((r) => r.kind === kind), [data, kind]);

  if (error) return <><PageHeader title="Rings" /><ErrorBox message={error} retry={reload} /></>;
  if (!data) return <PageLoading title="Rings" />;

  const ring = shown.find((r) => r.id === pickedId) ?? shown[0];
  const levels = Object.fromEntries((ring?.members ?? []).map((m) => [m.account_id, m.level])) as Record<string, Level>;
  const payments = (ring?.payments ?? []).map((p) => ({ ...p, trail: kind === "loop" }));
  const money = payments.reduce((sum, p) => sum + p.amount, 0);
  const picked = selected?.kind === "payment" ? payments.find((p) => p.txn_id === selected.id) : undefined;

  return (
    <>
      <PageHeader
        title="Rings"
        sub="Tight groups of accounts whose money mostly stays inside, found after removing busy hubs, and money that comes back to where it started. Being in a group raises review priority but never flags anyone on its own."
      />

      <div className="mb-3 inline-flex rounded-lg bg-raised p-1" role="tablist" aria-label="Kind of ring">
        {KINDS.map((k) => {
          const n = data.filter((r) => r.kind === k.kind).length;
          return (
            <button
              key={k.kind}
              type="button"
              role="tab"
              aria-selected={kind === k.kind}
              onClick={() => { setKind(k.kind); setPickedId(null); setSelected(null); }}
              className={`h-8 rounded-md px-3 text-sm transition-colors ${kind === k.kind ? "bg-surface font-medium text-ink ring-1 ring-line" : "text-muted hover:text-ink"}`}
            >
              {k.label} <span className="num text-muted">{n}</span>
            </button>
          );
        })}
      </div>

      {shown.length === 0 ? (
        <Empty>No {kind === "group" ? "group scored 50 or more" : "money loop was found"} in this data.</Empty>
      ) : (
        <div className="grid items-start gap-3 lg:grid-cols-[360px_minmax(0,1fr)]">
          <Panel title={`${shown.length} ${kind === "group" ? "groups" : "loops"}`} aside="Strongest first" flush className="lg:sticky lg:top-6">
            <ul className="max-h-[640px] overflow-y-auto pb-2">
              {shown.map((r) => (
                <li key={r.id}>
                  <button
                    type="button"
                    onClick={() => { setPickedId(r.id); setSelected(null); }}
                    className={`grid w-full gap-0.5 border-t border-rule px-5 py-2.5 text-left transition-colors ${r.id === ring?.id ? "bg-active" : "hover:bg-[#f7f8fa]"}`}
                  >
                    <span className="flex justify-between gap-3 text-sm">
                      <span className="font-medium">{r.members.length} accounts</span>
                      <span className="num">Strength {r.score.toFixed(0)}</span>
                    </span>
                    <span className="flex justify-between gap-3 text-xs text-muted">
                      <span>{levelSummary(r)}</span>
                      <span className="num">{kind === "group" ? `Found ${day(r.found)}` : day(r.found)}</span>
                    </span>
                  </button>
                </li>
              ))}
            </ul>
          </Panel>

          {ring && (
            <div className="grid gap-3">
              <Panel title={kind === "group" ? `Group of ${ring.members.length} accounts` : `Loop through ${ring.members.length} accounts`} aside={<GraphKey trail={kind === "loop"} outside={kind === "group" ? "Outside the group" : "Outside the loop"} />} flush>
                <p className="px-5 pb-3 text-sm leading-[21px] text-[#3d3d3d]">{ring.reason}</p>
                <MoneyGraph payments={payments} levels={levels} selected={selected} onSelect={setSelected} height={440} />
                <p className="border-t border-rule px-5 py-2.5 text-xs text-muted">
                  {picked ? (
                    <>{picked.txn_id}: {picked.from_account} paid {picked.to_account} Rs {rupeesExact(picked.amount)} by {picked.channel} on {dayTime(picked.timestamp)}.</>
                  ) : (
                    <>{payments.length} payments, Rs {rupees(money)} in all. Click a payment for its details.</>
                  )}
                </p>
              </Panel>
              <Panel title="Members" aside={<>Total <Money value={rupees(money)} /></>} flush>
                <table className="w-full text-sm">
                  <tbody>
                    {ring.members.map((m) => (
                      <tr key={m.account_id} className="border-t border-rule">
                        <td className="h-10 pl-5"><Link to={`/accounts/${m.account_id}`} className="font-medium hover:underline">{m.account_id}</Link></td>
                        <td><LevelPill level={m.level} /></td>
                        <td className="num pr-5 text-right text-muted">
                          {payments.filter((p) => p.from_account === m.account_id).length} out · {payments.filter((p) => p.to_account === m.account_id).length} in
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </Panel>
            </div>
          )}
        </div>
      )}
    </>
  );
}
