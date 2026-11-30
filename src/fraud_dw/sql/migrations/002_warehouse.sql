CREATE SCHEMA dw;

CREATE TABLE dw.dim_date (
    date_key    integer PRIMARY KEY,
    date        date NOT NULL UNIQUE,
    year        smallint NOT NULL,
    quarter     smallint NOT NULL,
    month       smallint NOT NULL,
    day         smallint NOT NULL,
    iso_weekday smallint NOT NULL,
    is_weekend  boolean NOT NULL
);

-- Versioned dimension: facts point to the attributes recorded with the transaction.
CREATE TABLE dw.dim_customer (
    customer_key  integer PRIMARY KEY,
    customer_id   integer NOT NULL,
    card_last4    text NOT NULL,
    gender        text NOT NULL,
    birth_date    date NOT NULL,
    job           text NOT NULL,
    city          text NOT NULL,
    state         text NOT NULL,
    zip           text NOT NULL,
    first_seen_at timestamp,
    last_seen_at  timestamp,
    is_current    boolean NOT NULL DEFAULT false
);
CREATE UNIQUE INDEX dim_customer_current ON dw.dim_customer (customer_id) WHERE is_current;
CREATE INDEX dim_customer_id ON dw.dim_customer (customer_id);

CREATE TABLE dw.dim_merchant (
    merchant_key integer PRIMARY KEY,
    name         text NOT NULL,
    category     text NOT NULL
);

CREATE TABLE dw.fact_transaction (
    trans_num    text PRIMARY KEY,
    date_key     integer NOT NULL REFERENCES dw.dim_date,
    customer_key integer NOT NULL REFERENCES dw.dim_customer,
    merchant_key integer NOT NULL REFERENCES dw.dim_merchant,
    occurred_at  timestamp NOT NULL,
    hour         smallint NOT NULL,
    amount       numeric(10, 2) NOT NULL,
    customer_age smallint NOT NULL,
    distance_km  numeric(8, 2) NOT NULL,
    is_fraud     boolean NOT NULL
);
CREATE INDEX fact_date ON dw.fact_transaction (date_key);
CREATE INDEX fact_customer ON dw.fact_transaction (customer_key, occurred_at);
CREATE INDEX fact_merchant ON dw.fact_transaction (merchant_key);

CREATE FUNCTION dw.haversine_km(lat1 numeric, long1 numeric, lat2 numeric, long2 numeric)
RETURNS double precision LANGUAGE sql IMMUTABLE PARALLEL SAFE AS $$
    SELECT 2 * 6371 * asin(least(1, sqrt(
        power(sin(radians((lat2 - lat1)::float8) / 2), 2)
        + cos(radians(lat1::float8)) * cos(radians(lat2::float8))
        * power(sin(radians((long2 - long1)::float8) / 2), 2)
    )))
$$;

CREATE SCHEMA mart;

CREATE VIEW mart.fraud_daily AS
SELECT d.date,
       count(*) AS transactions,
       count(*) FILTER (WHERE f.is_fraud) AS frauds,
       sum(f.amount) AS amount,
       coalesce(sum(f.amount) FILTER (WHERE f.is_fraud), 0) AS fraud_amount,
       round(100.0 * count(*) FILTER (WHERE f.is_fraud) / count(*), 3) AS fraud_rate_pct
FROM dw.fact_transaction f JOIN dw.dim_date d USING (date_key)
GROUP BY d.date;

CREATE VIEW mart.fraud_by_category AS
SELECT m.category,
       count(*) AS transactions,
       count(*) FILTER (WHERE f.is_fraud) AS frauds,
       coalesce(sum(f.amount) FILTER (WHERE f.is_fraud), 0) AS fraud_amount,
       round(100.0 * count(*) FILTER (WHERE f.is_fraud) / count(*), 3) AS fraud_rate_pct
FROM dw.fact_transaction f JOIN dw.dim_merchant m USING (merchant_key)
GROUP BY m.category;

CREATE VIEW mart.fraud_by_hour AS
SELECT f.hour,
       count(*) AS transactions,
       count(*) FILTER (WHERE f.is_fraud) AS frauds,
       round(100.0 * count(*) FILTER (WHERE f.is_fraud) / count(*), 3) AS fraud_rate_pct
FROM dw.fact_transaction f
GROUP BY f.hour;

-- Model features. Windows end before the current row's timestamp, so neither the
-- transaction itself nor later ones leak into its history. Labels are not used.
CREATE VIEW mart.transaction_features AS
SELECT f.trans_num,
       f.occurred_at,
       f.amount,
       f.hour,
       d.iso_weekday,
       m.category,
       f.customer_age,
       f.distance_km,
       count(*) OVER day_before AS transactions_24h,
       coalesce(sum(f.amount) OVER day_before, 0) AS amount_24h,
       f.is_fraud
FROM dw.fact_transaction f
JOIN dw.dim_date d USING (date_key)
JOIN dw.dim_customer c USING (customer_key)
JOIN dw.dim_merchant m USING (merchant_key)
WINDOW day_before AS (
    PARTITION BY c.customer_id ORDER BY f.occurred_at
    RANGE BETWEEN interval '24 hours' PRECEDING AND interval '1 microsecond' PRECEDING
);
