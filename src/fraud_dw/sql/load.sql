-- Loads changed OLTP rows (temporary table "changed") into the star schema.
INSERT INTO dw.dim_date
SELECT to_char(d, 'YYYYMMDD')::integer, d, extract(year FROM d), extract(quarter FROM d),
       extract(month FROM d), extract(day FROM d), extract(isodow FROM d),
       extract(isodow FROM d) >= 6
FROM (SELECT DISTINCT occurred_at::date AS d FROM changed) dates
ON CONFLICT DO NOTHING;

INSERT INTO dw.dim_merchant
SELECT m.merchant_id, m.name, c.name
FROM oltp.merchant m JOIN oltp.merchant_category c USING (category_id)
WHERE m.merchant_id IN (SELECT merchant_id FROM changed)
ON CONFLICT DO NOTHING;

INSERT INTO dw.dim_customer
    (customer_key, customer_id, card_last4, gender, birth_date, job, city, state, zip)
SELECT v.customer_version_id, v.customer_id, cu.card_last4, v.gender, v.birth_date,
       j.title, ci.name, s.code, v.zip
FROM oltp.customer_version v
JOIN oltp.customer cu USING (customer_id)
JOIN oltp.job j USING (job_id)
JOIN oltp.city ci USING (city_id)
JOIN oltp.state s USING (state_id)
WHERE v.customer_version_id IN (SELECT customer_version_id FROM changed)
ON CONFLICT DO NOTHING;

-- Customers whose history changes, including the previous owner of a corrected row.
CREATE TEMP TABLE touched ON COMMIT DROP AS
SELECT d.customer_id
FROM changed c JOIN dw.dim_customer d ON d.customer_key = c.customer_version_id
UNION
SELECT d.customer_id
FROM changed c
JOIN dw.fact_transaction f USING (trans_num)
JOIN dw.dim_customer d USING (customer_key);

INSERT INTO dw.fact_transaction AS f
    (trans_num, date_key, customer_key, merchant_key, occurred_at, hour, amount,
     customer_age, distance_km, is_fraud)
SELECT c.trans_num, to_char(c.occurred_at, 'YYYYMMDD')::integer, c.customer_version_id,
       c.merchant_id, c.occurred_at, extract(hour FROM c.occurred_at), c.amount,
       extract(year FROM age(c.occurred_at, v.birth_date)),
       dw.haversine_km(v.lat, v.long, c.merchant_lat, c.merchant_long), c.is_fraud
FROM changed c JOIN oltp.customer_version v USING (customer_version_id)
ON CONFLICT (trans_num) DO UPDATE SET
    date_key = excluded.date_key,
    customer_key = excluded.customer_key,
    merchant_key = excluded.merchant_key,
    occurred_at = excluded.occurred_at,
    hour = excluded.hour,
    amount = excluded.amount,
    customer_age = excluded.customer_age,
    distance_km = excluded.distance_km,
    is_fraud = excluded.is_fraud;

-- Two steps keep the "one current version per customer" unique index satisfied.
UPDATE dw.dim_customer SET is_current = false
WHERE is_current AND customer_id IN (SELECT customer_id FROM touched);

WITH seen AS (
    SELECT d.customer_key, d.customer_id,
           min(f.occurred_at) AS first_seen, max(f.occurred_at) AS last_seen
    FROM dw.dim_customer d
    LEFT JOIN dw.fact_transaction f USING (customer_key)
    WHERE d.customer_id IN (SELECT customer_id FROM touched)
    GROUP BY d.customer_key, d.customer_id
), ranked AS (
    SELECT *, row_number() OVER (
        PARTITION BY customer_id ORDER BY last_seen DESC NULLS LAST, customer_key DESC
    ) AS position
    FROM seen
)
UPDATE dw.dim_customer d
SET first_seen_at = r.first_seen,
    last_seen_at = r.last_seen,
    is_current = r.position = 1 AND r.last_seen IS NOT NULL
FROM ranked r WHERE r.customer_key = d.customer_key;
