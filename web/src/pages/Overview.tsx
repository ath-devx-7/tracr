// Overview: what needs review now (the top of the queue), what tracr found, how well it works, and what it looks for.
import { Link, useNavigate } from "react-router-dom";
import { Bar, BarChart, CartesianGrid, Tooltip, XAxis, YAxis } from "recharts";
import { api, useData, type CaseRow } from "../api";
import { Button, DecisionPill, ErrorBox, KpiStrip, Money, PageHeader, PageLoading, Panel } from "../components/ui";
import { ChartBox } from "../components/charts";
import { PATTERNS, count, day, highOf, patternName, rupees } from "../format";

const TOP_ROWS = 6;
const TOP_PATTERNS = 7;

/** The top cases as a compact table; each row opens its case. */
function TopCases({ cases }: { cases: CaseRow[] }) {
  const navigate = useNavigate();
  return (
    <table className="w-full text-sm">
      <thead>
        <tr className="text-left text-xs text-muted">
          <th className="pb-2 pl-5 font-normal">Case</th>
          <th className="pb-2 text-right font-normal">Priority</th>
          <th className="hidden pb-2 pl-6 font-normal md:table-cell">Pattern consistent with</th>
          <th className="pb-2 pr-5 text-right font-normal sm:pr-0">Money in evidence</th>
          <th className="hidden pb-2 pl-6 pr-5 font-normal sm:table-cell">Decision</th>
        </tr>
      </thead>
      <tbody>
        {cases.map((c) => (
          <tr key={c.case_id} onClick={() => navigate(`/cases/${c.case_id}`)} className="cursor-pointer border-t border-rule hover:bg-[#f7f8fa]">
            <td className="h-12 pl-5">
              <Link to={`/cases/${c.case_id}`} className="font-medium hover:underline" onClick={(e) => e.stopPropagation()}>{c.case_id}</Link>
              <div className="text-xs whitespace-nowrap text-muted">{highOf(c)}</div>
              <div className="pb-2 text-xs sm:hidden"><DecisionPill decision={c.decision} /></div>
            </td>
            <td className="num text-right">{c.score.toFixed(1)}</td>
            <td className="hidden max-w-0 truncate pl-6 text-[#3d3d3d] md:table-cell">{c.patterns.map(patternName).join(", ")}</td>
            <td className="pr-5 text-right sm:pr-0"><Money value={rupees(c.money)} /></td>
            <td className="hidden pl-6 pr-5 sm:table-cell"><DecisionPill decision={c.decision} /></td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

/** "Which patterns drive the cases?" A sorted list with a thin bar under each name, the top one in the accent. */
function PatternList({ patterns, total }: { patterns: { pattern: string; cases: number }[]; total: number }) {
  const most = patterns[0]?.cases ?? 1;
  return (
    <ul className="grid gap-3">
      {patterns.slice(0, TOP_PATTERNS).map((p, k) => (
        <li key={p.pattern} title={PATTERNS[p.pattern]?.meaning}>
          <div className="flex justify-between gap-3 text-sm">
            <span className="truncate">{patternName(p.pattern)}</span>
            <span className="num flex-none text-muted"><span className="text-ink">{p.cases}</span> of {total}</span>
          </div>
          <div className="mt-1.5 h-1.5 rounded-full bg-raised">
            <div className="h-1.5 rounded-full" style={{ width: `${(p.cases / most) * 100}%`, background: k === 0 ? "#1d5fbf" : "#a9bfe0" }} />
          </div>
        </li>
      ))}
    </ul>
  );
}

export function Overview() {
  const meta = useData(api.meta, "meta");
  const overview = useData(api.overview, "overview");
  const cases = useData(api.cases, "cases");
  const navigate = useNavigate();

  const error = meta.error ?? overview.error ?? cases.error;
  if (error) return <><PageHeader title="Overview" /><ErrorBox message={error} retry={() => { meta.reload(); overview.reload(); cases.reload(); }} /></>;
  if (!meta.data || !overview.data || !cases.data) return <PageLoading title="Overview" />;

  const m = meta.data, o = overview.data, all = cases.data;
  const top = all[0];
  const next = all.find((c) => !c.decision);
  const full = o.systems.find((s) => s.System === "Full system");
  const rulesOnly = o.systems.find((s) => s.System === "Rules only");
  const peak = o.high_per_day.reduce((a, b) => (b.high > a.high ? b : a), o.high_per_day[0]);

  return (
    <>
      <PageHeader
        title="Overview"
        sub={
          <>
            {m.not_reviewed} of {m.cases} cases are waiting for review. The highest priority is{" "}
            <Link to={`/cases/${top.case_id}`} className="text-ink underline underline-offset-4">{top.case_id}</Link>{" "}
            (priority {top.score.toFixed(1)}): pattern consistent with {top.patterns.slice(0, 3).map(patternName).join(", ").toLowerCase()}. Review recommended.
          </>
        }
        actions={next && <Button kind="primary" onClick={() => navigate(`/cases/${next.case_id}`)}>Review next case: {next.case_id}</Button>}
      />

      <div className="grid gap-3">
        <KpiStrip
          items={[
            { label: "Cases to review", value: <>{m.not_reviewed}<span className="text-base text-muted"> / {m.cases}</span></>, note: "Ranked by review priority" },
            { label: "High accounts", value: count(o.levels.High), note: "2+ check families agree" },
            { label: "Medium accounts", value: count(o.levels.Medium), note: "Worth a look, not flagged" },
            { label: "Money in case evidence", value: <Money value={rupees(o.money_in_cases)} bold />, note: `${day(m.first_payment)} to ${day(m.last_payment)}` },
          ]}
        />

        <div className="grid gap-3 lg:grid-cols-3">
          <Panel
            className="lg:col-span-2"
            title="Top of the queue"
            aside={<Link to="/cases" className="font-medium text-data hover:underline">All {all.length} cases</Link>}
            flush
          >
            <TopCases cases={all.slice(0, TOP_ROWS)} />
          </Panel>
          <Panel title="Patterns in the cases" aside="Cases showing it">
            <PatternList patterns={o.patterns} total={all.length} />
          </Panel>
        </div>

        <div className="grid gap-3 lg:grid-cols-3">
          <Panel
            className="lg:col-span-2"
            title="Accounts at High, per day"
            aside={`Peak ${peak.high} on ${day(peak.day)}`}
          >
            <ChartBox height={200}>
              <BarChart data={o.high_per_day} margin={{ top: 8, right: 4, bottom: 0, left: -18 }}>
                <CartesianGrid vertical={false} stroke="#eceef1" />
                <XAxis dataKey="day" tickFormatter={day} tick={{ fontSize: 12, fill: "#5f646b" }} tickLine={false} axisLine={{ stroke: "#cfd3d9" }} minTickGap={36} />
                <YAxis allowDecimals={false} tick={{ fontSize: 12, fill: "#5f646b" }} tickLine={false} axisLine={false} />
                <Tooltip cursor={{ fill: "#f2f4f7" }} formatter={(v) => [`${v} accounts`, "High"]} labelFormatter={(d) => day(String(d))} />
                <Bar dataKey="high" fill="#1d5fbf" radius={[2, 2, 0, 0]} isAnimationActive={false} />
              </BarChart>
            </ChartBox>
            <p className="mt-2 text-xs text-muted">
              No account can be High in the first 14 days without group evidence, because the innocent checks need history first.
            </p>
          </Panel>
          <Panel title="Does it work?" aside={<Link to="/evaluation" className="font-medium text-data hover:underline">Evaluation</Link>}>
            {full ? (
              <dl className="grid gap-3 text-sm">
                <div className="flex justify-between gap-3"><dt className="text-muted">Planted rings found</dt><dd className="num font-medium">{full["Rings found"]}</dd></div>
                <div className="flex justify-between gap-3"><dt className="text-muted">Innocent look-alikes at High</dt><dd className="num font-medium">{full["Look-alike accounts High"]}</dd></div>
                <div className="flex justify-between gap-3"><dt className="text-muted">Normal accounts at High</dt><dd className="num font-medium">{full["Normal accounts High"]}</dd></div>
                <div className="flex justify-between gap-3"><dt className="text-muted">Rings in the top 10 cases</dt><dd className="num font-medium">{full["Recall top 10 (%)"]}%</dd></div>
                <div className="flex justify-between gap-3"><dt className="text-muted">Median time to flag a ring</dt><dd className="num font-medium">{full["Median hours to flag"]} hours</dd></div>
                <p className="border-t border-rule pt-3 text-xs leading-[18px] text-muted">
                  Test data the models never trained on. Rules alone found {rulesOnly?.["Rings found"]} rings but put {rulesOnly?.["Normal accounts High"]} normal accounts at High.
                </p>
              </dl>
            ) : (
              <p className="text-sm text-muted">No evaluation yet. Run <code className="font-mono text-[13px]">python -m engine.evaluation</code>.</p>
            )}
          </Panel>
        </div>

        <Panel title="What tracr looks for" aside="An account is High only when 2 or more families agree">
          <div className="grid gap-6 md:grid-cols-3">
            {(["Volume", "Flow", "Group"] as const).map((family) => (
              <div key={family}>
                <h3 className="mb-2 text-sm font-medium">{family} checks</h3>
                <ul className="grid gap-2.5">
                  {Object.entries(PATTERNS).filter(([, p]) => p.family === family).map(([code, p]) => (
                    <li key={code} className="text-[13px] leading-[18px]">
                      <span className="text-ink">{p.name}.</span> <span className="text-muted">{p.meaning}</span>
                    </li>
                  ))}
                </ul>
              </div>
            ))}
          </div>
          <p className="mt-5 border-t border-rule pt-4 text-[13px] leading-[19px] text-muted">
            Money is traced first in, first out: each account spends its oldest money first, so every rupee can be followed hop by hop.
            Two AI models (Isolation Forest and XGBoost) add to the score, and a separate network exposure score spreads suspicion
            to neighbours without ever making anyone High on its own. Every reason is tied to payment IDs.
          </p>
        </Panel>
      </div>
    </>
  );
}
