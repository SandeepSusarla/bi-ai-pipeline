-- One row per (review_id, order_id): the same review_id can be attached to several orders.
SELECT
    review_id,
    order_id,
    review_score::INTEGER AS review_score,
    review_comment_title,
    review_comment_message,
    review_creation_date::TIMESTAMP_NTZ AS review_created_at,
    review_answer_timestamp::TIMESTAMP_NTZ AS review_answered_at,
    _source_file AS source_file,
    _loaded_at AS loaded_at
FROM {{ source('olist_files', 'reviews') }}
QUALIFY ROW_NUMBER() OVER (
    PARTITION BY review_id, order_id ORDER BY _loaded_at DESC, _source_file DESC, _source_row DESC
) = 1
