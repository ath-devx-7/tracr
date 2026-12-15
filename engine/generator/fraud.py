"""Planted fraud: six mule and layering patterns, with a label row for every account in every case payment."""
from datetime import timedelta

from engine.generator.normal import pick_channel
from engine.schema import CASH_ACCOUNT

# Ranges are (low, high), both included.
# Shared
OLD_ACCOUNT_DAYS = (365, 5 * 365)  # existing fraud accounts were opened 1-5 years before the data starts
NEW_ACCOUNT_DAYS = (3, 25)  # new mule accounts are 3-25 days old when their case starts (rule: under 30)
DAY_HOURS = (8, 19)  # cases start between 08:00 and 19:59

# mule_ring: victims -> collector -> mules -> ATM cash + exit account
RING_VICTIMS = (3, 5)
VICTIM_AMOUNT = (15_000, 60_000)  # each victim pays by UPI, so it stays under Rs 1 lakh
VICTIM_GAP_MINUTES = (1, 5)  # time between victim payments
RING_MULES = (2, 3)  # mules after the collector
RING_SHARED_DEVICES = (1, 2)  # devices the ring members share
RING_WAIT_MINUTES = (3, 10)  # wait before each onward payment (rule: 80% leaves within 60 minutes)
RING_PASS_SHARE = (0.93, 0.98)  # share passed on; the rest is the member's cut
MULE_CASH_SHARE = 0.25  # share of what a mule passes on that it takes out at an ATM
ATM_MAX = 20_000  # largest single ATM withdrawal

# layering_chain: source -> layers (with a split and a merge) -> sink
CHAIN_HOPS = (3, 5)
CHAIN_AMOUNT = (200_000, 800_000)  # what the source sends into the chain
CHAIN_PASS_SHARE = (0.90, 0.98)  # each layer passes on this share (rule: 70%+)
SPLIT_SHARE = (0.4, 0.6)  # first receiver's share when an account splits money in two
CHAIN_WAIT_MINUTES = (5, 30)  # wait before each onward payment

# money_loop: A1 -> A2 -> ... -> A1
LOOP_SIZE = (3, 6)
LOOP_AMOUNT = (100_000, 500_000)
LOOP_PASS_SHARE = (0.90, 0.97)  # 0.90 ** 5 = 0.59, so 50%+ always comes back
LOOP_WAIT_MINUTES = (30, 600)  # 6 hops x 10 hours = 60 hours, inside the 72-hour rule

# scatter_gather: S -> middles -> T
SG_MIDDLES = (3, 5)
SG_AMOUNT = (30_000, 95_000)  # S pays each middle this much
SG_GAP_MINUTES = (1, 10)  # time between S's payments
SG_HOLD_MINUTES = (60, 40 * 60)  # each middle pays T 1-40 hours later (rule: within 48)
SG_PASS_SHARE = (0.85, 0.97)  # rule: T gets 70%+ of what S sent

# dormant_wakeup: silent old account wakes up, receives big money and moves it on
DORMANT_AGE_DAYS = (2 * 365, 6 * 365)  # opened 2-6 years before the data starts
DORMANT_SILENT_DAYS = 45  # no activity for the first 45 days (the data only covers 60)
DORMANT_PAYMENTS = (4, 8)  # inflows after waking up, all inside 7 days
DORMANT_AMOUNT = (40_000, 95_000)
DORMANT_GAP_MINUTES = (60, 720)  # wait before the next inflow
DORMANT_HOLD_MINUTES = (30, 240)  # wait before moving each inflow on
DORMANT_PASS_SHARE = (0.85, 0.95)

# slow_mule: holds money for hours, but almost nothing stays
SLOW_PAYMENTS = (5, 8)  # inflows, all inside 7 days
SLOW_AMOUNT = (10_000, 50_000)
SLOW_GAP_MINUTES = (120, 720)  # wait before the next inflow
SLOW_HOLD_MINUTES = (120, 480)  # 2-8 hours, never within 60 minutes; keeps average balance under 10%
SLOW_PASS_SHARE = (0.96, 0.99)  # rule: outflow 90%+ of inflow

# Everyday activity of new fraud accounts (not dormant ones), so they don't look silent until their case
EVERYDAY_PAYMENTS = (5, 10)  # small unlabelled payments per account
EVERYDAY_AMOUNT = (100, 3_000)
EVERYDAY_ATM_SHARE = 0.2  # share of outgoing everyday payments that are ATM withdrawals
EVERYDAY_IN_SHARE = 0.5  # after the case, share of everyday payments that come in
EVERYDAY_QUIET_DAYS = 7  # no everyday payments until this many days after the case ends


def pick_int(rng, low_high):
    """Random whole number in [low, high], both included."""
    return int(rng.integers(low_high[0], low_high[1] + 1))


def later(rng, ts, minutes):
    """A time a random number of minutes (in the given range) after ts, to the second."""
    return ts + timedelta(seconds=pick_int(rng, (minutes[0] * 60, minutes[1] * 60)))


def case_start(rng, start, first_day, last_day):
    """A random daytime moment on a day between first_day and last_day of the window."""
    return start + timedelta(days=pick_int(rng, (first_day, last_day)), hours=pick_int(rng, DAY_HOURS), minutes=pick_int(rng, (0, 59)))


def old_date(rng, start, age_days=OLD_ACCOUNT_DAYS):
    """An opening date age_days before the data starts."""
    return start.date() - timedelta(days=pick_int(rng, age_days))


def new_device(out):
    """A fresh FD device ID."""
    out["devices"] += 1
    return f"FD{out['devices']}"


def new_account(out, case, role, opened_on):
    """Create a fraud-side individual account with its own device and give it a role in the case."""
    account = {"account_id": f"FA{len(out['accounts']) + 1}", "type": "individual", "opened_on": opened_on, "device_id": new_device(out)}
    out["accounts"].append(account)
    case["roles"][account["account_id"]] = role
    return account


def pick_people(rng, case, individuals, n, role):
    """Pick n different normal individuals (victims or senders) and give them a role in the case."""
    people = [individuals[i] for i in rng.choice(len(individuals), size=n, replace=False)]
    for person in people:
        case["roles"][person["account_id"]] = role
    return people


def pay(out, rng, case, ts, src, dst, amount, channel=None, device=None):
    """Record one payment and, if case is given, its labels; src/dst are account dicts or CASH_ACCOUNT. Returns the rounded amount."""
    amount = round(float(amount), 2)
    if channel is None:
        channel = pick_channel(rng, amount)
    if device is None:
        # Cash rows have no device; otherwise the sender's own phone
        device = "" if channel in ("ATM", "CASH") else src["device_id"]
    src_id = src if src == CASH_ACCOUNT else src["account_id"]
    dst_id = dst if dst == CASH_ACCOUNT else dst["account_id"]
    txn_id = f"FT{len(out['txns']) + 1}"
    out["txns"].append({"txn_id": txn_id, "timestamp": ts, "from_account": src_id, "to_account": dst_id, "amount": amount, "channel": channel, "device_id": device})
    if case is None:  # everyday payments are not labelled
        return amount
    for acc in (src_id, dst_id):
        if acc != CASH_ACCOUNT:
            out["labels"].append({"case_id": case["case_id"], "scenario": case["scenario"], "account_id": acc, "role": case["roles"][acc], "txn_id": txn_id})
    return amount


def everyday(out, rng, account, case_begin, case_end, start, days):
    """A few small unlabelled payments: only spending before the case day, spending or receiving 7+ days after it."""
    first_day = max(0, (account["opened_on"] - start.date()).days)
    before = list(range(first_day, (case_begin - start).days))
    after = list(range((case_end - start).days + EVERYDAY_QUIET_DAYS + 1, days))
    if not before + after:
        return
    for k in range(pick_int(rng, EVERYDAY_PAYMENTS)):
        # The first one always goes before the case when there is room, so the account is never silent till then
        day = int(rng.choice(before if k == 0 and before else before + after))
        ts = case_start(rng, start, day, day)
        other = out["pool"][int(rng.integers(len(out["pool"])))]
        amount = rng.uniform(*EVERYDAY_AMOUNT)
        # Before the case only outgoing, so no small inflows sit ahead of the case money in the FIFO queue
        if day in after and rng.random() < EVERYDAY_IN_SHARE:
            pay(out, rng, None, ts, other, account, amount)
        elif rng.random() < EVERYDAY_ATM_SHARE:
            pay(out, rng, None, ts, account, CASH_ACCOUNT, round(amount, -2), "ATM")
        else:
            pay(out, rng, None, ts, account, other, amount)


def mule_ring(out, rng, case, individuals, start, days):
    """Victims pay a new collector by UPI; it passes the money by IMPS to mules, who take some cash at an ATM
    and send the rest by NEFT to a new exit account. Collector and mules pay from 1 or 2 shared devices."""
    t = case_start(rng, start, 0, days - 2)
    collector = new_account(out, case, "collector", t.date() - timedelta(days=pick_int(rng, NEW_ACCOUNT_DAYS)))
    mules = [new_account(out, case, "mule", old_date(rng, start)) for _ in range(pick_int(rng, RING_MULES))]
    exit_account = new_account(out, case, "exit", t.date() - timedelta(days=pick_int(rng, NEW_ACCOUNT_DAYS)))
    shared = [new_device(out) for _ in range(pick_int(rng, RING_SHARED_DEVICES))]

    collected = 0.0
    for victim in pick_people(rng, case, individuals, pick_int(rng, RING_VICTIMS), "victim"):
        collected += pay(out, rng, case, t, victim, collector, round(rng.uniform(*VICTIM_AMOUNT), -2), "UPI")
        t = later(rng, t, VICTIM_GAP_MINUTES)

    # Collector splits its pass-on amount evenly across the mules (shared device 1)
    per_mule = collected * rng.uniform(*RING_PASS_SHARE) / len(mules)
    for mule in mules:
        t = later(rng, t, RING_WAIT_MINUTES)
        got = pay(out, rng, case, t, collector, mule, per_mule, "IMPS", shared[0])
        # Mule: some cash at an ATM, the rest to the exit account (last shared device)
        passed = got * rng.uniform(*RING_PASS_SHARE)
        cash = min(ATM_MAX, round(passed * MULE_CASH_SHARE, -2))
        mule_time = later(rng, t, RING_WAIT_MINUTES)
        pay(out, rng, case, mule_time, mule, CASH_ACCOUNT, cash, "ATM")
        pay(out, rng, case, later(rng, mule_time, RING_WAIT_MINUTES), mule, exit_account, passed - cash, "NEFT", shared[-1])


def layering_chain(out, rng, case, individuals, start, days):
    """Money moves source -> layers -> sink over 3-5 hops; at least one layer has two accounts (a split, then a merge)."""
    hops = pick_int(rng, CHAIN_HOPS)
    widths = [pick_int(rng, (1, 2)) for _ in range(hops - 1)]
    widths[int(rng.integers(hops - 1))] = 2  # force at least one split and merge
    levels = [[new_account(out, case, "source", old_date(rng, start))]]
    levels += [[new_account(out, case, "layer", old_date(rng, start)) for _ in range(w)] for w in widths]
    levels.append([new_account(out, case, "sink", old_date(rng, start))])

    source_id = levels[0][0]["account_id"]
    received = {source_id: rng.uniform(*CHAIN_AMOUNT)}  # the source sends all of this
    ready = {source_id: case_start(rng, start, 0, days - 2)}  # when each account has all its money
    for i in range(hops):
        for j, sender in enumerate(levels[i]):
            nxt = levels[i + 1]
            # Two accounts paying two accounts go pairwise; otherwise fan out (split) or fan in (merge)
            receivers = [nxt[j]] if len(levels[i]) == 2 and len(nxt) == 2 else nxt
            share = 1.0 if i == 0 else rng.uniform(*CHAIN_PASS_SHARE)
            send = received[sender["account_id"]] * share
            if len(receivers) == 1:
                parts = [send]
            else:
                first = send * rng.uniform(*SPLIT_SHARE)
                parts = [first, send - first]
            t = ready[sender["account_id"]]
            for receiver, part in zip(receivers, parts):
                t = later(rng, t, CHAIN_WAIT_MINUTES)
                rid = receiver["account_id"]
                received[rid] = received.get(rid, 0.0) + pay(out, rng, case, t, sender, receiver, part)
                ready[rid] = max(ready.get(rid, t), t)


def money_loop(out, rng, case, individuals, start, days):
    """3-6 accounts pay each other in a circle, in time order, and most of the money returns to the first one."""
    members = [new_account(out, case, "member", old_date(rng, start)) for _ in range(pick_int(rng, LOOP_SIZE))]
    t = case_start(rng, start, 0, days - 4)
    amount = rng.uniform(*LOOP_AMOUNT)
    for k, sender in enumerate(members):
        receiver = members[(k + 1) % len(members)]  # the last member pays the first
        amount = pay(out, rng, case, t, sender, receiver, amount) * rng.uniform(*LOOP_PASS_SHARE)
        t = later(rng, t, LOOP_WAIT_MINUTES)


def scatter_gather(out, rng, case, individuals, start, days):
    """S pays 3-5 middle accounts, and each middle pays most of it to the same T within 48 hours."""
    source = new_account(out, case, "source", old_date(rng, start))
    middles = [new_account(out, case, "middle", old_date(rng, start)) for _ in range(pick_int(rng, SG_MIDDLES))]
    sink = new_account(out, case, "sink", old_date(rng, start))
    t = case_start(rng, start, 0, days - 3)
    for middle in middles:
        got = pay(out, rng, case, t, source, middle, rng.uniform(*SG_AMOUNT))
        pay(out, rng, case, later(rng, t, SG_HOLD_MINUTES), middle, sink, got * rng.uniform(*SG_PASS_SHARE))
        t = later(rng, t, SG_GAP_MINUTES)


def dormant_wakeup(out, rng, case, individuals, start, days):
    """An account silent since it opened years ago wakes up after day 45, receives big money and moves it on."""
    dormant = new_account(out, case, "dormant", old_date(rng, start, DORMANT_AGE_DAYS))
    exit_account = new_account(out, case, "exit", old_date(rng, start))
    t = case_start(rng, start, DORMANT_SILENT_DAYS, days - 7)
    for sender in pick_people(rng, case, individuals, pick_int(rng, DORMANT_PAYMENTS), "sender"):
        got = pay(out, rng, case, t, sender, dormant, rng.uniform(*DORMANT_AMOUNT))
        t = later(rng, t, DORMANT_HOLD_MINUTES)
        pay(out, rng, case, t, dormant, exit_account, got * rng.uniform(*DORMANT_PASS_SHARE))
        t = later(rng, t, DORMANT_GAP_MINUTES)


def slow_mule(out, rng, case, individuals, start, days):
    """A mule holds each inflow for 2-8 hours (beating the 60-minute rule) but passes almost all of it on."""
    mule = new_account(out, case, "slow_mule", old_date(rng, start))
    exit_account = new_account(out, case, "exit", old_date(rng, start))
    t = case_start(rng, start, 0, days - 8)
    for sender in pick_people(rng, case, individuals, pick_int(rng, SLOW_PAYMENTS), "sender"):
        got = pay(out, rng, case, t, sender, mule, rng.uniform(*SLOW_AMOUNT))
        t = later(rng, t, SLOW_HOLD_MINUTES)
        pay(out, rng, case, t, mule, exit_account, got * rng.uniform(*SLOW_PASS_SHARE))
        t = later(rng, t, SLOW_GAP_MINUTES)


SCENARIOS = [
    ("mule_ring", mule_ring),
    ("layering_chain", layering_chain),
    ("money_loop", money_loop),
    ("scatter_gather", scatter_gather),
    ("dormant_wakeup", dormant_wakeup),
    ("slow_mule", slow_mule),
]


def build(rng, normal_accounts, start, days, per_type=6):
    """Plant per_type cases of each fraud scenario. Returns (accounts, txns, labels) as lists of dicts."""
    # pool: normal accounts open before the data starts, for everyday payments
    pool = [a for a in normal_accounts if a["opened_on"] < start.date()]
    out = {"accounts": [], "txns": [], "labels": [], "devices": 0, "pool": pool}
    # Victims and senders are normal individuals already open before the data starts
    individuals = [a for a in normal_accounts if a["type"] == "individual" and a["opened_on"] < start.date()]
    for scenario, plant in SCENARIOS:
        for k in range(1, per_type + 1):
            case = {"case_id": f"{scenario}_{k:02d}", "scenario": scenario, "roles": {}}
            n_accounts, n_txns = len(out["accounts"]), len(out["txns"])
            plant(out, rng, case, individuals, start, days)
            times = [t["timestamp"] for t in out["txns"][n_txns:]]
            for account in out["accounts"][n_accounts:]:
                if case["roles"][account["account_id"]] != "dormant":  # dormant accounts stay silent until they wake
                    everyday(out, rng, account, min(times), max(times), start, days)
    return out["accounts"], out["txns"], out["labels"]
