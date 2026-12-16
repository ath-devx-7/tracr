// Case: the money graph (click an account or a payment), why each account was flagged, the timeline, the payments
// and the analyst decision.
import { useEffect, useMemo, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { CartesianGrid, Scatter, ScatterChart, Tooltip, XAxis, YAxis, ZAxis } from "recharts";
import { api, useData, type CaseAccount, type CaseDetail, type Level, type Payment, type Why } from "../api";
import { GraphKey, MoneyGraph, type Selection } from "../components/MoneyGraph";
import { ChartBox } from "../components/charts";
import { Button, DecisionPill, ErrorBox, KpiStrip, LevelPill, Money, PageHeader, PageLoading, Panel } from "../components/ui";
import { dayTime, epoch, patternName, rupees, rupeesExact, span, splitReason } from "../format";

/** A SHAP input name in words: "sig_layering_chain" -> "Check: Layering chain", "in_amount_24h" -> "in amount 24h". */
function inputName(code: string): string {
  return code.startsWith("sig_") ? `Check: ${patternName(code.slice(4))}` : code.replaceAll("_", " ");
}

/** Why one account in the case was flagged: reasons, innocent checks, exposure and the AI's own reasons. */
function AccountDetail({ account }: { account: CaseAccount }) {
  const [why, setWhy] = useState<Why | null>(null);
  const [whyError, setWhyError] = useState<string | null>(null);
  const [asking, setAsking] = useState(false);

  // A different account clears the previous AI reasons
  useEffect(() => { setWhy(null); setWhyError(null); }, [account.account_id]);

  const ask = () => {
    setAsking(true);
    api.why(account.account_id).then(setWhy).catch((e: Error) => setWhyError(e.message)).finally(() => setAsking(false));
  };

  return (
    <div className="grid gap-5">
      <div className="flex items-center justify-between gap-3">
        <div className="flex items-center gap-2">
          <span className="text-base font-medium">{account.account_id}</span>
          <LevelPill level={account.level} />
        </div>
        <Link to={`/accounts/${account.account_id}`} className="text-[13px] hover:underline">Account page</Link>
      </div>
      <dl className="grid grid-cols-2 gap-px overflow-hidden rounded-md border border-line bg-line text-sm">
        <div className="bg-surface px-3 py-2"><dt className="text-xs text-muted">Best score</dt><dd className="num text-lg">{account.score.toFixed(1)}</dd></div>
        <div className="bg-surface px-3 py-2"><dt className="text-xs text-muted" title="Suspicion spread from High neighbours along the money trail. It never makes an account High on its own.">Network exposure</dt><dd className="num text-lg">{account.exposure.toFixed(1)}</dd></div>
      </dl>
      <div>
        <h3 className="mb-2 text-sm font-medium">Why it was flagged</h3>
        <ul className="grid gap-2.5">
          {account.reasons.map((reason) => {
            const { code, text } = splitReason(reason);
            return (
              <li key={reason} className="text-[13px] leading-[19px]">
                <span className="font-medium">{patternName(code)}.</span> <span className="text-[#3d3d3d]">{text}</span>
              </li>
            );
          })}
        </ul>
      </div>
      <div>
        <h3 className="mb-2 text-sm font-medium">Innocent explanations checked</h3>
        {account.innocent_checks.length ? (
          <ul className="grid gap-2 text-[13px] leading-[19px] text-[#3d3d3d]">
            {account.innocent_checks.map((check) => <li key={check}>{check}</li>)}
          </ul>
        ) : (
          <p className="text-[13px] text-muted">No checks recorded for this account's best day.</p>
        )}
      </div>
      <div>
        {!why && <Button onClick={ask} disabled={asking}>{asking ? "Asking the model…" : "Why did the AI score it?"}</Button>}
        {whyError && <p className="mt-2 text-[13px] text-[#831c1e]">{whyError}</p>}
        {why && (
          <div>
            <h3 className="mb-1 text-sm font-medium">What raised the AI score</h3>
            <p className="mb-2 text-xs text-muted">XGBoost at {dayTime(why.time)}, its highest hour. SHAP shows how much each input pushed the score up.</p>
            <table className="w-full text-[13px]">
              <tbody>
                {why.reasons.map((r) => (
                  <tr key={r.input} className="border-t border-rule">
                    <td className="py-1.5">{inputName(r.input)}</td>
                    <td className="num py-1.5 text-right text-muted">{Number(r.value).toLocaleString("en-IN", { maximumFractionDigits: 2 })}</td>
                    <td className="num py-1.5 pl-3 text-right">+{r.contribution.toFixed(2)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  );
}

/** One payment: who paid whom, how much, how and when. */
function PaymentDetail({ payment, select }: { payment: Payment; select: (s: Selection) => void }) {
  return (
    <div className="grid gap-4">
      <div className="text-base font-medium">Payment {payment.txn_id}</div>
      <p className="text-sm leading-[21px]">
        <button type="button" className="font-medium underline underline-offset-4" onClick={() => select({ kind: "account", id: payment.from_account })}>{payment.from_account}</button>
        {" paid "}
        <button type="button" className="font-medium underline underline-offset-4" onClick={() => select({ kind: "account", id: payment.to_account })}>{payment.to_account}</button>
        {" "}<Money value={rupeesExact(payment.amount)} bold /> by {payment.channel} on {dayTime(payment.timestamp)}.
      </p>
      <dl className="grid grid-cols-[auto_1fr] gap-x-6 gap-y-2 text-[13px]">
        <dt className="text-muted">Device</dt><dd>{payment.device_id || "—"}</dd>
        <dt className="text-muted">On a traced trail</dt><dd>{payment.trail ? "Yes: part of a chain, loop or scatter-gather" : "No: evidence for another check"}</dd>
      </dl>
    </div>
  );
}

/** Payments over time: amount against time, traced-trail payments in the data hue. */
function Timeline({ payments, select }: { payments: Payment[]; select: (s: Selection) => void }) {
  const points = payments.map((p) => ({ ...p, t: epoch(p.timestamp) }));
  const trail = points.filter((p) => p.trail);
  const other = points.filter((p) => !p.trail);
  // Recharts passes its own point; the payment is in its payload
  const pick = (point: { payload?: unknown }) => {
    const payment = point.payload as Payment | undefined;
    if (payment) select({ kind: "payment", id: payment.txn_id });
  };
  return (
    <ChartBox height={300}>
      <ScatterChart margin={{ top: 8, right: 12, bottom: 0, left: 4 }}>
        <CartesianGrid stroke="#eceef1" vertical={false} />
        <XAxis dataKey="t" type="number" scale="time" domain={["dataMin", "dataMax"]} tickFormatter={(t) => dayTime(new Date(t).toISOString())} tick={{ fontSize: 12, fill: "#5f646b" }} tickLine={false} axisLine={{ stroke: "#cfd3d9" }} minTickGap={60} />
        <YAxis dataKey="amount" type="number" tickFormatter={(v) => rupees(v)} tick={{ fontSize: 12, fill: "#5f646b" }} tickLine={false} axisLine={false} width={72} />
        <ZAxis range={[44, 44]} />
        <Tooltip
          cursor={false}
          content={({ payload }) => {
            const p = payload?.[0]?.payload as (Payment & { t: number }) | undefined;
            if (!p) return null;
            return (
              <div className="rounded-md border border-line bg-surface px-3 py-2 text-xs shadow-sm">
                <div className="font-medium">{p.txn_id} · Rs {rupeesExact(p.amount)}</div>
                <div className="text-muted">{p.from_account} → {p.to_account} · {p.channel} · {dayTime(p.timestamp)}</div>
              </div>
            );
          }}
        />
        <Scatter data={other} fill="#a9afb7" onClick={pick} isAnimationActive={false} cursor="pointer" />
        <Scatter data={trail} fill="#1d5fbf" onClick={pick} isAnimationActive={false} cursor="pointer" />
      </ScatterChart>
    </ChartBox>
  );
}

/** The analyst decision form and this case's decision history. */
function DecisionPanel({ detail, onSaved }: { detail: CaseDetail; onSaved: (history: CaseDetail["decisions"]) => void }) {
  const [choice, setChoice] = useState("");
  const [note, setNote] = useState("");
  const [saving, setSaving] = useState(false);
  const [message, setMessage] = useState<string | null>(null);

  const save = (e: React.FormEvent) => {
    e.preventDefault();
    setSaving(true);
    api.saveDecision(detail.case.case_id, choice, note)
      .then((history) => { onSaved(history); setNote(""); setChoice(""); setMessage("Saved."); window.dispatchEvent(new Event("tracr:decision")); })
      .catch((err: Error) => setMessage(err.message))
      .finally(() => setSaving(false));
  };

  return (
    <Panel title="Analyst decision" aside={<DecisionPill decision={detail.decisions[0]?.decision ?? null} />} className="scroll-mt-6">
      <form onSubmit={save} className="grid gap-4" id="decision">
        <fieldset className="grid gap-2">
          <legend className="mb-1 text-[13px] text-muted">After reviewing the evidence:</legend>
          {detail.choices.map((c) => (
            <label key={c} className={`flex cursor-pointer items-center gap-2.5 rounded-md border px-3 py-2 text-sm transition-colors ${choice === c ? "border-ink bg-[#f7f8fa]" : "border-line hover:border-control"}`}>
              <input type="radio" name="decision" value={c} checked={choice === c} onChange={() => setChoice(c)} className="accent-[#0a0a0a]" />
              {c}
            </label>
          ))}
        </fieldset>
        <label className="grid gap-1.5 text-sm">
          <span className="text-[13px] text-muted">Note (optional)</span>
          <textarea value={note} onChange={(e) => setNote(e.target.value)} rows={3} className="rounded-md border border-control px-3 py-2 text-sm" placeholder="What you checked, who you contacted" />
        </label>
        <div className="flex items-center gap-3">
          <Button kind="primary" type="submit" disabled={!choice || saving}>{saving ? "Saving…" : "Save decision"}</Button>
          {message && <span className="text-[13px] text-muted" role="status">{message}</span>}
        </div>
      </form>
      {detail.decisions.length > 0 && (
        <div className="mt-5 border-t border-rule pt-4">
          <h3 className="mb-2 text-[13px] text-muted">History</h3>
          <ul className="grid gap-3 text-[13px]">
            {detail.decisions.map((d) => (
              <li key={d.saved_at + d.decision}>
                <div className="flex justify-between gap-3"><span className="font-medium">{d.decision}</span><span className="num flex-none text-muted">{dayTime(d.saved_at.replace(" ", "T"))}</span></div>
                {d.note && <p className="text-[#3d3d3d]">{d.note}</p>}
              </li>
            ))}
          </ul>
        </div>
      )}
    </Panel>
  );
}

export function CasePage() {
  const { caseId = "" } = useParams();
  const { data, error, reload } = useData(() => api.case(caseId), caseId);
  const cases = useData(api.cases, "cases");
  const [detail, setDetail] = useState<CaseDetail | null>(null);
  const [selected, setSelected] = useState<Selection>(null);
  const navigate = useNavigate();

  useEffect(() => { setDetail(data); setSelected(null); }, [data]);
  const levels = useMemo(() => Object.fromEntries((detail?.accounts ?? []).map((a) => [a.account_id, a.level])) as Record<string, Level>, [detail]);

  if (error) return <><PageHeader title={`Case ${caseId}`} crumb={{ to: "/cases", label: "Case queue" }} /><ErrorBox message={error} retry={reload} /></>;
  if (!detail) return <PageLoading title={`Case ${caseId}`} />;

  const c = detail.case;
  const order = cases.data?.map((row) => row.case_id) ?? [];
  const at = order.indexOf(c.case_id);
  const trailCount = detail.payments.filter((p) => p.trail).length;
  // The pane shows the clicked account or payment; by default the case's highest-scoring account
  const account = selected?.kind === "account" ? detail.accounts.find((a) => a.account_id === selected.id) : !selected ? detail.accounts[0] : undefined;
  const payment = selected?.kind === "payment" ? detail.payments.find((p) => p.txn_id === selected.id) : undefined;

  return (
    <>
      <PageHeader
        crumb={{ to: "/cases", label: "Case queue" }}
        title={`Case ${c.case_id}`}
        sub={<>Pattern consistent with {c.patterns.map(patternName).join(", ").toLowerCase()}. Review recommended.</>}
        actions={
          <>
            <Button onClick={() => navigate(`/cases/${order[at - 1]}`)} disabled={at <= 0}>Previous</Button>
            <Button onClick={() => navigate(`/cases/${order[at + 1]}`)} disabled={at < 0 || at >= order.length - 1}>Next case</Button>
          </>
        }
      />

      <div className="grid gap-3">
        <KpiStrip
          items={[
            { label: "Review priority", value: c.score.toFixed(1), note: at >= 0 ? `Rank ${at + 1} of ${order.length}` : undefined },
            { label: "Accounts", value: <>{c.n_accounts}</>, note: `${c.high_accounts} High` },
            { label: "Money in evidence", value: <Money value={rupees(c.money)} bold />, note: `${c.n_payments} payments` },
            { label: "On a traced trail", value: <>{trailCount}<span className="text-base text-muted"> / {detail.payments.length}</span></>, note: "Chain, loop or scatter-gather" },
            { label: "Time window", value: <span className="text-xl">{span(c.start, c.end)}</span>, note: c.start.slice(0, 4) },
          ]}
        />

        <div id="graph" className="grid scroll-mt-6 items-start gap-3 lg:grid-cols-3">
          <Panel className="lg:col-span-2" title="Money graph" aside={<GraphKey trail={trailCount > 0} />} flush>
            <MoneyGraph payments={detail.payments} levels={levels} selected={selected} onSelect={setSelected} height={560} />
            <p className="border-t border-rule px-5 py-2.5 text-xs text-muted">Money flows left to right. Click an account or a payment to see it on the right; scroll to zoom, drag to move.</p>
          </Panel>
          <Panel title={payment ? "Selected payment" : "Selected account"} className="lg:max-h-[648px] lg:overflow-y-auto">
            {payment && <PaymentDetail payment={payment} select={setSelected} />}
            {account && <AccountDetail account={account} />}
            {selected?.kind === "account" && !account && (
              <div className="grid gap-3 text-sm">
                <div className="text-base font-medium">{selected.id}</div>
                <p className="text-[#3d3d3d]">Outside the case: this account only appears as a payer or payee of the case's accounts.</p>
                <Link to={`/accounts/${selected.id}`} className="text-[13px] hover:underline">Account page</Link>
              </div>
            )}
          </Panel>
        </div>

        <div className="grid items-start gap-3 lg:grid-cols-3">
          <Panel className="lg:col-span-2" title="Timeline" aside={<span className="inline-flex gap-4 text-xs"><span className="inline-flex items-center gap-1.5"><span className="h-2.5 w-2.5 rounded-full bg-data" />Traced trail</span><span className="inline-flex items-center gap-1.5"><span className="h-2.5 w-2.5 rounded-full bg-outside" />Other evidence</span></span>}>
            <Timeline payments={detail.payments} select={setSelected} />
          </Panel>
          <DecisionPanel detail={detail} onSaved={(history) => setDetail({ ...detail, decisions: history, case: { ...c, decision: history[0]?.decision ?? null } })} />
        </div>

        <Panel title={`Payments (${detail.payments.length})`} aside="Oldest first" flush>
          <div className="overflow-x-auto">
            <table className="w-full min-w-[760px] text-sm">
              <thead>
                <tr className="text-left text-xs text-muted">
                  <th className="pb-2 pl-5 font-normal">Payment</th>
                  <th className="pb-2 font-normal">When</th>
                  <th className="pb-2 font-normal">From</th>
                  <th className="pb-2 font-normal">To</th>
                  <th className="pb-2 font-normal">Channel</th>
                  <th className="pb-2 pr-5 text-right font-normal">Amount</th>
                </tr>
              </thead>
              <tbody>
                {detail.payments.map((p) => (
                  <tr
                    key={p.txn_id}
                    onClick={() => { setSelected({ kind: "payment", id: p.txn_id }); document.getElementById("graph")?.scrollIntoView({ behavior: "smooth" }); }}
                    className={`cursor-pointer border-t border-rule ${selected?.id === p.txn_id ? "bg-active" : "hover:bg-[#f7f8fa]"}`}
                  >
                    <td className="h-10 pl-5 font-mono text-[13px]">
                      <span className={`mr-2 inline-block h-2 w-2 rounded-full ${p.trail ? "bg-data" : "bg-outside"}`} aria-label={p.trail ? "On a traced trail" : "Other evidence"} />
                      {p.txn_id}
                    </td>
                    <td className="num whitespace-nowrap">{dayTime(p.timestamp)}</td>
                    <td><LevelDot level={levels[p.from_account]} />{p.from_account}</td>
                    <td><LevelDot level={levels[p.to_account]} />{p.to_account}</td>
                    <td>{p.channel}</td>
                    <td className="pr-5 text-right"><Money value={rupeesExact(p.amount)} /></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Panel>
      </div>
    </>
  );
}

/** A small dot before an account ID: its level in the case, or nothing when it is outside the case. */
function LevelDot({ level }: { level?: Level }) {
  if (!level) return <span className="mr-2 inline-block w-2" />;
  const colour = level === "High" ? "bg-high" : level === "Medium" ? "bg-[#d97706]" : "bg-[#7c838c]";
  return <span className={`mr-2 inline-block h-2 w-2 rounded-full ${colour}`} title={level} />;
}
