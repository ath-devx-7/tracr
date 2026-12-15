"""Innocent look-alikes: honest activity that looks a bit like fraud (payroll, shop, chit fund, ...)."""
from datetime import timedelta

from engine.generator.normal import pick_channel
from engine.schema import CASH_ACCOUNT

# All (low, high) pairs are ranges to draw from.
# Established accounts were opened this many days before the window starts
OLD_ACCOUNT_DAYS = (365, 3650)
# Waking hours for daytime payments
DAY_HOURS = (9, 21)

# Ordinary activity added to every core account we create
EVERYDAY_PAYMENTS = 8
EVERYDAY_AMOUNT = (100, 3000)
EVERYDAY_ATM = 2
EVERYDAY_ATM_AMOUNT = (500, 5000)

# Payroll: monthly salaries to many employees, paid out within one morning hour
PAYROLL_EMPLOYEES = (15, 40)
PAYROLL_SALARY = (20000, 80000)
PAYROLL_HOURS = (10, 11)
PAYROLL_CLIENT_PAYMENTS = 4
PAYROLL_CLIENT_AMOUNT = (300000, 900000)

# Popular shop: many small customer payments every day, weekly cash deposit and supplier payment
SHOP_CUSTOMERS = (40, 80)
SHOP_DAILY_PAYMENTS = (5, 15)
SHOP_PAYMENT_AMOUNT = (50, 2000)
SHOP_BANKING_EVERY_DAYS = 7
SHOP_CASH_DEPOSIT = (10000, 40000)
SHOP_SUPPLIERS = 2
SHOP_SUPPLIER_PAYMENT = (20000, 80000)

# Chit fund: members pay a fixed amount in the first days of each month, one member gets the pot
CHIT_MEMBERS = (10, 20)
CHIT_CONTRIBUTION = (5000, 20000)
CHIT_PAY_WINDOW_DAYS = 3
CHIT_PAYOUT_DAY = 5
CHIT_COMMISSION = 0.05

# Family loop: money goes round the family and comes back, with days between hops
FAMILY_SIZE = (3, 5)
FAMILY_LOOPS = 3
FAMILY_START_AMOUNT = (10000, 50000)
FAMILY_PASS_SHARE = (0.8, 1.0)
FAMILY_HOP_GAP_DAYS = (2, 7)

# Fundraiser: many donations within a few days, then one big payment to a hospital
FUND_DONORS = (40, 100)
FUND_DONATION = (100, 5000)
FUND_BURST_DAYS = 3
FUND_PAYOUT_DELAY_HOURS = (12, 48)
FUND_PAYOUT_SHARE = 0.95

# Student fees: a new account gets money from family and pays the college fee soon after
STUDENT_OPEN_DAY = (0, 20)
STUDENT_FEE_DAY = (5, 15)
STUDENT_SENDERS = (2, 5)
STUDENT_FEE = (100000, 300000)
STUDENT_SPLIT = (0.5, 1.5)
STUDENT_GATHER_DAYS = 3
STUDENT_PAY_DELAY_HOURS = (2, 24)


def new_account(out, acct_type, opened_on):
    """Create one of our own accounts (with its own device) and return it."""
    k = len(out["accounts"]) + 1
    acct = {"account_id": f"LA{k}", "type": acct_type, "opened_on": opened_on, "device_id": f"LD{k}"}
    out["accounts"].append(acct)
    return acct


def add_txn(out, ts, from_id, to_id, amount, channel, device_id):
    """Append one transaction and return its id."""
    txn_id = f"LT{len(out['txns']) + 1}"
    out["txns"].append({
        "txn_id": txn_id, "timestamp": ts, "from_account": from_id, "to_account": to_id,
        "amount": float(round(amount, 2)), "channel": channel, "device_id": device_id,
    })
    return txn_id


def pay(out, rng, sender, receiver, amount, ts):
    """Account-to-account payment from the sender's own device."""
    return add_txn(out, ts, sender["account_id"], receiver["account_id"], amount,
                   pick_channel(rng, amount), sender["device_id"])


def atm(out, acct, amount, ts):
    """ATM cash withdrawal."""
    return add_txn(out, ts, acct["account_id"], CASH_ACCOUNT, amount, "ATM", "")


def deposit(out, acct, amount, ts):
    """Cash deposit into the account."""
    return add_txn(out, ts, CASH_ACCOUNT, acct["account_id"], amount, "CASH", "")


def label(out, case_id, acct, txn_id):
    """Mark one (core account, txn) pair of a case as innocent."""
    scenario = case_id.rsplit("_", 1)[0]  # "lookalike_payroll_03" -> "lookalike_payroll"
    out["labels"].append({"case_id": case_id, "scenario": scenario, "account_id": acct["account_id"],
                          "role": "innocent", "txn_id": txn_id})


def pick(rng, normal_accounts, n, acct_type):
    """Pick n different normal accounts of one type, in random order."""
    pool = [a for a in normal_accounts if a["type"] == acct_type]
    return [pool[i] for i in rng.choice(len(pool), size=n, replace=False)]


def count(rng, pair):
    """Random whole number from a (low, high) range, both ends included."""
    return int(rng.integers(pair[0], pair[1] + 1))


def old_date(rng, start):
    """Opening date of an established account, well before the window."""
    return (start - timedelta(days=count(rng, OLD_ACCOUNT_DAYS))).date()


def random_time(rng, begin, end):
    """Random moment in [begin, end)."""
    return begin + timedelta(seconds=int(rng.integers(0, (end - begin).total_seconds())))


def at(rng, start, day, hours):
    """Random moment on window day `day`, between hours[0] and hours[1]."""
    return start + timedelta(days=day, seconds=int(rng.integers(hours[0] * 3600, hours[1] * 3600)))


def everyday(out, rng, acct, normal_accounts, begin, end):
    """Add a few small ordinary payments and ATM withdrawals so the account isn't only its pattern."""
    for _ in range(EVERYDAY_PAYMENTS):
        payee = normal_accounts[int(rng.integers(len(normal_accounts)))]
        pay(out, rng, acct, payee, round(rng.uniform(*EVERYDAY_AMOUNT)), random_time(rng, begin, end))
    for _ in range(EVERYDAY_ATM):
        atm(out, acct, round(rng.uniform(*EVERYDAY_ATM_AMOUNT), -2), random_time(rng, begin, end))


def payroll(out, rng, normal_accounts, start, days, case_id):
    """Company pays fixed salaries to many employees on the same day each month (looks like fan-out)."""
    end = start + timedelta(days=days)
    company = new_account(out, "company", old_date(rng, start))
    employees = pick(rng, normal_accounts, count(rng, PAYROLL_EMPLOYEES), "individual")
    salaries = [round(rng.uniform(*PAYROLL_SALARY), -2) for _ in employees]
    # Client invoices are where the salary money comes from
    for client in pick(rng, normal_accounts, PAYROLL_CLIENT_PAYMENTS, "company"):
        amount = round(rng.uniform(*PAYROLL_CLIENT_AMOUNT), -2)
        label(out, case_id, company, pay(out, rng, client, company, amount, random_time(rng, start, end)))
    pay_day = int(rng.integers(0, 28))  # same day of every 30-day month
    for month in range(days // 30):
        for employee, salary in zip(employees, salaries):
            ts = at(rng, start, pay_day + 30 * month, PAYROLL_HOURS)
            label(out, case_id, company, pay(out, rng, company, employee, salary, ts))
    everyday(out, rng, company, normal_accounts, start, end)


def popular_shop(out, rng, normal_accounts, start, days, case_id):
    """Shop gets many small customer payments (looks like fan-in), banks cash and pays suppliers weekly."""
    end = start + timedelta(days=days)
    shop = new_account(out, "shop", old_date(rng, start))
    customers = pick(rng, normal_accounts, count(rng, SHOP_CUSTOMERS), "individual")
    suppliers = pick(rng, normal_accounts, SHOP_SUPPLIERS, "company")
    for day in range(days):
        for _ in range(count(rng, SHOP_DAILY_PAYMENTS)):
            customer = customers[int(rng.integers(len(customers)))]
            amount = round(rng.uniform(*SHOP_PAYMENT_AMOUNT))
            label(out, case_id, shop, pay(out, rng, customer, shop, amount, at(rng, start, day, DAY_HOURS)))
        if day % SHOP_BANKING_EVERY_DAYS == SHOP_BANKING_EVERY_DAYS - 1:
            cash = round(rng.uniform(*SHOP_CASH_DEPOSIT), -2)
            label(out, case_id, shop, deposit(out, shop, cash, at(rng, start, day, DAY_HOURS)))
            supplier = suppliers[int(rng.integers(len(suppliers)))]
            amount = round(rng.uniform(*SHOP_SUPPLIER_PAYMENT), -2)
            label(out, case_id, shop, pay(out, rng, shop, supplier, amount, at(rng, start, day, DAY_HOURS)))
    everyday(out, rng, shop, normal_accounts, start, end)


def chit_fund(out, rng, normal_accounts, start, days, case_id):
    """Members pay the organiser monthly, who pays the pooled pot to one member (looks like gather-scatter)."""
    end = start + timedelta(days=days)
    organiser = new_account(out, "individual", old_date(rng, start))
    members = pick(rng, normal_accounts, count(rng, CHIT_MEMBERS), "individual")
    contribution = round(rng.uniform(*CHIT_CONTRIBUTION), -3)
    first_day = int(rng.integers(0, 30 - CHIT_PAYOUT_DAY))
    for month in range(days // 30):
        day = first_day + 30 * month
        for member in members:
            ts = at(rng, start, day + int(rng.integers(CHIT_PAY_WINDOW_DAYS)), DAY_HOURS)
            txn_id = pay(out, rng, member, organiser, contribution, ts)
            label(out, case_id, organiser, txn_id)
            label(out, case_id, member, txn_id)
        winner = members[month]  # members are in random order, so each month a different one wins
        pot = contribution * len(members) * (1 - CHIT_COMMISSION)
        txn_id = pay(out, rng, organiser, winner, pot, at(rng, start, day + CHIT_PAYOUT_DAY, DAY_HOURS))
        label(out, case_id, organiser, txn_id)
        label(out, case_id, winner, txn_id)
    everyday(out, rng, organiser, normal_accounts, start, end)


def family_loop(out, rng, normal_accounts, start, days, case_id):
    """Family members pass money round until it comes back (looks like a loop), but days apart."""
    members = pick(rng, normal_accounts, count(rng, FAMILY_SIZE), "individual")
    latest_start = days - FAMILY_SIZE[1] * FAMILY_HOP_GAP_DAYS[1]  # leaves room for the slowest loop
    for _ in range(FAMILY_LOOPS):
        amount = round(rng.uniform(*FAMILY_START_AMOUNT), -2)
        ts = at(rng, start, int(rng.integers(0, latest_start)), DAY_HOURS)
        for i, sender in enumerate(members):
            receiver = members[(i + 1) % len(members)]  # the last member sends back to the first
            txn_id = pay(out, rng, sender, receiver, amount, ts)
            label(out, case_id, sender, txn_id)
            label(out, case_id, receiver, txn_id)
            # Each person keeps a little and passes the rest on a few days later
            amount = round(amount * rng.uniform(*FAMILY_PASS_SHARE), -2)
            ts += timedelta(days=rng.uniform(*FAMILY_HOP_GAP_DAYS))


def fundraiser(out, rng, normal_accounts, start, days, case_id):
    """Many donations in a short burst, then one big hospital payment (looks like fan-in + pass-through)."""
    end = start + timedelta(days=days)
    fund = new_account(out, "individual", old_date(rng, start))
    hospital = out["hospital"]
    burst_start = start + timedelta(days=int(rng.integers(0, days - FUND_BURST_DAYS - 2)))
    burst_end = burst_start + timedelta(days=FUND_BURST_DAYS)
    total = 0
    for donor in pick(rng, normal_accounts, count(rng, FUND_DONORS), "individual"):
        amount = round(rng.uniform(*FUND_DONATION))
        label(out, case_id, fund, pay(out, rng, donor, fund, amount, random_time(rng, burst_start, burst_end)))
        total += amount
    ts = burst_end + timedelta(hours=rng.uniform(*FUND_PAYOUT_DELAY_HOURS))
    label(out, case_id, fund, pay(out, rng, fund, hospital, total * FUND_PAYOUT_SHARE, ts))
    everyday(out, rng, fund, normal_accounts, start, end)


def student_fees(out, rng, normal_accounts, start, days, case_id):
    """New student account gets family money and pays the college fee soon after (looks like pass-through)."""
    end = start + timedelta(days=days)
    open_time = start + timedelta(days=count(rng, STUDENT_OPEN_DAY))
    student = new_account(out, "individual", open_time.date())
    college = out["college"]
    senders = pick(rng, normal_accounts, count(rng, STUDENT_SENDERS), "individual")
    fee = round(rng.uniform(*STUDENT_FEE), -3)
    gather_start = open_time + timedelta(days=count(rng, STUDENT_FEE_DAY))
    gather_end = gather_start + timedelta(days=STUDENT_GATHER_DAYS)
    total, last = 0, gather_start
    for sender in senders:
        # Each relative sends roughly an equal share of the fee
        amount = round(fee / len(senders) * rng.uniform(*STUDENT_SPLIT), -2)
        ts = random_time(rng, gather_start, gather_end)
        label(out, case_id, student, pay(out, rng, sender, student, amount, ts))
        total, last = total + amount, max(last, ts)
    ts = last + timedelta(hours=rng.uniform(*STUDENT_PAY_DELAY_HOURS))
    label(out, case_id, student, pay(out, rng, student, college, total, ts))
    everyday(out, rng, student, normal_accounts, open_time, end)


def build(rng, normal_accounts, start, days, per_type=6):
    """Plant per_type copies of each of the 6 innocent look-alikes. Returns (accounts, txns, labels)."""
    out = {"accounts": [], "txns": [], "labels": []}
    # Only use people whose accounts already exist when the data starts
    normal_accounts = [a for a in normal_accounts if a["opened_on"] < start.date()]
    # One hospital and one college shared by every copy, each with some everyday activity
    for place in ("hospital", "college"):
        out[place] = new_account(out, "company", old_date(rng, start))
        everyday(out, rng, out[place], normal_accounts, start, start + timedelta(days=days))
    scenarios = [
        ("lookalike_payroll", payroll), ("lookalike_popular_shop", popular_shop),
        ("lookalike_chit_fund", chit_fund), ("lookalike_family_loop", family_loop),
        ("lookalike_fundraiser", fundraiser), ("lookalike_student_fees", student_fees),
    ]
    for scenario, make in scenarios:
        for k in range(1, per_type + 1):
            make(out, rng, normal_accounts, start, days, f"{scenario}_{k:02d}")
    return out["accounts"], out["txns"], out["labels"]
