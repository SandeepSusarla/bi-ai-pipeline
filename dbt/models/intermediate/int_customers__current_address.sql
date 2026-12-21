-- One row per person: their current address, and since when it has been current.
-- This is the input of snapshots/snap_customers.yml (SCD Type 2).
--
-- Why address_valid_from is MIN(updated_at) over the rows with the current address:
--   * a move rewrites every customer_id row of the person with updated_at = time of the move;
--   * a new order adds a customer_id row (later updated_at) at the address they already have.
-- So the minimum changes only when the address does. Using MAX(updated_at) would make every new
-- order look like a change and create a version with no new attribute.
WITH customers AS (
    SELECT * FROM {{ ref('stg_shop__customers') }}
),

current_row AS (
    -- The most recently updated customer_id row holds the current address.
    SELECT
        customer_unique_id,
        customer_zip_code_prefix,
        customer_city,
        customer_state
    FROM customers
    QUALIFY ROW_NUMBER() OVER (
        PARTITION BY customer_unique_id ORDER BY updated_at DESC, created_at DESC, customer_id DESC
    ) = 1
)

SELECT
    cur.customer_unique_id,
    cur.customer_zip_code_prefix,
    cur.customer_city,
    cur.customer_state,
    MIN(c.updated_at) AS address_valid_from
FROM current_row AS cur
INNER JOIN customers AS c
    ON
        cur.customer_unique_id = c.customer_unique_id
        AND cur.customer_zip_code_prefix = c.customer_zip_code_prefix
        AND cur.customer_city = c.customer_city
        AND cur.customer_state = c.customer_state
GROUP BY ALL
