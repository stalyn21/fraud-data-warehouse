-- Moves the validated batch from the temporary staging table into the OLTP schema.
-- If a transaction appears more than once in a file, its last line wins.
CREATE TEMP TABLE batch ON COMMIT DROP AS
SELECT DISTINCT ON (trans_num) * FROM staged ORDER BY trans_num, line_number DESC;
ANALYZE batch;

INSERT INTO oltp.state (code)
SELECT DISTINCT state FROM batch ON CONFLICT DO NOTHING;

INSERT INTO oltp.city (state_id, name)
SELECT DISTINCT s.state_id, b.city FROM batch b JOIN oltp.state s ON s.code = b.state
ON CONFLICT DO NOTHING;

INSERT INTO oltp.job (title)
SELECT DISTINCT job FROM batch ON CONFLICT DO NOTHING;

INSERT INTO oltp.merchant_category (name)
SELECT DISTINCT category FROM batch ON CONFLICT DO NOTHING;

INSERT INTO oltp.merchant (category_id, name)
SELECT DISTINCT c.category_id, b.merchant
FROM batch b JOIN oltp.merchant_category c ON c.name = b.category
ON CONFLICT DO NOTHING;

INSERT INTO oltp.customer (card_token, card_last4)
SELECT DISTINCT card_token, card_last4 FROM batch ON CONFLICT DO NOTHING;

CREATE TEMP TABLE resolved ON COMMIT DROP AS
SELECT b.*, cu.customer_id, j.job_id, ci.city_id, m.merchant_id
FROM batch b
JOIN oltp.customer cu ON cu.card_token = b.card_token
JOIN oltp.job j ON j.title = b.job
JOIN oltp.state s ON s.code = b.state
JOIN oltp.city ci ON ci.state_id = s.state_id AND ci.name = b.city
JOIN oltp.merchant_category mc ON mc.name = b.category
JOIN oltp.merchant m ON m.name = b.merchant AND m.category_id = mc.category_id;
ANALYZE resolved;

INSERT INTO oltp.customer_version
    (customer_id, gender, birth_date, job_id, city_id, zip, lat, long)
SELECT DISTINCT customer_id, gender, birth_date, job_id, city_id, zip, lat, long
FROM resolved ON CONFLICT DO NOTHING;
