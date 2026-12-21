-- customer_id -> customer_unique_id. Olist issues a new customer_id for every order, so a person
-- with three orders has three customer_ids and one customer_unique_id. Facts use this map to
-- reach the person-level dim_customers.
SELECT
    customer_id,
    customer_unique_id
FROM {{ ref('stg_shop__customers') }}
