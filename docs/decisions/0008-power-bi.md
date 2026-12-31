# 0008: Power BI imports the marts into a star schema, signed in with a key pair

- **Status:** accepted
- **Date:** 2026-12-26

## Context
The sales report reads `ANALYTICS.MARTS`. The Snowflake trial ends around 2027-01-16, and the report must still open after that.
The repository is public. The marts hold two order-level grains, an SCD2 customer dimension and no general load timestamp.

## Decision
- **Import, not DirectQuery.** The data is stored with the report, so it outlives the trial.
- **Sign-in with a key pair** as `POWERBI_SVC`, a service user with only REPORTER (script 14). REPORTER's grants are unchanged.
- **Star schema** with single-direction relationships and no fact-to-fact relationship. Seller measures use `TREATAS`.
- **Two customer tables:** `dim_customers` on `customer_sk` (address at order time) and `dim_customers_current` on
  `customer_unique_id` (address today).
- **Revenue is item price without freight, excluding canceled and unavailable orders.** Delivery measures use delivered orders only.
- **`fct_payments` is not imported.** No measure or page uses it, and its totals include freight and canceled orders.
- **Three freshness dates:** data through, marts built (`INFORMATION_SCHEMA.TABLES`) and report refreshed.
- **`.pbip` in Git,** copied from Windows with `make pbi-sync`, which leaves out the data and hides the account address.

## Alternatives considered
- **DirectQuery:** always current, but it stops with the trial and starts the warehouse on every click.
- **User name and password:** Microsoft marks it as due for deprecation in the connector, and it is a weaker secret.
- **Microsoft Entra ID:** needs an integration in Snowflake and a Microsoft work account.
- **Two-way relationships for the seller page:** less DAX, but filters then travel paths that are hard to predict.
- **One customer table with an inactive relationship:** needs `USERELATIONSHIP`, and `customer_unique_id` isn't unique there.
- **Only a `.pbix` in Git:** contains the data, but is one binary file with no readable changes.
- **Saving the project straight into WSL:** network paths and Windows' 260-character limit make that fragile.

## Consequences
- The project in Git has no data. A `.pbix` with data must be saved before the trial ends.
- `INFORMATION_SCHEMA` shows when a table last changed, which is normally the last dbt run.
- Orders, average order value and delivery measures don't react to product or seller filters (see [metrics](../metrics.md)).
- Edit the report in `C:\pbi`, never in `powerbi/`: the next sync overwrites it.
