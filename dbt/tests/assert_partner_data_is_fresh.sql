-- The contract's freshness SLA: data_as_of is less than 30 hours old. A warning, so that a build
-- by hand on older data still finishes. A pipeline that doesn't run can't run this test either:
-- the partner checks data_as_of, and the runbook says how we do.
{{ config(severity='warn') }}

SELECT MAX(data_as_of) AS data_as_of
FROM {{ ref('fct_partner_delivery_monthly') }}
HAVING MAX(data_as_of) IS NULL OR MAX(data_as_of) < DATEADD(HOUR, -30, CURRENT_TIMESTAMP())
