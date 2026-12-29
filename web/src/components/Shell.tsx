// The app frame: a labelled sidebar on the page ground (desktop) or a top bar with a menu sheet (phone),
// and the page itself on the right.
import { useEffect, useState, type ReactNode } from "react";
import { NavLink, Outlet, useLocation } from "react-router-dom";
import { api, useData } from "../api";
import { count, day, dayTime, dayYear } from "../format";

// 16px outline icons, 1.5px stroke
const ICONS: Record<string, ReactNode> = {
  overview: <path d="M2.5 2.5h4.5v4.5H2.5zM9 2.5h4.5v4.5H9zM2.5 9h4.5v4.5H2.5zM9 9h4.5v4.5H9z" />,
  queue: <path d="M2.5 4h11M2.5 8h11M2.5 12h7" />,
  rings: <><circle cx="5" cy="5" r="2.2" /><circle cx="11" cy="5" r="2.2" /><circle cx="8" cy="11.5" r="2.2" /><path d="M7.2 5h1.6M6 6.9l1 2.6M10 6.9l-1 2.6" /></>,
  accounts: <><circle cx="8" cy="5.5" r="2.6" /><path d="M3 13.5c.6-2.6 2.6-4 5-4s4.4 1.4 5 4" /></>,
  evaluation: <path d="M2.5 13.5h11M4.5 11V7M8 11V3.5M11.5 11V8.5" />,
};

const NAV = [
  { to: "/", label: "Overview", icon: "overview" },
  { to: "/cases", label: "Case queue", icon: "queue" },
  { to: "/rings", label: "Rings", icon: "rings" },
  { to: "/accounts", label: "Accounts", icon: "accounts" },
  { to: "/evaluation", label: "Evaluation", icon: "evaluation" },
];

/** The tracr mark: two accounts paying into a third, the trail's end in the data hue. */
export function Mark({ size = 24 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 32 32" aria-hidden="true">
      <rect width="32" height="32" rx="7" fill="#0a0a0a" />
      <circle cx="8" cy="10" r="3" fill="#fff" />
      <circle cx="8" cy="22" r="3" fill="#fff" />
      <circle cx="24" cy="16" r="3.5" fill="#5b93e6" />
      <path d="M10.6 11.2 20.8 15M10.6 20.8 20.8 17" stroke="#fff" strokeWidth="2" strokeLinecap="round" />
    </svg>
  );
}

/** The navigation list; the case queue shows how many cases still wait for a decision. */
function Nav({ toReview }: { toReview: number | null }) {
  return (
    <nav aria-label="Main">
      <ul className="grid gap-0.5">
        {NAV.map((item) => (
          <li key={item.to}>
            <NavLink
              to={item.to}
              end={item.to === "/"}
              className={({ isActive }) =>
                `flex h-9 items-center gap-2.5 rounded-md px-2.5 text-sm transition-colors ${isActive ? "bg-tint text-data font-medium" : "text-[#3d4148] hover:bg-[#e9ecef] hover:text-ink"}`
              }
            >
              <svg width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                {ICONS[item.icon]}
              </svg>
              <span className="flex-1">{item.label}</span>
              {item.to === "/cases" && toReview !== null && toReview > 0 && (
                <span className="num rounded-full bg-surface px-2 text-xs text-muted ring-1 ring-line" title={`${toReview} cases not reviewed yet`}>{toReview} to review</span>
              )}
            </NavLink>
          </li>
        ))}
      </ul>
    </nav>
  );
}

export function Shell() {
  const { data: meta, reload } = useData(api.meta, "meta");
  const [menuOpen, setMenuOpen] = useState(false);
  const location = useLocation();

  // Close the phone menu after moving to another page
  useEffect(() => setMenuOpen(false), [location.pathname]);

  // A saved decision changes the "to review" count
  useEffect(() => {
    window.addEventListener("tracr:decision", reload);
    return () => window.removeEventListener("tracr:decision", reload);
  }, [reload]);

  const scope = meta && (
    <div className="text-[13px] leading-[18px] text-muted">
      <div className="text-ink">{meta.dataset === "generated" ? "Synthetic bank" : meta.dataset}</div>
      <div className="num">{day(meta.first_payment)} to {dayYear(meta.last_payment)}</div>
      <div className="num">{count(meta.payments)} payments · {count(meta.accounts)} accounts</div>
    </div>
  );
  const footnote = (
    <div className="grid gap-2 text-xs leading-[17px] text-muted">
      <p>Scores show review priority, not proof of wrongdoing. A person always decides.</p>
      {meta && <p className="num">Pipeline run {dayTime(meta.pipeline_ran)}</p>}
    </div>
  );

  return (
    <div className="min-h-screen lg:grid lg:grid-cols-[256px_minmax(0,1fr)]">
      {/* Desktop sidebar */}
      <aside className="sticky top-0 hidden h-screen flex-col gap-7 overflow-y-auto border-r border-line bg-surface px-3 py-5 lg:flex">
        <div className="flex items-center gap-2.5 px-2.5">
          <Mark />
          <span className="text-[17px] font-semibold tracking-[-0.01em]">tracr</span>
        </div>
        <div className="px-2.5">{scope}</div>
        <Nav toReview={meta?.not_reviewed ?? null} />
        <div className="mt-auto px-2.5">{footnote}</div>
      </aside>

      {/* Phone and tablet top bar */}
      <div className="sticky top-0 z-20 flex h-12 items-center justify-between border-b border-line bg-surface px-4 lg:hidden">
        <div className="flex items-center gap-2">
          <Mark size={22} />
          <span className="font-semibold">tracr</span>
        </div>
        <button type="button" onClick={() => setMenuOpen(!menuOpen)} aria-expanded={menuOpen} className="h-9 rounded-md border border-control bg-surface px-3 text-sm">
          {menuOpen ? "Close" : "Menu"}
        </button>
      </div>
      {menuOpen && (
        <div className="fixed inset-x-0 top-12 bottom-0 z-20 grid content-start gap-6 overflow-y-auto bg-ground px-4 py-5 lg:hidden">
          {scope}
          <Nav toReview={meta?.not_reviewed ?? null} />
          {footnote}
        </div>
      )}

      <main className="min-w-0 px-4 py-6 md:px-8 md:py-8">
        <div className="mx-auto max-w-[1280px]">
          <Outlet />
        </div>
      </main>
    </div>
  );
}
