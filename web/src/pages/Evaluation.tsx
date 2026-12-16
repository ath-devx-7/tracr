// Evaluation: how well tracr finds the planted rings without flagging innocent look-alikes, compared with simpler
// systems, with one part removed at a time, and how fast it runs on IBM's 4.5 million payments.
import { api, useData, type EvalTable } from "../api";
import { Empty, ErrorBox, PageHeader, PageLoading, Panel } from "../components/ui";

// One sentence per table on what it shows
const ABOUT: Record<string, string> = {
  systems: "The same test data scored three ways. Rules only gives the check families the full weight; the full system adds both AI models.",
  rings_by_type: "Test rings found by each system, per planted scenario. Scatter-gather was held out of training, so all 6 are unseen by the models.",
  ablations: "The full system with one part switched off at a time, to show what each part adds.",
  sensitivity: "On validation data only. The High cut-off and the family/AI weights were checked here, not tuned, to avoid overfitting. 'In use' marks today's setting.",
  ibm_scale: "IBM HI-Small (4,487,133 payments) on one machine with 16 cores and 15 GB of RAM. Rule checks were timed on the first 500,000 payments only.",
};

// What each metric means, for the key at the top
const TERMS = [
  ["Rings found", "A planted ring counts as found when one case holds at least half of its accounts."],
  ["Precision top K", "Of the top K cases, the share that hold planted fraud accounts."],
  ["Recall top K", "Of the planted rings, the share found within the top K cases."],
  ["Look-alikes at High", "Innocent accounts built to look suspicious (payroll, chit fund, fundraiser…) that reached High."],
  ["Median hours to flag", "From a ring's first payment to the first midnight one of its accounts is High."],
];

// Plain names for the planted scenarios
const SCENARIOS: Record<string, string> = {
  mule_ring: "Victim-fed mule ring",
  layering_chain: "Layering chain",
  money_loop: "Money loop",
  scatter_gather: "Scatter-gather (held out of training)",
  dormant_wakeup: "Dormant account wakes up",
  slow_mule: "Slow mule",
};

/** Rows to emphasise: the full system and the setting in use. */
function isMain(row: Record<string, string | number>): boolean {
  return row.System === "Full system" || row.Removed === "Nothing (full system)" || row["In use"] === "yes";
}

/** True for a column of numbers or counts like "11/11" (right-aligned). */
function isNumeric(table: EvalTable, column: string): boolean {
  return table.rows.every((r) => typeof r[column] === "number" || /^[\d.,/ ]*$/.test(String(r[column])));
}

/** One evaluation table: grey sentence-case headers, numbers right-aligned, the main row in bold. */
function Table({ table }: { table: EvalTable }) {
  return (
    <div className="overflow-x-auto">
      <table className="w-full min-w-[640px] text-sm">
        <thead>
          <tr className="text-xs text-muted">
            {table.columns.map((col, k) => (
              <th key={col} className={`pb-2 align-bottom font-normal ${k === 0 ? "pl-5 text-left" : "pl-4"} ${k === table.columns.length - 1 ? "pr-5" : ""} ${isNumeric(table, col) ? "text-right" : "text-left"}`}>{col}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {table.rows.map((row, r) => (
            <tr key={r} className={`border-t border-rule ${isMain(row) ? "bg-[#f7f8fa] font-medium" : ""}`}>
              {table.columns.map((col, k) => (
                <td key={col} className={`h-10 ${k === 0 ? "pl-5" : "pl-4"} ${k === table.columns.length - 1 ? "pr-5" : ""} ${isNumeric(table, col) ? "num text-right" : ""}`}>
                  {row[col] === "" ? <span className="text-muted">—</span> : typeof row[col] === "number" ? Number(row[col]).toLocaleString("en-IN") : SCENARIOS[String(row[col])] ?? row[col]}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

/** "Rings found" per system as bars on one scale, the full system in the data hue. */
function RingsBars({ table }: { table: EvalTable }) {
  return (
    <ul className="grid gap-4">
      {table.rows.map((row) => {
        const [found, total] = String(row["Rings found"]).split("/").map(Number);
        return (
          <li key={String(row.System)}>
            <div className="flex justify-between gap-3 text-sm">
              <span className={isMain(row) ? "font-medium" : ""}>{row.System}</span>
              <span className="num"><span className="font-medium">{found}</span><span className="text-muted"> of {total} rings</span></span>
            </div>
            <div className="mt-1.5 h-2 rounded-full bg-raised">
              <div className="h-2 rounded-full" style={{ width: `${(found / total) * 100}%`, background: isMain(row) ? "#1d5fbf" : "#8a8f96" }} />
            </div>
            <div className="num mt-1 text-xs text-muted">
              Look-alikes at High {row["Look-alike accounts High"]} · normal accounts at High {row["Normal accounts High"]}
            </div>
          </li>
        );
      })}
    </ul>
  );
}

export function Evaluation() {
  const { data, error, reload } = useData(api.evaluation, "evaluation");
  if (error) return <><PageHeader title="Evaluation" /><ErrorBox message={error} retry={reload} /></>;
  if (!data) return <PageLoading title="Evaluation" />;

  const systems = data.find((t) => t.name === "systems");
  return (
    <>
      <PageHeader
        title="Evaluation"
        sub="Measured on the test part of our synthetic data: 11 planted rings, 24 innocent look-alike accounts and 896 normal accounts the models never trained on. Each ring stays entirely in one part."
      />
      {data.length === 0 ? (
        <Empty>No evaluation results yet. From the project folder run: python -m engine.evaluation</Empty>
      ) : (
        <div className="grid gap-3">
          {systems && (
            <div className="grid items-start gap-3 lg:grid-cols-3">
              <Panel className="lg:col-span-2" title="Rings found by each system" aside="11 test rings">
                <RingsBars table={systems} />
                <p className="mt-5 border-t border-rule pt-4 text-[13px] leading-[19px] text-[#3d3d3d]">
                  Isolation Forest on its own lowers the score of most planted accounts, because mule activity is not
                  unusual enough to stand out from all payments, so rules with Isolation Forest find fewer rings than rules
                  alone. Adding XGBoost, trained on labelled cases, brings them back, and the full system puts no normal
                  account at High where rules alone put 2.
                </p>
              </Panel>
              <Panel title="How to read these">
                <dl className="grid gap-3 text-[13px] leading-[18px]">
                  {TERMS.map(([term, meaning]) => (
                    <div key={term}><dt className="font-medium">{term}</dt><dd className="text-muted">{meaning}</dd></div>
                  ))}
                </dl>
              </Panel>
            </div>
          )}
          {data.map((table) => (
            <Panel key={table.name} title={table.title} flush>
              <p className="max-w-[820px] px-5 pb-3 text-[13px] leading-[19px] text-muted">{ABOUT[table.name]}</p>
              <Table table={table} />
            </Panel>
          ))}
        </div>
      )}
    </>
  );
}
