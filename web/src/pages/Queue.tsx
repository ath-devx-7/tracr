// Case queue: every case ranked by review priority. Count cards filter by decision; search finds a case or account.
import { useMemo, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { api, useData, type CaseRow } from "../api";
import { DecisionPill, Empty, ErrorBox, Money, PageHeader, PageLoading, Panel, PatternChip } from "../components/ui";
import { decisionLabel, highOf, rupees, span } from "../format";

const FILTERS = ["All", "Not reviewed", "Escalated", "More information", "Closed"] as const;
type Filter = (typeof FILTERS)[number];
const SHOWN_PATTERNS = 2;

/** Cases that pass the decision filter and the search text (a case ID, or part of one). */
function visible(cases: CaseRow[], filter: Filter, search: string) {
  const text = search.trim().toUpperCase();
  return cases.filter((c) => (filter === "All" || decisionLabel(c.decision) === filter) && (!text || c.case_id.includes(text)));
}

export function Queue() {
  const { data, error, reload } = useData(api.cases, "cases");
  const [filter, setFilter] = useState<Filter>("All");
  const [search, setSearch] = useState("");
  const navigate = useNavigate();
  const rows = useMemo(() => (data ? visible(data, filter, search) : []), [data, filter, search]);

  if (error) return <><PageHeader title="Case queue" /><ErrorBox message={error} retry={reload} /></>;
  if (!data) return <PageLoading title="Case queue" />;

  const counts = Object.fromEntries(FILTERS.map((f) => [f, visible(data, f, "").length])) as Record<Filter, number>;

  return (
    <>
      <PageHeader
        title="Case queue"
        sub="Each case is a group of accounts linked by a shared pattern, ranked by review priority from 0 to 100. A score is not proof of wrongdoing: a person decides."
      />

      {/* Count cards: each one is a filter */}
      <div className="mb-3 grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-5" role="group" aria-label="Filter by decision">
        {FILTERS.map((f) => (
          <button
            key={f}
            type="button"
            onClick={() => setFilter(f)}
            aria-pressed={filter === f}
            className={`rounded-lg border bg-surface px-4 py-3 text-left transition-colors ${filter === f ? "border-ink ring-1 ring-ink" : "border-line hover:border-control"}`}
          >
            <div className="text-[13px] text-muted">{f}</div>
            <div className="num mt-0.5 text-xl font-medium">{counts[f]}</div>
          </button>
        ))}
      </div>

      <Panel
        title={`${rows.length} ${rows.length === 1 ? "case" : "cases"}${filter === "All" ? "" : ` · ${filter.toLowerCase()}`}`}
        aside={
          <label className="flex items-center gap-2">
            <span className="sr-only">Find a case</span>
            <input
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Find a case, e.g. C014"
              className="h-8 w-52 rounded-md border border-control bg-surface px-2.5 text-sm text-ink placeholder:text-[#6b6b6b]"
            />
          </label>
        }
        flush
      >
        {rows.length === 0 ? (
          <div className="px-5 pb-5"><Empty>No case matches this filter{search ? ` and "${search}"` : ""}.</Empty></div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full min-w-[880px] text-sm">
              <thead>
                <tr className="text-left text-xs text-muted">
                  <th className="pb-2 pl-5 font-normal">Case</th>
                  <th className="pb-2 text-right font-normal">Priority</th>
                  <th className="pb-2 pl-6 font-normal">Pattern consistent with</th>
                  <th className="pb-2 text-right font-normal whitespace-nowrap">Money in evidence</th>
                  <th className="pb-2 pl-6 font-normal">When</th>
                  <th className="pb-2 pl-6 pr-5 font-normal">Decision</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((c) => (
                  <tr key={c.case_id} onClick={() => navigate(`/cases/${c.case_id}`)} className="cursor-pointer border-t border-rule hover:bg-[#f7f8fa]">
                    <td className="h-14 pl-5">
                      <Link to={`/cases/${c.case_id}`} onClick={(e) => e.stopPropagation()} className="font-medium hover:underline">{c.case_id}</Link>
                      <div className="num text-xs whitespace-nowrap text-muted">{highOf(c)}</div>
                    </td>
                    <td className="num text-right font-medium">{c.score.toFixed(1)}</td>
                    <td className="pl-6">
                      <div className="flex gap-1">
                        {c.patterns.slice(0, SHOWN_PATTERNS).map((p) => <PatternChip key={p} code={p} />)}
                        {c.patterns.length > SHOWN_PATTERNS && <span className="self-center text-xs text-muted">+{c.patterns.length - SHOWN_PATTERNS} more</span>}
                      </div>
                    </td>
                    <td className="text-right"><Money value={rupees(c.money)} /></td>
                    <td className="num pl-6 whitespace-nowrap text-[#3d3d3d]">{span(c.start, c.end)}</td>
                    <td className="pl-6 pr-5"><DecisionPill decision={c.decision} /></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Panel>
    </>
  );
}
