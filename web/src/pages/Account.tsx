// Account: one account's score and network exposure per day, its signals with the payments behind each,
// the innocent explanations checked, and its latest payments.
import { useState } from "react";
import { Link, useParams } from "react-router-dom";
import { CartesianGrid, Line, LineChart, ReferenceLine, Tooltip, XAxis, YAxis } from "recharts";
import { api, useData } from "../api";
import { ChartBox } from "../components/charts";
import { Empty, ErrorBox, KpiStrip, LevelPill, Money, PageHeader, PageLoading, Panel } from "../components/ui";
import { PATTERNS, day, dayTime, dayYear, epoch, patternName, rupeesExact } from "../format";

const EVIDENCE_SHOWN = 6; // payment IDs listed per signal before "+n more"

export function AccountPage() {
  const { accountId = "" } = useParams();
  const { data, error, reload } = useData(() => api.account(accountId), accountId);
  const [openSignal, setOpenSignal] = useState<number | null>(null);

  if (error) return <><PageHeader title={`Account ${accountId}`} crumb={{ to: "/accounts", label: "Accounts" }} /><ErrorBox message={error} retry={reload} /></>;
  if (!data) return <PageLoading title={`Account ${accountId}`} />;

  const a = data;
  const families = new Set(a.signals.map((s) => s.family));

  return (
    <>
      <PageHeader
        crumb={{ to: "/accounts", label: "Accounts" }}
        title={<span className="inline-flex items-center gap-3">Account {a.account_id} <LevelPill level={a.level} /></span>}
        sub={
          a.signals.length
            ? <>{a.signals.length} signals from {families.size} {families.size === 1 ? "family" : "families"} of checks ({[...families].join(", ")}).{a.level === "High" ? " Pattern consistent with mule activity, review recommended." : ""}</>
            : "No check has fired for this account."
        }
      />

      <div className="grid gap-3">
        <KpiStrip
          items={[
            { label: "Type", value: <span className="capitalize">{a.type}</span> },
            { label: "Opened", value: dayYear(a.opened_on) },
            { label: "Best score", value: a.best_score === null ? "—" : a.best_score.toFixed(1), note: "Review priority, 0 to 100" },
            {
              label: "In cases",
              value: a.cases.length ? a.cases.map((c) => <Link key={c} to={`/cases/${c}`} className="mr-2 underline underline-offset-4">{c}</Link>) : "—",
            },
          ]}
        />

        <div className="grid items-start gap-3 lg:grid-cols-3">
          <Panel className="lg:col-span-2" title="Score and network exposure per day" aside={
            <span className="inline-flex gap-4 text-xs">
              <span className="inline-flex items-center gap-1.5"><span className="h-0.5 w-4 bg-data" />Account score</span>
              <span className="inline-flex items-center gap-1.5"><span className="h-0.5 w-4 bg-[#8a8f96]" />Network exposure</span>
            </span>
          }>
            {a.series.length ? (
              <>
                <ChartBox height={220}>
                  <LineChart data={a.series.map((row) => ({ ...row, t: epoch(row.midnight) }))} margin={{ top: 8, right: 12, bottom: 0, left: -18 }}>
                    <CartesianGrid stroke="#eceef1" vertical={false} />
                    <XAxis dataKey="t" type="number" scale="time" domain={["dataMin", "dataMax"]} tickFormatter={(t) => day(new Date(t).toISOString())} tick={{ fontSize: 12, fill: "#5f646b" }} tickLine={false} axisLine={{ stroke: "#cfd3d9" }} minTickGap={40} />
                    <YAxis domain={[0, 100]} ticks={[0, 25, 50, 75, 100]} tick={{ fontSize: 12, fill: "#5f646b" }} tickLine={false} axisLine={false} />
                    <ReferenceLine y={70} stroke="#5f646b" strokeDasharray="3 3" label={{ value: "High needs 70+ and 2 families", position: "insideTopLeft", fontSize: 11, fill: "#5f646b" }} />
                    <Tooltip labelFormatter={(t) => day(new Date(Number(t)).toISOString())} formatter={(v, name) => [v === null ? "—" : Number(v).toFixed(1), name === "score" ? "Account score" : "Network exposure"]} />
                    <Line dataKey="score" stroke="#1d5fbf" strokeWidth={2} dot={false} connectNulls={false} isAnimationActive={false} />
                    <Line dataKey="exposure" stroke="#8a8f96" strokeWidth={1.5} dot={false} isAnimationActive={false} />
                  </LineChart>
                </ChartBox>
                <p className="mt-2 text-xs text-muted">Scores are computed each midnight from the 7 days before it; gaps are days with no signal. Network exposure never makes an account High on its own.</p>
              </>
            ) : (
              <Empty>No score yet: this account set off no check.</Empty>
            )}
          </Panel>
          <Panel title="Innocent explanations checked" aside="Best day">
            {a.checks.length ? (
              <ul className="grid gap-3 text-[13px] leading-[19px] text-[#3d3d3d]">
                {a.checks.map((c) => <li key={c}>{c}</li>)}
              </ul>
            ) : (
              <Empty>No checks recorded for this account.</Empty>
            )}
            <p className="mt-4 border-t border-rule pt-3 text-xs leading-[18px] text-muted">If an innocent explanation fits, the account is capped at Medium and the check is listed in its case.</p>
          </Panel>
        </div>

        <Panel title={`Signals (${a.signals.length})`} aside="Newest first · click one for its payments" flush>
          {a.signals.length === 0 ? (
            <div className="px-5 pb-5"><Empty>No signals for this account.</Empty></div>
          ) : (
            <ul>
              {a.signals.map((s, k) => (
                <li key={k} className="border-t border-rule">
                  <button type="button" onClick={() => setOpenSignal(openSignal === k ? null : k)} aria-expanded={openSignal === k} className="grid w-full gap-1 px-5 py-3 text-left hover:bg-[#f7f8fa]">
                    <span className="flex items-baseline justify-between gap-3 text-sm">
                      <span><span className="font-medium" title={PATTERNS[s.signal]?.meaning}>{patternName(s.signal)}</span> <span className="text-muted">· {s.family}</span></span>
                      <span className="num flex-none text-muted">Strength <span className="text-ink">{s.strength.toFixed(0)}</span> · {dayTime(s.time)}</span>
                    </span>
                    <span className="text-[13px] leading-[19px] text-[#3d3d3d]">{s.reason}</span>
                  </button>
                  {openSignal === k && (
                    <div className="px-5 pb-3 text-[13px]">
                      <span className="text-muted">Evidence payments: </span>
                      <span className="font-mono">{s.evidence.slice(0, EVIDENCE_SHOWN).join(", ")}</span>
                      {s.evidence.length > EVIDENCE_SHOWN && <span className="text-muted"> +{s.evidence.length - EVIDENCE_SHOWN} more</span>}
                    </div>
                  )}
                </li>
              ))}
            </ul>
          )}
        </Panel>

        <Panel title="Payments" aside={a.total_payments > a.payments.length ? `Latest ${a.payments.length} of ${a.total_payments}` : `${a.total_payments} in all, newest first`} flush>
          <div className="overflow-x-auto">
            <table className="w-full min-w-[720px] text-sm">
              <thead>
                <tr className="text-left text-xs text-muted">
                  <th className="pb-2 pl-5 font-normal">Payment</th>
                  <th className="pb-2 font-normal">When</th>
                  <th className="pb-2 font-normal">Direction</th>
                  <th className="pb-2 font-normal">Other account</th>
                  <th className="pb-2 font-normal">Channel</th>
                  <th className="pb-2 pr-5 text-right font-normal">Amount</th>
                </tr>
              </thead>
              <tbody>
                {a.payments.map((p) => {
                  const incoming = p.to_account === a.account_id;
                  const other = incoming ? p.from_account : p.to_account;
                  return (
                    <tr key={p.txn_id} className="border-t border-rule">
                      <td className="h-10 pl-5 font-mono text-[13px]">{p.txn_id}</td>
                      <td className="num whitespace-nowrap">{dayTime(p.timestamp)}</td>
                      <td className="text-[#3d3d3d]">{incoming ? "In" : "Out"}</td>
                      <td>{other === "CASH" ? <span className="text-muted">Cash</span> : <Link to={`/accounts/${other}`} className="hover:underline">{other}</Link>}</td>
                      <td>{p.channel}</td>
                      <td className="pr-5 text-right"><Money value={`${incoming ? "+" : "−"}${rupeesExact(p.amount)}`} /></td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </Panel>
      </div>
    </>
  );
}
