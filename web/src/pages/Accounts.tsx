// Accounts: every account with a signal, highest best score first. Search by ID; filter by level.
import { useMemo, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { api, useData, type AccountRow, type Level } from "../api";
import { Empty, ErrorBox, LevelPill, PageHeader, PageLoading, Panel } from "../components/ui";

const PAGE = 50; // rows shown before "Show more"
const LEVELS = ["All", "High", "Medium", "Low"] as const;

export function Accounts() {
  const { data, error, reload } = useData(api.accounts, "accounts");
  const [search, setSearch] = useState("");
  const [level, setLevel] = useState<(typeof LEVELS)[number]>("All");
  const [limit, setLimit] = useState(PAGE);
  const navigate = useNavigate();

  const rows = useMemo<AccountRow[]>(() => {
    const text = search.trim().toUpperCase();
    return (data ?? []).filter((a) => (level === "All" || a.level === level) && (!text || a.account_id.includes(text)));
  }, [data, search, level]);

  if (error) return <><PageHeader title="Accounts" /><ErrorBox message={error} retry={reload} /></>;
  if (!data) return <PageLoading title="Accounts" />;

  const counts = (l: Level) => data.filter((a) => a.level === l).length;

  return (
    <>
      <PageHeader
        title="Accounts"
        sub={`${data.length.toLocaleString("en-IN")} accounts set off at least one check. Open one to see its score over time, every signal with the payments behind it, and its payments.`}
      />
      <Panel
        title={`${rows.length.toLocaleString("en-IN")} accounts`}
        aside={
          <div className="flex flex-wrap items-center gap-2">
            <div className="inline-flex rounded-md bg-raised p-0.5" role="group" aria-label="Filter by level">
              {LEVELS.map((l) => (
                <button
                  key={l}
                  type="button"
                  aria-pressed={level === l}
                  onClick={() => { setLevel(l); setLimit(PAGE); }}
                  className={`h-7 rounded px-2.5 text-[13px] ${level === l ? "bg-surface font-medium text-ink ring-1 ring-line" : "text-muted hover:text-ink"}`}
                >
                  {l}{l !== "All" && <span className="num ml-1 text-muted">{counts(l)}</span>}
                </button>
              ))}
            </div>
            <label>
              <span className="sr-only">Find an account</span>
              <input
                value={search}
                onChange={(e) => { setSearch(e.target.value); setLimit(PAGE); }}
                placeholder="Find an account, e.g. A04642"
                className="h-8 w-56 rounded-md border border-control bg-surface px-2.5 text-sm text-ink placeholder:text-[#6b6b6b]"
              />
            </label>
          </div>
        }
        flush
      >
        {rows.length === 0 ? (
          <div className="px-5 pb-5"><Empty>No account matches "{search}"{level !== "All" ? ` at ${level}` : ""}.</Empty></div>
        ) : (
          <>
            <table className="w-full text-sm">
              <thead>
                <tr className="text-left text-xs text-muted">
                  <th className="pb-2 pl-5 font-normal">Account</th>
                  <th className="pb-2 font-normal">Type</th>
                  <th className="pb-2 font-normal">Best level</th>
                  <th className="pb-2 text-right font-normal">Best score</th>
                  <th className="pb-2 pl-6 pr-5 font-normal">In cases</th>
                </tr>
              </thead>
              <tbody>
                {rows.slice(0, limit).map((a) => (
                  <tr key={a.account_id} onClick={() => navigate(`/accounts/${a.account_id}`)} className="cursor-pointer border-t border-rule hover:bg-[#f7f8fa]">
                    <td className="h-11 pl-5"><Link to={`/accounts/${a.account_id}`} onClick={(e) => e.stopPropagation()} className="font-medium hover:underline">{a.account_id}</Link></td>
                    <td className="capitalize text-[#3d3d3d]">{a.type}</td>
                    <td><LevelPill level={a.level} /></td>
                    <td className="num text-right">{a.best_score.toFixed(1)}</td>
                    <td className="pl-6 pr-5">
                      {a.cases.length ? a.cases.map((c) => (
                        <Link key={c} to={`/cases/${c}`} onClick={(e) => e.stopPropagation()} className="mr-2 hover:underline">{c}</Link>
                      )) : <span className="text-muted">—</span>}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
            <div className="flex items-center justify-between border-t border-rule px-5 py-3 text-[13px] text-muted">
              <span className="num">Showing {Math.min(limit, rows.length).toLocaleString("en-IN")} of {rows.length.toLocaleString("en-IN")}</span>
              {limit < rows.length && <button type="button" onClick={() => setLimit(limit + PAGE)} className="font-medium text-ink hover:underline">Show {PAGE} more</button>}
            </div>
          </>
        )}
      </Panel>
    </>
  );
}
