-- Every shared view must be secure and have the row access policy, and delivery_key its mask.
-- Returns what is missing. CREATE OR REPLACE VIEW drops policies that are not in the statement,
-- so this guards against a dbt upgrade or an edit that stops attaching them.
WITH attached AS (
    {% for view in ['fct_partner_delivery_monthly', 'fct_partner_deliveries'] %}
        SELECT
            '{{ view }}' AS view_name,
            policy_name,
            ref_column_name
        FROM
            TABLE(
                SHARE.INFORMATION_SCHEMA.POLICY_REFERENCES(
                    ref_entity_name => '{{ ref(view) }}', ref_entity_domain => 'VIEW'
                )
            )
        WHERE policy_status = 'ACTIVE'
        {% if not loop.last %}UNION ALL{% endif %}
    {% endfor %}
),

required AS (
    SELECT
        column1 AS view_name,
        column2 AS policy_name,
        column3 AS ref_column_name
    FROM VALUES
        ('fct_partner_delivery_monthly', 'PARTNER_STATE_POLICY', NULL),
        ('fct_partner_deliveries', 'PARTNER_STATE_POLICY', NULL),
        ('fct_partner_deliveries', 'DELIVERY_KEY_MASK', 'DELIVERY_KEY')
)

SELECT
    required.view_name,
    required.policy_name AS missing
FROM required
LEFT JOIN attached
    ON
        required.view_name = attached.view_name
        AND required.policy_name = attached.policy_name
        AND required.ref_column_name IS NOT DISTINCT FROM attached.ref_column_name
WHERE attached.policy_name IS NULL
UNION ALL
SELECT
    LOWER(table_name) AS view_name,
    'SECURE' AS missing
FROM share.information_schema.views
WHERE table_schema = 'PARTNER' AND is_secure <> 'YES'
