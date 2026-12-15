"""End-to-end tests for engine.generator.generate (normal + look-alikes + planted fraud)."""
import pytest

from engine.generator import generate
from engine.schema import ACCOUNT_COLUMNS, CASH_ACCOUNT, LABEL_COLUMNS, TXN_COLUMNS, UPI_LIMIT

FRAUD_SCENARIOS = ["mule_ring", "layering_chain", "money_loop", "scatter_gather", "dormant_wakeup", "slow_mule"]


@pytest.fixture(scope="module")
def data():
    """Generate the full default dataset once for all tests in this file."""
    return generate(seed=42)


def test_columns_and_sizes(data):
    """Output has schema columns and stays inside the size ranges from the plan."""
    accounts, txns, labels = data
    assert list(accounts.columns) == ACCOUNT_COLUMNS
    assert list(txns.columns) == TXN_COLUMNS
    assert list(labels.columns) == LABEL_COLUMNS
    assert 2_000 <= len(accounts) <= 5_000
    assert 50_000 <= len(txns) <= 150_000


def test_ids_are_final_and_unique(data):
    """Temporary IDs are fully replaced by A00001 / T0000001 / D00001 style IDs."""
    accounts, txns, labels = data
    assert accounts["account_id"].is_unique
    assert txns["txn_id"].is_unique
    assert accounts["account_id"].str.fullmatch(r"A\d{5}").all()
    assert txns["txn_id"].str.fullmatch(r"T\d{7}").all()
    devices = txns.loc[txns["device_id"] != "", "device_id"]
    assert devices.str.fullmatch(r"D\d{5}").all()


def test_txn_ids_follow_time_order(data):
    """Payments are sorted by time, so T IDs increase with the timestamp."""
    _, txns, _ = data
    assert txns["timestamp"].is_monotonic_increasing


def test_every_txn_account_exists(data):
    """Every sender and receiver is a known account or the CASH sentinel."""
    accounts, txns, _ = data
    known = set(accounts["account_id"]) | {CASH_ACCOUNT}
    assert set(txns["from_account"]) <= known
    assert set(txns["to_account"]) <= known


def test_no_payment_before_account_opens(data):
    """No account sends or receives money before its opened_on date."""
    accounts, txns, _ = data
    opened = dict(zip(accounts["account_id"], accounts["opened_on"]))
    for column in ("from_account", "to_account"):
        real = txns[txns[column] != CASH_ACCOUNT]
        assert (real["timestamp"].dt.date >= real[column].map(opened)).all()


def test_no_upi_above_limit(data):
    """UPI is only used up to Rs 1 lakh."""
    _, txns, _ = data
    assert not ((txns["channel"] == "UPI") & (txns["amount"] > UPI_LIMIT)).any()


def test_every_planted_case_is_labelled(data):
    """Each fraud type has 6 cases, each look-alike type has 6 innocent cases, and labels point at real rows."""
    accounts, txns, labels = data
    cases = labels.groupby("scenario")["case_id"].nunique()
    for scenario in FRAUD_SCENARIOS:
        assert cases[scenario] == 6
    lookalikes = cases[cases.index.str.startswith("lookalike_")]
    assert len(lookalikes) == 6 and (lookalikes == 6).all()
    assert set(labels["account_id"]) <= set(accounts["account_id"])
    assert set(labels["txn_id"]) <= set(txns["txn_id"])


def test_label_account_is_sender_or_receiver(data):
    """Every label row's account really sent or received that payment."""
    _, txns, labels = data
    merged = labels.merge(txns, on="txn_id")
    involved = (merged["account_id"] == merged["from_account"]) | (merged["account_id"] == merged["to_account"])
    assert involved.all()


def test_same_seed_same_data():
    """The same seed gives identical data; a different seed gives different data."""
    first = generate(seed=7, n_accounts=2_000)
    again = generate(seed=7, n_accounts=2_000)
    other = generate(seed=8, n_accounts=2_000)
    for a, b in zip(first, again):
        assert a.equals(b)
    assert not first[1].equals(other[1])
