"""Normal background activity: individuals, shops and companies."""
from datetime import date, timedelta

import numpy as np

from engine.schema import CASH_ACCOUNT, UPI_LIMIT

# Share of small payments (up to the UPI limit) that use UPI; the rest use IMPS
UPI_SHARE = 0.85

# Account mix: shares of shops and companies; everyone else is an individual
SHOP_SHARE = 0.10
COMPANY_SHARE = 0.05

# Opening dates are spread evenly over this range (the last week of the data window is left out)
OPEN_FROM = date(2016, 1, 1)
OPEN_TO = date(2026, 11, 22)

# How busy each hour of the day is (0 to 23): quiet at night, busy in the day and evening
HOUR_WEIGHTS = [1, 1, 1, 1, 1, 2, 4, 6, 8, 10, 10, 10, 10, 10, 9, 9, 9, 10, 11, 11, 9, 6, 4, 2]

# Average number of events per account per day
SHOP_BUY_RATE = 0.35  # individual pays a shop
P2P_RATE = 0.08  # individual pays another individual
ATM_RATE = 0.03  # individual withdraws cash
SUPPLIER_RATE = 0.30  # shop pays a supplier company
DEPOSIT_RATE = 0.15  # shop deposits cash
B2B_RATE = 0.50  # company pays another company

# Amounts are log-normal: (median in rupees, spread); a bigger spread gives a wider range
SHOP_BUY_AMOUNT = (300, 1.0)
P2P_AMOUNT = (1500, 1.0)
SUPPLIER_AMOUNT = (5000, 0.8)
DEPOSIT_AMOUNT = (8000, 0.7)
B2B_AMOUNT = (150000, 0.8)
SALARY_AMOUNT = (30000, 0.5)

# ATM withdrawals are 1 to ATM_MAX_STEPS times ATM_STEP rupees
ATM_STEP = 500
ATM_MAX_STEPS = 20

# Share of individuals with a monthly salary, and the day of the month it is paid
EMPLOYED_SHARE = 0.80
SALARY_DAY = 1

# How unequal shop popularity is (log-normal spread); 0 makes all shops equally popular
SHOP_POPULARITY_SPREAD = 0.5

# Smallest payment, so rounding never gives zero
MIN_AMOUNT = 1.0

# Each sender has this many regular payees (usual shops, friends or suppliers) and pays only them
REGULAR_CONTACTS = 5


def pick_channel(rng, amount):
    """Pick a realistic bank channel for an account-to-account payment of this amount."""
    if amount <= UPI_LIMIT:
        return "UPI" if rng.random() < UPI_SHARE else "IMPS"
    # Above Rs 1 lakh UPI is not allowed, so use IMPS or NEFT
    return "IMPS" if rng.random() < 0.5 else "NEFT"


def make_accounts(rng, n_accounts):
    """Create the normal accounts, each with a type, an opening date and its own device."""
    n_shops = max(1, round(n_accounts * SHOP_SHARE))
    n_companies = max(1, round(n_accounts * COMPANY_SHARE))
    types = ["shop"] * n_shops + ["company"] * n_companies
    types += ["individual"] * (n_accounts - len(types))
    offsets = rng.integers(0, (OPEN_TO - OPEN_FROM).days + 1, size=n_accounts)
    return [
        {"account_id": f"NA{k}", "type": kind, "opened_on": OPEN_FROM + timedelta(days=int(offset)), "device_id": f"ND{k}"}
        for k, (kind, offset) in enumerate(zip(types, offsets), start=1)
    ]


def random_times(rng, start, days, n):
    """Return n random timestamps in [start, start + days), busier in the daytime."""
    hour_share = np.array(HOUR_WEIGHTS) / sum(HOUR_WEIGHTS)
    day = rng.integers(0, days, size=n)
    hour = rng.choice(24, size=n, p=hour_share)
    second = rng.integers(0, 3600, size=n)
    return [start + timedelta(days=int(d), hours=int(h), seconds=int(s)) for d, h, s in zip(day, hour, second)]


def random_amounts(rng, median_and_spread, n):
    """Return n log-normal amounts in rupees, rounded to paise."""
    median, spread = median_and_spread
    amounts = rng.lognormal(np.log(median), spread, size=n)
    return [round(max(float(a), MIN_AMOUNT), 2) for a in amounts]


def events(rng, ids, rate, days):
    """List each account once per event it has in the window (a Poisson count per account)."""
    counts = rng.poisson(rate * days, size=len(ids))
    return [i for i, c in zip(ids, counts) for _ in range(c)]


def payment(ts, sender, receiver, amount, channel, device):
    """Build one payment row (the txn_id is added later)."""
    return {"timestamp": ts, "from_account": sender, "to_account": receiver, "amount": amount, "channel": channel, "device_id": device}


def pay(rng, senders, pool, amount, start, days, devices, weights=None):
    """Each listed sender makes one bank payment to one of its regular payees from pool."""
    # dict.fromkeys keeps first-seen order, so the result is the same for the same seed
    regulars = {s: rng.choice(len(pool), size=REGULAR_CONTACTS, p=weights) for s in dict.fromkeys(senders)}
    picks = rng.integers(REGULAR_CONTACTS, size=len(senders))
    times = random_times(rng, start, days, len(senders))
    amounts = random_amounts(rng, amount, len(senders))
    return [
        payment(ts, s, pool[regulars[s][k]], amt, pick_channel(rng, amt), devices[s])
        for s, k, ts, amt in zip(senders, picks, times, amounts)
    ]


def atm_withdrawals(rng, people, start, days):
    """Individuals take cash out at ATMs in round amounts."""
    times = random_times(rng, start, days, len(people))
    steps = rng.integers(1, ATM_MAX_STEPS + 1, size=len(people))
    return [payment(ts, p, CASH_ACCOUNT, float(s * ATM_STEP), "ATM", "") for p, ts, s in zip(people, times, steps)]


def cash_deposits(rng, shops, start, days):
    """Shops pay their cash takings into the bank."""
    times = random_times(rng, start, days, len(shops))
    amounts = random_amounts(rng, DEPOSIT_AMOUNT, len(shops))
    return [payment(ts, CASH_ACCOUNT, s, amt, "CASH", "") for s, ts, amt in zip(shops, times, amounts)]


def salaries(rng, people, companies, start, days, devices):
    """Employed individuals get the same salary from one company on SALARY_DAY of every month."""
    pay_days = [d for d in range(days) if (start + timedelta(days=d)).day == SALARY_DAY]
    employed = [p for p in people if rng.random() < EMPLOYED_SHARE]
    employers = [str(c) for c in rng.choice(companies, size=len(employed))]  # plain str, not numpy str
    amounts = random_amounts(rng, SALARY_AMOUNT, len(employed))
    rows = []
    for person, company, amount in zip(employed, employers, amounts):
        for d in pay_days:
            ts = random_times(rng, start + timedelta(days=d), 1, 1)[0]
            rows.append(payment(ts, company, person, amount, pick_channel(rng, amount), devices[company]))
    return rows


def is_valid(txn, opened):
    """True if the payment is not to oneself and every account in it is already open."""
    if txn["from_account"] == txn["to_account"]:
        return False
    accounts = [a for a in (txn["from_account"], txn["to_account"]) if a != CASH_ACCOUNT]
    return all(txn["timestamp"].date() >= opened[a] for a in accounts)


def build(rng, n_accounts, start, days):
    """Make n_accounts normal accounts and their everyday payments over days. Returns (accounts, txns)."""
    accounts = make_accounts(rng, n_accounts)
    opened = {a["account_id"]: a["opened_on"] for a in accounts}
    devices = {a["account_id"]: a["device_id"] for a in accounts}
    people = [a["account_id"] for a in accounts if a["type"] == "individual"]
    shops = [a["account_id"] for a in accounts if a["type"] == "shop"]
    companies = [a["account_id"] for a in accounts if a["type"] == "company"]

    # Some shops are busier than others
    popularity = rng.lognormal(0, SHOP_POPULARITY_SPREAD, size=len(shops))
    popularity /= popularity.sum()

    txns = []
    txns += pay(rng, events(rng, people, SHOP_BUY_RATE, days), shops, SHOP_BUY_AMOUNT, start, days, devices, popularity)
    txns += pay(rng, events(rng, people, P2P_RATE, days), people, P2P_AMOUNT, start, days, devices)
    txns += atm_withdrawals(rng, events(rng, people, ATM_RATE, days), start, days)
    txns += pay(rng, events(rng, shops, SUPPLIER_RATE, days), companies, SUPPLIER_AMOUNT, start, days, devices)
    txns += cash_deposits(rng, events(rng, shops, DEPOSIT_RATE, days), start, days)
    txns += pay(rng, events(rng, companies, B2B_RATE, days), companies, B2B_AMOUNT, start, days, devices)
    txns += salaries(rng, people, companies, start, days, devices)

    # Drop self-payments and payments made before an account opened, then number in time order
    txns = sorted((t for t in txns if is_valid(t, opened)), key=lambda t: t["timestamp"])
    return accounts, [{"txn_id": f"NT{k}", **t} for k, t in enumerate(txns, start=1)]
