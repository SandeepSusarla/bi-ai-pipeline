-- Singular test: a SELECT that returns the rows that break a rule. No rows = pass.
-- Every person must have exactly one current address version in dim_customers.
SELECT
    customer_unique_id,
    COUNT_IF(is_current) AS current_versions
FROM {{ ref('dim_customers') }}
GROUP BY customer_unique_id
HAVING COUNT_IF(is_current) <> 1
