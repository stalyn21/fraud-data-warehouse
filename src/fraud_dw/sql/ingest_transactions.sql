-- Unchanged rows keep their change_seq, so they are not reprocessed downstream.
INSERT INTO oltp.transaction AS t
    (trans_num, customer_version_id, merchant_id, occurred_at, amount,
     merchant_lat, merchant_long, is_fraud)
SELECT r.trans_num, v.customer_version_id, r.merchant_id, r.occurred_at, r.amount,
       r.merchant_lat, r.merchant_long, r.is_fraud
FROM resolved r
JOIN oltp.customer_version v
  ON (v.customer_id, v.gender, v.birth_date, v.job_id, v.city_id, v.zip, v.lat, v.long)
   = (r.customer_id, r.gender, r.birth_date, r.job_id, r.city_id, r.zip, r.lat, r.long)
ON CONFLICT (trans_num) DO UPDATE SET
    customer_version_id = excluded.customer_version_id,
    merchant_id = excluded.merchant_id,
    occurred_at = excluded.occurred_at,
    amount = excluded.amount,
    merchant_lat = excluded.merchant_lat,
    merchant_long = excluded.merchant_long,
    is_fraud = excluded.is_fraud,
    change_seq = nextval('oltp.change_seq')
WHERE (t.customer_version_id, t.merchant_id, t.occurred_at, t.amount,
       t.merchant_lat, t.merchant_long, t.is_fraud)
   IS DISTINCT FROM
      (excluded.customer_version_id, excluded.merchant_id, excluded.occurred_at, excluded.amount,
       excluded.merchant_lat, excluded.merchant_long, excluded.is_fraud)
