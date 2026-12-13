# ProductName

> "ProductName" is a placeholder until the team picks a name.

Built for **TechFiesta'27 (PICT), FinTech problem FT04: money-mule and layering network detection**.

ProductName reads a payments CSV and finds groups of accounts that move money together in suspicious ways. It traces the actual rupees hop by hop and gives an investigator explained **cases**. Each case lists the accounts, the payments, the time window, the pattern and its evidence, plus the innocent explanations that were checked.

Every score runs from 0 to 100 and shows **review priority, not probability of guilt**. Results are worded as "pattern consistent with ..., review recommended". A person always makes the final decision.

The full plan is in `docs/FT04-solution-plan.pdf`.

## Status

The project is being set up. The folder layout is in place and no engine code exists yet.

## How it works (planned)

1. **Ingest and validate:** map the input to the schema below and log any rejected rows.
2. **Graph and measurements:** accounts are nodes and payments are timed edges. Each account is measured over 1 hour, 24 hours and 7 days and compared with accounts of the same type. Only events before the scoring time are used.
3. **FIFO money tracing:** outgoing money uses the oldest unspent incoming money first, like a queue.
4. **Checks:** volume (fan-in, fan-out, bursts, structuring), flow (pass-through, layering chains, money loops) and group (communities, shared counterparties, shared devices).
5. **AI models:** Isolation Forest, plus XGBoost with SHAP explanations.
6. **Scoring:** an account is High only when 2 or more check families agree.
7. **Propagation:** a separate "network exposure" score based on damped personalised PageRank. It can never make an account High on its own.
8. **Cases and explanations:** reason codes linked to transaction IDs.

## Folder layout

```
data/raw/        IBM AML HI-Small CSVs (git-ignored, download separately)
data/generated/  synthetic generator output: transactions.csv, accounts.csv
data/answers/    planted-fraud ground truth (only engine/evaluation reads this)
engine/          detection engine (never imports Streamlit)
engine/detectors/ volume, flow and group checks
app/             Streamlit pages: queue, case, rings, account, evaluation
tests/           pytest tests
docs/            plan PDF and README material
```

## Input schema

**`transactions.csv`**

| Column | Meaning |
|---|---|
| `txn_id` | Unique payment ID |
| `timestamp` | When the payment happened |
| `from_account` | Sender account ID |
| `to_account` | Receiver account ID |
| `amount` | Amount in rupees |
| `channel` | One of `UPI`, `IMPS`, `NEFT`, `ATM`, `CASH` |
| `device_id` | Device used for the payment |

**`accounts.csv`**

| Column | Meaning |
|---|---|
| `account_id` | Unique account ID |
| `type` | One of `individual`, `shop`, `company` |
| `opened_on` | Date the account was opened |

**`data/answers/`** (ground truth for evaluation only): `case_id, scenario, account_id, role, txn_id`

## Data

- **Synthetic data:** our own generator with planted fraud scenarios and innocent look-alikes. It uses a fixed random seed, so the same seed always gives the same data.
- **IBM AML HI-Small:** download it from Kaggle (`ealtman2019/ibm-transactions-for-anti-money-laundering-aml`) and put the CSVs in `data/raw/`.

## Setup and running

To be added once `requirements.txt` and the app exist. Planned stack: Python 3.12, pandas, NumPy, NetworkX, scikit-learn, XGBoost, SHAP, Streamlit, st-cytoscape, Plotly, SQLite and pytest.

## Assumptions

To be filled in on 17 Dec.

## Limitations

To be filled in on 17 Dec.

## Open-source credits

To be filled in on 17 Dec.
