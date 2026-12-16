# tracr

Built for **TechFiesta'27 (PICT), FinTech problem FT04: money-mule and layering network detection**.

tracr reads a payments CSV and finds groups of accounts that move money together in suspicious ways. It traces the actual rupees hop by hop and gives an investigator explained **cases**. Each case lists the accounts, the payments, the time window, the pattern and its evidence, plus the innocent explanations that were checked.

Every score runs from 0 to 100 and shows **review priority, not probability of guilt**. Results are worded as "pattern consistent with ..., review recommended". A person always makes the final decision.

The full plan is in `docs/FT04-solution-plan.pdf`.

## How it works

1. **Ingest and validate:** map the input to the schema below and log rejected rows in `rejected.csv`.
2. **Graph and measurements:** accounts are nodes and payments are timed arrows. Every hour an account is active, it is measured over 1 hour, 24 hours and 7 days: senders and receivers, share of money passed on, how long money stays, share of new contacts and account age. Each account is compared with others of its type (shops with shops). Only payments before that hour are used.
3. **FIFO money tracing** (first in, first out): each account keeps a queue of incoming money, and outgoing money uses the oldest unspent money first, like a queue at a counter. Money already in the account before the data starts counts as its own funds.
4. **Checks**, in three families:
   - **Volume:** fan-in, fan-out, bursts, structuring (amounts just under limits), dormant account wakes up, new account with big money.
   - **Flow:** pass-through, traced layering chains, money loops, channel switch, "nothing stays" (slow mule), scatter-gather.
   - **Group:** tight groups found with Louvain community detection after removing hubs, shared counterparties, shared device IDs.
5. **AI models:** Isolation Forest (needs no labels) and XGBoost, with SHAP reasons on the case page.
6. **Scoring** (every midnight, over the 7 days before it): the strongest signal in each family, combined with the AI scores. An account is **High only when 2 or more families agree**, its score is 70+, and no innocent explanation fits.
7. **Network exposure:** a separate score from damped personalised PageRank: suspicion spreads from High accounts along the money trail and gets weaker at each step. Hubs don't pass it on, and it can **never make an account High on its own**.
8. **Cases:** High and Medium accounts linked by a shared pattern (chain, loop, scatter-gather, shared device, shared contacts or tight group) form one case. Every reason is tied to payment IDs.

The dashboard covers all seven FT04 features:

| FT04 feature | Where to see it |
|---|---|
| Transaction graph construction | Case page: clickable money graph and timeline |
| Community detection | Rings page: suspicious groups |
| Suspicious-account identification | Queue and Account pages |
| Circular transaction detection | Rings page: money loops |
| Multi-hop transaction analysis | Case page: traced layering chains |
| Risk propagation | Account page (exposure over time) and Case page |
| Investigation dashboard | All pages; analyst decisions are saved in SQLite |

## Folder layout

```
data/raw/         IBM AML HI-Small CSVs (git-ignored, download separately)
data/generated/   synthetic generator output: transactions.csv, accounts.csv
data/answers/     planted-fraud ground truth (only engine/evaluation reads this)
data/models/      trained models (git-ignored)
data/output/      pipeline and evaluation outputs (git-ignored)
engine/           detection engine (never imports Streamlit)
engine/detectors/ volume, flow and group checks
app/              Streamlit pages: queue, case, rings, account, evaluation
api/              FastAPI server: serves the pipeline's outputs to the React app
web/              React app (Vite, TypeScript, Tailwind): overview, queue, case, rings, accounts, evaluation
tests/            pytest tests
docs/             plan PDF and README material
```

## Input schema

**`transactions.csv`**

| Column | Meaning |
|---|---|
| `txn_id` | Unique payment ID |
| `timestamp` | When the payment happened (`YYYY-MM-DD HH:MM:SS`) |
| `from_account` | Sender account ID (`CASH` for a cash deposit) |
| `to_account` | Receiver account ID (`CASH` for an ATM withdrawal) |
| `amount` | Amount in rupees |
| `channel` | One of `UPI`, `IMPS`, `NEFT`, `ATM`, `CASH` |
| `device_id` | Device used for the payment (may be empty) |

**`accounts.csv`**

| Column | Meaning |
|---|---|
| `account_id` | Unique account ID |
| `type` | One of `individual`, `shop`, `company` |
| `opened_on` | Date the account was opened (`YYYY-MM-DD`) |

**`data/answers/`** (ground truth for evaluation only): `case_id, scenario, account_id, role, txn_id`

## Data

- **Synthetic data:** our own generator, with a fixed random seed (the same seed always gives the same data). It produces 4,895 accounts and 141,018 payments over 60 days: normal people, shops and companies. It plants 6 cases of each fraud type (victim-fed mule rings, layering chains of 3 to 5 hops, money loops, scatter-gather, dormant accounts that wake up, slow mules). It also adds 6 cases of each innocent look-alike (a payroll company, a popular shop, a chit fund, a family that sends money in a loop, a flash fundraiser, a student receiving fees).
- **IBM AML HI-Small:** download it from Kaggle (`ealtman2019/ibm-transactions-for-anti-money-laundering-aml`) and put the CSVs in `data/raw/`. It's converted into the same schema: 4,487,133 of its 5,078,345 rows pass validation, and the rest are logged as rejected.

| | Synthetic (our generator) | IBM HI-Small |
|---|---|---|
| Payments | 141,018 | 4,487,133 (of 5,078,345 raw rows) |
| Accounts | 4,895 | 515,088 listed; 422,734 send or receive money |
| Time period | 60 days (1 Oct to 29 Nov 2026) | About 18 days (1 to 18 Sep 2022) |
| File size | 8.2 MB | 333 MB after conversion (454 MB raw) |
| Known fraud | 36 planted cases (6 types × 6) | 5,166 laundering payments in 2,338 cases: 370 follow a named pattern, 1,968 are single unassigned payments |
| Innocent look-alikes | 36 cases (6 types × 6) | None |
| Device IDs | Yes | No |

The synthetic data runs through the whole pipeline in about a minute and a half and is the only dataset with innocent look-alikes and device IDs. IBM is the large, independent check; its laundering is rare (about 1 payment in 870 is labelled).

## Getting started

### Prerequisites

- Python 3.12
- Node.js 22 or newer (only for the React dashboard)
- About 2 GB of free RAM for our data; about 8 GB for the IBM time and memory check

### Installation

From the project folder:

```bash
python -m venv .venv
source .venv/bin/activate          # on Windows: .venv\Scripts\activate
pip install -r requirements.txt

cd web
npm install
npm run build                      # builds the React app into web/dist
cd ..
```

### Quick start (once the data and results exist)

```bash
source .venv/bin/activate
uvicorn api.main:app --port 8000
```

Open http://localhost:8000. This one server sends the pipeline's results to the React app and serves the app itself. Stop it with Ctrl+C.

The original Streamlit dashboard still works too: `streamlit run app/main.py`, then open http://localhost:8501.

### Full run from scratch

Run these in order the first time, or after changing the engine:

```bash
# 1. Generate the synthetic data (and its answers)
python -c "from engine.generator import write_files; write_files()"

# 2. Optional: convert IBM HI-Small (CSVs from Kaggle in data/raw/)
python -c "from engine.ingest import convert_ibm; convert_ibm()"

# 3. Train the models (only the evaluation code reads the answers)
python -c "from engine.ingest import load_dataset; from engine.evaluation import train_models; train_models('generated', *load_dataset('data/generated'))"

# 4. Run every stage and save the results the dashboards read (about 4 minutes)
python -m engine.pipeline data/generated

# 5. Evaluation tables (about 6 minutes) and, optionally, the IBM time and memory check (about 16 minutes)
python -m engine.evaluation
python -m engine.evaluation ibm

# 6. Start the dashboard
uvicorn api.main:app --port 8000
```

Restart `uvicorn` after steps 4 or 5 so it reads the new results.

### Running on IBM HI-Small

First convert IBM into our format (step 2 above). Then run the pipeline with IBM's own models (`model_name='ibm'`). Don't use `python -m engine.pipeline data/raw/ibm`, which loads the synthetic-data models.

The whole dataset (4.49M payments) likely takes 2 to 6 hours and may come close to 15 GB of RAM:

```bash
python -c "from engine import pipeline; pipeline.run('data/raw/ibm', 'data/output/ibm', model_name='ibm')"
```

To stop only this run if memory runs out, put `systemd-run --user --scope -p MemoryMax=12G` in front of the command (Linux).

A faster slice of the first 2M payments (about 11 days of IBM, the same slice the IBM models trained on) takes about an hour:

```bash
python -c "
import os, shutil, pandas as pd
t = pd.read_csv('data/raw/ibm/transactions.csv', dtype=str)
t = t.sort_values('timestamp', kind='stable').head(2_000_000)
os.makedirs('data/raw/ibm_2m', exist_ok=True)
t.to_csv('data/raw/ibm_2m/transactions.csv', index=False)
shutil.copy('data/raw/ibm/accounts.csv', 'data/raw/ibm_2m/accounts.csv')
"
python -c "from engine import pipeline; pipeline.run('data/raw/ibm_2m', 'data/output/ibm_2m', model_name='ibm')"
```

To show the IBM results on the website, start the server pointed at them (use `ibm_2m` if you ran the slice):

```bash
TRACR_OUTPUT=data/output/ibm TRACR_MODEL=ibm uvicorn api.main:app --port 8000
```

Start it again without the two settings to go back to the synthetic data. On IBM:

- The Evaluation page still shows the synthetic-data evaluation.
- Expect very few or no High accounts. IBM has no device IDs, so the shared-device check never fires, and most of its accounts appear only in single bursts.

### Development mode (editing the React app)

Run the API and the Vite dev server in two terminals; the page reloads as you edit `web/src/`:

```bash
uvicorn api.main:app --port 8000   # terminal 1
cd web && npm run dev              # terminal 2, then open http://localhost:5173
```

Run `npm run build` again when you're done, so http://localhost:8000 shows the new version.

### Tests

```bash
pytest                             # about 2 minutes; the end-to-end test takes most of it
```

## Evaluation

The results are measured on the **test part only**. Each ring stays entirely in one of the train, validation and test parts (60/20/20), and scatter-gather is held out of training. That leaves 11 rings, 24 look-alike accounts and 896 normal accounts. A ring counts as found when one case holds at least half of its fraud-side accounts. All the tables are also on the dashboard's Evaluation page.

| System | Precision top 10 | Recall top 10 | Rings found | Look-alikes High | Normal accounts High |
|---|---|---|---|---|---|
| Rules only | 90% | 91% | 11/11 | 0/24 | 2/896 |
| Rules + Isolation Forest | 70% | 73% | 8/11 | 0/24 | 0/896 |
| Full system | 100% | 100% | 11/11 | 0/24 | 0/896 |

Removing one part at a time from the full system:

| Removed | Rings found | Look-alikes High |
|---|---|---|
| Volume checks | 8/11 | 0/24 |
| Flow checks | 7/11 | 0/24 |
| Group checks | 9/11 | 0/24 |
| XGBoost | 8/11 | 0/24 |
| Isolation Forest | 11/11 | 0/24 |
| FIFO tracing (each payment matched only to the previous one) | 9/11 | 0/24 |
| Time order (payments traced in shuffled order) | 2/11 | 2/24 |

On the validation part, High cut-offs of 60 and 70 give the same results for all three weightings (60/40, 70/30 and 80/20 between families and AI). A cut-off of 80 finds fewer rings. The current settings (70, and 70/30) were **checked, not tuned**, on validation. The median time from a ring's first payment to its first High account is 34 hours. Scores are computed at midnight, so this is accurate to about a day.

**IBM HI-Small time and memory** (one machine, 16 cores, 15 GB RAM):

| Stage | Payments | Time | Peak memory so far |
|---|---|---|---|
| Load and check the CSVs | 4,487,133 | 12 s | 2.6 GB |
| Rule checks (volume, flow, group) | first 500,000 | 13 min 41 s | 5.8 GB |
| FIFO tracing | 4,487,133 | 37 s | 7.0 GB |
| Measurements (1 h, 24 h, 7 d) | 4,487,133 | 69 s | 7.3 GB |
| AI scores (XGBoost + Isolation Forest) | 4,487,133 | 23 s | 7.3 GB |

Tracing, measurements and AI scoring handle all of IBM in about 2 minutes and under 8 GB. The rule checks are the slow part: they run mostly in plain Python loops, one snapshot at a time.

## Assumptions

- Payments arrive in the schema above. Amounts are in rupees, and UPI payments go up to Rs 1 lakh.
- `CASH` stands for the outside world in cash deposits and ATM withdrawals. Cash rows aren't arrows in the graph.
- Money already in an account before the data starts is the account's own funds.
- Flow checks ignore inflows under Rs 10,000, and a chain hop must leave within 24 hours.
- A hub (20 or more different contacts in 7 days) is treated as a busy innocent account. It is removed before finding groups and doesn't pass on network exposure.
- Our data covers only 60 days, so "dormant" means no activity since the data starts, for an account opened years ago (instead of a literal 90-day gap).
- In the first 14 days of data the innocent checks have no history yet, so High also needs group evidence then.
- IBM's `Country` and `Direct` entities are treated as individuals. IBM laundering payments that aren't part of any pattern are kept as one case each.

## Limitations

- The data is generated, not from a real bank, so we can't claim real-world accuracy. Our team wrote both the generator and the detectors, which can make results look better than they really are. IBM gives an independent check, but only for the AI models (see below).
- The test part is small (11 rings), so one ring more or less moves recall by about 9 points.
- Precision in the top 20 can't go above 50% on our test part, because it holds only 10 cases.
- Two parts use the whole dataset at once, which slightly uses future data across accounts: "top 1% for its type" cut-offs, and the AI percentile ranks. Each account's own measurements use only earlier payments.
- Isolation Forest adds little on our data. On its own it lowers the scores of planted accounts (rules + Isolation Forest finds fewer rings than rules only).
- 3 of the 6 planted dormant accounts that wake up reach only Medium, not High. The thresholds were not loosened to catch them, to avoid overfitting.
- On IBM, the rule checks are too slow for all 4.5M payments: they were timed on the first 500,000 only. So the IBM models use measurements only, and no IBM account can reach High (which needs 2 rule families). The IBM models were trained on the first 2 million payments. IBM has no device IDs, so the shared-device check only works on our data.
- About 0.03% of IBM measurements show a pass-on share a few paise above 100%. Tracing rounds each lot to the paisa.
- Analyst decisions are stored by case ID, and case IDs are renumbered when the pipeline runs again. So an old decision can end up next to a different case.
- FIFO is an accounting convention, not proof of which rupee went where.
- We see only one bank's data; real mule networks use many banks. Very slow or very small mules can slip through. A tricked victim can look exactly like a willing mule. tracr recommends a review, and a person always decides.

## Open-source credits

tracr is built on these open-source projects:

- [pandas](https://pandas.pydata.org/) and [NumPy](https://numpy.org/): data handling
- [NetworkX](https://networkx.org/): graphs, Louvain community detection and PageRank
- [scikit-learn](https://scikit-learn.org/): Isolation Forest
- [XGBoost](https://xgboost.ai/): the supervised model
- [SHAP](https://github.com/shap/shap): reasons for XGBoost scores
- [joblib](https://joblib.readthedocs.io/): saving the Isolation Forest model
- [Streamlit](https://streamlit.io/): the dashboard
- [st-cytoscape](https://github.com/vivien000/st-cytoscape) and [Cytoscape.js](https://js.cytoscape.org/): the clickable money graph
- [Plotly](https://plotly.com/python/): charts
- [PyArrow](https://arrow.apache.org/docs/python/): Parquet files
- [SQLite](https://sqlite.org/): analyst decisions
- [FastAPI](https://fastapi.tiangolo.com/) and [Uvicorn](https://www.uvicorn.org/): the API behind the React app
- [React](https://react.dev/), [React Router](https://reactrouter.com/), [Vite](https://vite.dev/), [TypeScript](https://www.typescriptlang.org/) and [Tailwind CSS](https://tailwindcss.com/): the React app
- [cytoscape-dagre](https://github.com/cytoscape/cytoscape.js-dagre): the left-to-right money graph layout
- [Recharts](https://recharts.org/): charts in the React app
- [Geist](https://vercel.com/font) (via Fontsource): the React app's typeface
- [pytest](https://pytest.org/): tests

Data: the IBM Transactions for Anti-Money Laundering dataset (Altman et al., "Realistic Synthetic Financial Transactions for Anti-Money Laundering Models", NeurIPS 2023), from Kaggle.
