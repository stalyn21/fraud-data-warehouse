CREATE TABLE ops.file_load (
    file_load_id   bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    file_name      text NOT NULL,
    sha256         text NOT NULL UNIQUE,
    rows_read      integer NOT NULL,
    rows_rejected  integer NOT NULL,
    rows_duplicate integer NOT NULL,
    rows_changed   integer NOT NULL,
    loaded_at      timestamptz NOT NULL DEFAULT now()
);

-- Keeps the line and the reason only: raw rows contain personal data.
CREATE TABLE ops.rejected_row (
    file_load_id bigint NOT NULL REFERENCES ops.file_load,
    line_number  integer NOT NULL,
    reason       text NOT NULL,
    PRIMARY KEY (file_load_id, line_number)
);

CREATE TABLE ops.watermark (
    name  text PRIMARY KEY,
    value bigint NOT NULL
);

CREATE TABLE ops.quality_result (
    quality_result_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    checked_at  timestamptz NOT NULL DEFAULT now(),
    check_name  text NOT NULL,
    severity    text NOT NULL CHECK (severity IN ('error', 'warning')),
    violations  bigint NOT NULL
);

CREATE SCHEMA oltp;
CREATE SEQUENCE oltp.change_seq AS bigint;

CREATE TABLE oltp.state (
    state_id smallint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    code     text NOT NULL UNIQUE
);

CREATE TABLE oltp.city (
    city_id  integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    state_id smallint NOT NULL REFERENCES oltp.state,
    name     text NOT NULL,
    UNIQUE (state_id, name)
);

CREATE TABLE oltp.job (
    job_id integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    title  text NOT NULL UNIQUE
);

CREATE TABLE oltp.merchant_category (
    category_id smallint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name        text NOT NULL UNIQUE
);

-- A merchant name can appear under more than one category.
CREATE TABLE oltp.merchant (
    merchant_id integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    category_id smallint NOT NULL REFERENCES oltp.merchant_category,
    name        text NOT NULL,
    UNIQUE (name, category_id)
);

CREATE TABLE oltp.customer (
    customer_id integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    card_token  text NOT NULL UNIQUE,
    card_last4  text NOT NULL
);

-- One row per distinct set of attributes observed for a customer.
CREATE TABLE oltp.customer_version (
    customer_version_id integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    customer_id integer NOT NULL REFERENCES oltp.customer,
    gender      text NOT NULL,
    birth_date  date NOT NULL,
    job_id      integer NOT NULL REFERENCES oltp.job,
    city_id     integer NOT NULL REFERENCES oltp.city,
    zip         text NOT NULL,
    lat         numeric(9, 6) NOT NULL,
    long        numeric(9, 6) NOT NULL,
    UNIQUE (customer_id, gender, birth_date, job_id, city_id, zip, lat, long)
);

-- Merchant coordinates belong here: they differ between transactions.
CREATE TABLE oltp.transaction (
    trans_num           text PRIMARY KEY,
    customer_version_id integer NOT NULL REFERENCES oltp.customer_version,
    merchant_id         integer NOT NULL REFERENCES oltp.merchant,
    occurred_at         timestamp NOT NULL,
    amount              numeric(10, 2) NOT NULL CHECK (amount > 0),
    merchant_lat        numeric(9, 6) NOT NULL,
    merchant_long       numeric(9, 6) NOT NULL,
    is_fraud            boolean NOT NULL,
    change_seq          bigint NOT NULL DEFAULT nextval('oltp.change_seq')
);
CREATE UNIQUE INDEX transaction_change_seq ON oltp.transaction (change_seq);
