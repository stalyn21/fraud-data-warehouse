# Fraud Data Warehouse

[![CI](https://github.com/stalyn21/fraud-data-warehouse/actions/workflows/ci.yml/badge.svg)](https://github.com/stalyn21/fraud-data-warehouse/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

**[Versión en español](README.es.md)**

Incremental pipeline that takes card transactions from CSV files to a normalized database and a star schema, with data quality checks. Built with PostgreSQL 17, Python and Airflow 3.

## Architecture

```mermaid
flowchart LR
  CSV[CSV files] --> V[Validate and<br/>tokenize cards]
  V -->|valid rows| OLTP[(oltp<br/>normalized)]
  V -->|line and reason| OPS[(ops<br/>audit)]
  OLTP -->|rows after the watermark| DW[(dw<br/>star schema)]
  DW --> MART[mart<br/>views]
  DW --> Q[Quality checks] --> OPS
```

Airflow runs `migrate → ingest → load → check` every day. Each step is also a command of the `fraud-dw` CLI.

```mermaid
erDiagram
  dim_date ||--o{ fact_transaction : date_key
  dim_customer ||--o{ fact_transaction : customer_key
  dim_merchant ||--o{ fact_transaction : merchant_key
  fact_transaction {
    text trans_num PK
    timestamp occurred_at
    smallint hour
    numeric amount
    smallint customer_age
    numeric distance_km
    boolean is_fraud
  }
  dim_customer {
    int customer_key PK
    int customer_id
    text city
    text job
    boolean is_current
  }
```

## Design decisions

| Problem | Solution |
|---|---|
| A file is delivered twice | Files are identified by SHA-256 and skipped |
| A row is delivered twice | Upsert by `trans_num`; unchanged rows are not reprocessed |
| Late transactions and fraud labels | The watermark follows arrival order, not event time |
| Customers move or change jobs | Versioned dimension; each fact keeps the version it was recorded with |
| A step fails halfway | Each file and each load is a single database transaction |
| Two runs overlap | Writers are serialized with a PostgreSQL advisory lock |
| Bad data | Invalid rows are rejected; above 5 % the whole file is rolled back |
| Personal data | Card numbers become keyed HMAC tokens; names and streets are never stored |
| Model features | `mart.transaction_features` only uses earlier transactions, with no label leakage |

Rejected rows record the line number and reason, never their content.

## Quick start

Requires Docker with Compose and OpenSSL.

```bash
git clone https://github.com/stalyn21/fraud-data-warehouse.git
cd fraud-data-warehouse
./docker/create-env.sh
docker compose up --build -d --wait
```

Create sample data and run the pipeline. This part also needs [uv](https://docs.astral.sh/uv/):

```bash
uv run fraud-dw generate data/incoming/sample.csv --rows 20000
docker compose exec airflow airflow dags unpause fraud_warehouse
```

Follow the run at <http://localhost:8088>, then query the result:

```bash
docker compose exec postgres psql -U warehouse -c 'SELECT * FROM mart.fraud_by_category'
```

To run it on demand, without Airflow:

```bash
docker compose exec airflow /home/airflow/pipeline/bin/fraud-dw run /data/incoming
```

Remove everything, including the data: `docker compose down -v`.

### Using the Kaggle dataset

The pipeline accepts the files of [Credit Card Transactions Fraud Detection](https://www.kaggle.com/datasets/kartik2112/fraud-detection), a simulated dataset. Copy `fraudTrain.csv` or `fraudTest.csv` to `data/incoming/`. They are not included in this repository.

## Project structure

```
├── dags/                  Airflow DAG
├── docker/                Database and environment setup
├── src/fraud_dw/
│   ├── sql/               Migrations and transformations
│   ├── validation.py      Row validation and tokenization
│   ├── ingest.py          CSV → oltp
│   ├── load.py            oltp → dw
│   ├── quality.py         Data quality checks
│   ├── generate.py        Synthetic data
│   └── cli.py             Commands
└── tests/                 Tests against a real PostgreSQL
```

## Data quality

Every run stores its results in `ops.quality_result`. Errors fail the run; warnings are only logged.

| Check | Severity |
|---|---|
| `warehouse_is_not_empty` | error |
| `facts_match_source` | error |
| `derived_date_is_consistent` | error |
| `one_current_version_per_customer` | error |
| `no_future_transactions` | error |
| `plausible_customer_age` | warning |
| `plausible_fraud_rate` | warning |

## Development

```bash
uv sync
docker compose up -d --wait postgres
export TEST_DATABASE_URL="postgresql://warehouse:$(grep ^POSTGRES_PASSWORD= .env | cut -d= -f2)@localhost:55432/fraud_test"
uv run ruff check && uv run ruff format --check && uv run mypy
uv run pytest --cov=fraud_dw
```

Tests drop every schema, so they only run on databases whose name ends in `_test`.

## Limitations

- Airflow runs in a single container without login, published on localhost only. It is not a production deployment.
- The pipeline connects with the database owner; production should use separate roles.
- A correction that arrives later always wins, even if its file is older.
- Deletions in the source are not propagated.
- Changing `CARD_HASH_KEY` gives every card a new token and breaks customer history.
- Last four digits, birth dates and locations remain, so the warehouse still holds personal data.

## License

[MIT](LICENSE)
