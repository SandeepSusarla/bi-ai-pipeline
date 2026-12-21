-- One review per order. Most orders have one review, 551 have more than one.
-- Rule: keep the review created last; on a tie, the one answered last; then the highest review_id,
-- so the result is the same on every run. review_count says how many there were.
WITH reviews AS (
    SELECT * FROM {{ ref('stg_olist__reviews') }}
)

SELECT
    order_id,
    review_id,
    review_score,
    review_created_at,
    review_answered_at,
    COUNT(*) OVER (PARTITION BY order_id) AS review_count,
    -- Latest load of any review of the order: fct_orders' second watermark.
    MAX(loaded_at) OVER (PARTITION BY order_id) AS loaded_at
FROM reviews
QUALIFY ROW_NUMBER() OVER (
    PARTITION BY order_id ORDER BY review_created_at DESC, review_answered_at DESC NULLS LAST, review_id DESC
) = 1
