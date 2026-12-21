"""QA of the dbt marts against RAW in Snowflake. Run after `make dbt-build`:

    make qa

Each check prints PASS or FAIL; INFO lines report allowed fills (assumed addresses, carried-forward
FX rates) so they stay visible. Exits with code 1 if any check fails, so a scheduler can stop on it.
Connects as TRANSFORMER (like dbt), whatever SNOWFLAKE_ROLE is in .env.
"""

import os
import sys
from dataclasses import dataclass

import snowflake.connector

from ingestion import config


@dataclass
class Check:
    name: str
    # "equal": the query returns (raw, mart) and they must match.
    # "zero":  the query returns (count,) and it must be 0.
    # "info":  the query returns (count, out_of); reported, never fails.
    kind: str
    sql: str


def evaluate(kind: str, row: tuple) -> str:
    """PASS, FAIL or INFO for one check's result row."""
    if kind == "info":
        return "INFO"
    if kind == "equal":
        return "PASS" if row[0] == row[1] else "FAIL"
    if kind == "zero":
        return "PASS" if row[0] == 0 else "FAIL"
    raise ValueError(f"unknown check kind: {kind}")


MARTS = "ANALYTICS.MARTS"

# Every fact key and the dimension column it must exist in.
FACT_KEYS = [
    ("FCT_ORDER_ITEMS", "product_id", "DIM_PRODUCTS", "product_id"),
    ("FCT_ORDER_ITEMS", "seller_id", "DIM_SELLERS", "seller_id"),
    ("FCT_ORDER_ITEMS", "customer_sk", "DIM_CUSTOMERS", "customer_sk"),
    ("FCT_ORDER_ITEMS", "purchase_date", "DIM_DATE", "date_day"),
    ("FCT_ORDERS", "customer_sk", "DIM_CUSTOMERS", "customer_sk"),
    ("FCT_ORDERS", "purchase_date", "DIM_DATE", "date_day"),
    ("FCT_PAYMENTS", "customer_sk", "DIM_CUSTOMERS", "customer_sk"),
    ("FCT_PAYMENTS", "purchase_date", "DIM_DATE", "date_day"),
]

CHECKS = [
    # --- 0. Is the comparison fair? ---
    Check(
        "marts built after the last RAW.SHOP load (else run make dbt-build)",
        "zero",
        """SELECT IFF(
                (SELECT MAX(TO_TIMESTAMP_LTZ(SPLIT_PART(_dlt_load_id, '.', 1)::NUMBER))
                 FROM RAW.SHOP.ORDER_ITEMS)
                <= (SELECT MIN(last_altered) FROM ANALYTICS.INFORMATION_SCHEMA.TABLES
                    WHERE table_schema = 'MARTS' AND table_name LIKE 'FCT!_%' ESCAPE '!'),
                0, 1)""",
    ),
    # --- 1-2. Rows and money: RAW vs facts ---
    Check(
        "order items: RAW rows vs fct_order_items",
        "equal",
        f"""SELECT (SELECT COUNT(*) FROM RAW.SHOP.ORDER_ITEMS),
                   (SELECT COUNT(*) FROM {MARTS}.FCT_ORDER_ITEMS)""",
    ),
    Check(
        "order items: RAW price vs fct_order_items.price_brl",
        "equal",
        f"""SELECT (SELECT SUM(price) FROM RAW.SHOP.ORDER_ITEMS),
                   (SELECT SUM(price_brl) FROM {MARTS}.FCT_ORDER_ITEMS)""",
    ),
    Check(
        "order items: RAW freight vs fct_order_items.freight_value_brl",
        "equal",
        f"""SELECT (SELECT SUM(freight_value) FROM RAW.SHOP.ORDER_ITEMS),
                   (SELECT SUM(freight_value_brl) FROM {MARTS}.FCT_ORDER_ITEMS)""",
    ),
    Check(
        "orders: RAW rows vs fct_orders",
        "equal",
        f"""SELECT (SELECT COUNT(*) FROM RAW.SHOP.ORDERS),
                   (SELECT COUNT(*) FROM {MARTS}.FCT_ORDERS)""",
    ),
    Check(
        "payments: RAW rows vs fct_payments",
        "equal",
        f"""SELECT (SELECT COUNT(*) FROM RAW.SHOP.ORDER_PAYMENTS),
                   (SELECT COUNT(*) FROM {MARTS}.FCT_PAYMENTS)""",
    ),
    Check(
        "payments: RAW payment_value vs fct_payments.payment_value_brl",
        "equal",
        f"""SELECT (SELECT SUM(payment_value) FROM RAW.SHOP.ORDER_PAYMENTS),
                   (SELECT SUM(payment_value_brl) FROM {MARTS}.FCT_PAYMENTS)""",
    ),
    # --- 3. People ---
    Check(
        "people: RAW distinct customer_unique_id vs dim_customers",
        "equal",
        f"""SELECT (SELECT COUNT(DISTINCT customer_unique_id) FROM RAW.SHOP.CUSTOMERS),
                   (SELECT COUNT(DISTINCT customer_unique_id) FROM {MARTS}.DIM_CUSTOMERS)""",
    ),
    Check(
        "people without exactly one current dim_customers row",
        "zero",
        f"""SELECT COUNT(*) FROM (
                SELECT customer_unique_id FROM {MARTS}.DIM_CUSTOMERS
                GROUP BY 1 HAVING COUNT_IF(is_current) <> 1)""",
    ),
    # --- 4. Missing keys: NULL, or not found in the dimension ---
    *[
        Check(
            f"{fact.lower()}.{fk}: NULL or not in {dim.lower()}",
            "zero",
            f"""SELECT COUNT_IF(f.{fk} IS NULL OR d.{pk} IS NULL)
                FROM {MARTS}.{fact} AS f LEFT JOIN {MARTS}.{dim} AS d ON f.{fk} = d.{pk}""",
        )
        for fact, fk, dim, pk in FACT_KEYS
    ],
    # --- 5. Allowed fills, kept visible ---
    Check(
        "orders with an assumed customer address (is_customer_address_inferred)",
        "info",
        f"""SELECT COUNT_IF(is_customer_address_inferred), COUNT(*) FROM {MARTS}.FCT_ORDERS""",
    ),
    Check(
        "order items priced with a carried-forward FX rate (weekend or holiday)",
        "info",
        f"""SELECT COUNT_IF(is_fx_rate_carried_forward), COUNT(*) FROM {MARTS}.FCT_ORDER_ITEMS""",
    ),
    Check(
        "orders whose address differs from their own customer_id row (A->B->A, or a later move)",
        "info",
        f"""SELECT COUNT(*), (SELECT COUNT(*) FROM {MARTS}.FCT_ORDERS)
            FROM {MARTS}.FCT_ORDERS AS f
            INNER JOIN RAW.SHOP.CUSTOMERS AS c ON f.customer_id = c.customer_id
            INNER JOIN {MARTS}.DIM_CUSTOMERS AS d ON f.customer_sk = d.customer_sk
            WHERE (c.customer_zip_code_prefix, c.customer_city, c.customer_state)
                  <> (d.customer_zip_code_prefix, d.customer_city, d.customer_state)""",
    ),
    Check(
        "people with more than one snapshot version (address changes recorded)",
        "info",
        f"""SELECT COUNT(*), (SELECT COUNT(DISTINCT customer_unique_id) FROM {MARTS}.DIM_CUSTOMERS)
            FROM (SELECT customer_unique_id FROM ANALYTICS.SNAPSHOTS.SNAP_CUSTOMERS
                  GROUP BY 1 HAVING COUNT(*) > 1)""",
    ),
]


def main() -> int:
    params = config.snowflake_params()
    params["role"] = os.getenv("DBT_SNOWFLAKE_ROLE", "TRANSFORMER")
    failures = 0
    with snowflake.connector.connect(**params) as conn:
        cur = conn.cursor()
        for check in CHECKS:
            row = cur.execute(check.sql).fetchone()
            result = evaluate(check.kind, row)
            failures += result == "FAIL"
            if check.kind == "equal":
                values = f"raw={row[0]}  mart={row[1]}"
            elif check.kind == "info":
                values = f"{row[0]} of {row[1]}"
            else:
                values = f"{row[0]}"
            print(f"{result:<5} {check.name:<86} {values}")
    print(f"\n{failures} failed, {len(CHECKS)} checks")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
