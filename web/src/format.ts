// Plain-English names, number and date formats shared by every page.

/** Every check tracr runs: its plain name, its family and what it means. */
export const PATTERNS: Record<string, { name: string; family: "Volume" | "Flow" | "Group"; meaning: string }> = {
  fan_in: { name: "Many senders", family: "Volume", meaning: "Money arrives from unusually many different accounts for this type of account." },
  fan_out: { name: "Many receivers", family: "Volume", meaning: "Money goes out to unusually many different accounts for this type of account." },
  burst: { name: "Burst of payments", family: "Volume", meaning: "Five or more payments in an hour, at least five times the account's own normal rate." },
  structuring: { name: "Amounts just under limits", family: "Volume", meaning: "Three or more payments in a week at 90–100% of a bank or cash limit." },
  dormant_wakeup: { name: "Dormant account woke up", family: "Volume", meaning: "An old account silent since the data began suddenly receives top-1% money for its type." },
  new_account_big_money: { name: "New account, big money", family: "Volume", meaning: "Under 30 days old and receiving top-1% money for its type." },
  pass_through: { name: "Money passed straight on", family: "Flow", meaning: "80% or more of the money received in a day left within 60 minutes of arriving." },
  layering_chain: { name: "Layering chain", family: "Flow", meaning: "Traced money hops through 3 or more accounts, with 70% or more continuing at each hop." },
  channel_switch: { name: "Channel switch or cash-out", family: "Flow", meaning: "70% or more of a day's money arrives one way and leaves another (for example online in, cash out)." },
  nothing_stays: { name: "Nothing stays", family: "Flow", meaning: "Over 7 days, 90% or more of the traced money leaves again and the balance stays near zero." },
  scatter_gather: { name: "Scatter-gather", family: "Flow", meaning: "One account pays 3 or more middle accounts that all pay the same receiver within 48 hours." },
  money_loop: { name: "Money loop", family: "Flow", meaning: "Half or more of the money comes back to where it started, through up to 6 accounts, within 72 hours." },
  community: { name: "Tight group", family: "Group", meaning: "A tight group of accounts (found after removing busy hubs) whose money mostly stays inside it." },
  shared_device: { name: "Shared device", family: "Group", meaning: "Two or more accounts used from the same device in a week." },
  shared_contacts: { name: "Shared contacts", family: "Group", meaning: "Accounts that pay and are paid by largely the same accounts." },
};

/** Plain name of a check, falling back to its code. */
export function patternName(code: string): string {
  return PATTERNS[code]?.name ?? code;
}

/** Split an engine reason "layering_chain: Part of a ..." into its check code and its sentence. */
export function splitReason(reason: string): { code: string; text: string } {
  const at = reason.indexOf(": ");
  return at < 0 ? { code: "", text: reason } : { code: reason.slice(0, at), text: reason.slice(at + 2) };
}

const indian = new Intl.NumberFormat("en-IN", { maximumFractionDigits: 0 });
const indianPaise = new Intl.NumberFormat("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });

/** Whole rupees in Indian grouping: 2064224.4 -> "20,64,224". */
export function rupees(amount: number): string {
  return indian.format(amount);
}

/** Rupees with paise: 620.68 -> "620.68". */
export function rupeesExact(amount: number): string {
  return indianPaise.format(amount);
}

/** Whole numbers with separators. */
export function count(n: number): string {
  return indian.format(n);
}

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

/** "2026-11-16T18:02:36" -> "16 Nov". The engine's times are local bank times, so they are read as written. */
export function day(iso: string): string {
  const [date] = iso.split("T");
  const [, month, d] = date.split("-");
  return `${Number(d)} ${MONTHS[Number(month) - 1]}`;
}

/** "2026-11-16T18:02:36" -> "16 Nov 2026". */
export function dayYear(iso: string): string {
  return `${day(iso)} ${iso.slice(0, 4)}`;
}

/** "2026-11-16T18:02:36" -> "16 Nov, 18:02". */
export function dayTime(iso: string): string {
  return `${day(iso)}, ${iso.slice(11, 16)}`;
}

/** Milliseconds since 1970 for a bank time, for charts (read as UTC so it is never shifted). */
export function epoch(iso: string): number {
  return Date.parse(iso.slice(0, 19) + "Z");
}

/** A time span in words: "28 Oct to 10 Nov" or "10 Nov, 12:37 to 13:18" on one day. */
export function span(start: string, end: string): string {
  if (start.slice(0, 10) === end.slice(0, 10)) return `${dayTime(start)} to ${end.slice(11, 16)}`;
  return `${day(start)} to ${day(end)}`;
}

/** "13 of 16 accounts High", or "1 of 1 account High". */
export function highOf(c: { high_accounts: number; n_accounts: number }): string {
  return `${c.high_accounts} of ${c.n_accounts} ${c.n_accounts === 1 ? "account" : "accounts"} High`;
}

/** Short label for an analyst decision. */
export function decisionLabel(decision: string | null): string {
  if (!decision) return "Not reviewed";
  if (decision.startsWith("Pattern confirmed")) return "Escalated";
  if (decision.startsWith("Innocent")) return "Closed";
  return "More information";
}
