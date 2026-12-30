"""The SQL guard: what may run, what is refused, and what is added."""

import json
import re

import pytest

from apps.ask_data import guard as guard_module
from apps.ask_data.guard import GuardedQuery, Refused, check_runnable, guard
from apps.ask_data.warehouse import Warehouse

ORDERS, ITEMS, CUSTOMERS, SELLERS = (
    f"ANALYTICS.MARTS.{t}"
    for t in ("FCT_ORDERS", "FCT_ORDER_ITEMS", "DIM_CUSTOMERS", "DIM_SELLERS")
)
COLUMNS = {
    "FCT_ORDERS": "ORDER_ID CUSTOMER_UNIQUE_ID CUSTOMER_SK ORDER_STATUS PURCHASE_DATE REVIEW_ID "
    "DAYS_TO_DELIVER IS_DELIVERED_LATE ORDER_TOTAL_USD REVIEW_SCORE",
    "FCT_ORDER_ITEMS": "ORDER_ID PRODUCT_ID SELLER_ID ORDER_STATUS PURCHASE_DATE PRICE_USD",
    "FCT_PAYMENTS": "ORDER_ID PAYMENT_TYPE PAYMENT_VALUE_BRL",
    "DIM_CUSTOMERS": "CUSTOMER_SK CUSTOMER_UNIQUE_ID CUSTOMER_CITY CUSTOMER_STATE "
    "CUSTOMER_ZIP_CODE_PREFIX",
    "DIM_PRODUCTS": "PRODUCT_ID PRODUCT_CATEGORY",
    "DIM_SELLERS": "SELLER_ID SELLER_CITY SELLER_STATE",
    "DIM_DATE": "DATE_DAY IS_WEEKEND",
}
SCHEMA = {t: {c: "VARCHAR" for c in names.split()} for t, names in COLUMNS.items()}


def flat(sql):
    return re.sub(r"\s+", " ", guard(sql, SCHEMA).sql)


@pytest.mark.parametrize(
    ("sql", "reason"),
    [
        (f"DELETE FROM {ORDERS}", "not DELETE"),
        (f"DROP TABLE {ORDERS}", "not DROP"),
        (f"UPDATE {ORDERS} SET ORDER_STATUS = 'x'", "not UPDATE"),
        (f"INSERT INTO {ORDERS} SELECT 1", "not INSERT"),
        (f"CREATE TABLE T AS SELECT COUNT(*) AS N FROM {ORDERS}", "not CREATE"),
        ("GRANT ROLE SYSADMIN TO ROLE REPORTER", "Only a single SELECT"),
        ("ALTER SESSION SET QUERY_TAG = 'x'", "Only a single SELECT"),
        ("SHOW TABLES", "Only a single SELECT"),
        (f"SELECT COUNT(*) AS N FROM {ORDERS}; DROP TABLE {ORDERS}", "Exactly one statement"),
        (f"SELECT COUNT(*) AS N FROM {ORDERS} UNION SELECT 1", "not UNION"),
        ("SELECT COUNT(*) AS N FROM RAW.SHOP.ORDERS", "RAW.SHOP.ORDERS is not allowed"),
        ("SELECT COUNT(*) AS N FROM SHARE.PARTNER.FCT_PARTNER_DELIVERIES", "SHARE.PARTNER"),
        ("SELECT COUNT(*) AS N FROM ANALYTICS.STAGING.STG_SHOP__ORDERS", "STAGING"),
        ("SELECT COUNT(*) AS N FROM FCT_ORDERS", "full name"),
        ("SELECT COUNT(*) AS N FROM TABLE(RESULT_SCAN('x'))", "not"),
        ("SELECT COUNT(*) AS N FROM @RAW.OLIST_FILES.S3_RAW_STAGE", "not"),
        ("SELECT 5 AS N", "reads no mart"),
        (f"SELECT SYSTEM$TYPEOF(COUNT(*)) AS X FROM {ORDERS}", "SYSTEM$TYPEOF"),
        (f"SELECT GET_DDL('table', 'x') AS X FROM {ORDERS}", "GET_DDL"),
        (f"SELECT NO_SUCH_COLUMN FROM {ORDERS}", "doesn't fit the tables"),
        ("this is not SQL (", "can't be parsed"),
    ],
)
def test_unsafe_sql_is_refused(sql, reason):
    with pytest.raises(Refused, match=re.escape(reason)):
        guard(sql, SCHEMA)


@pytest.mark.parametrize(
    "sql",
    [
        f"SELECT * FROM {ORDERS}",
        f"SELECT ORDER_ID, ORDER_TOTAL_USD FROM {ORDERS}",
        f"SELECT ORDER_TOTAL_USD FROM {ORDERS} LIMIT 5",
        f"SELECT MAX(CUSTOMER_UNIQUE_ID) AS X FROM {ORDERS}",
        f"SELECT CUSTOMER_UNIQUE_ID AS HIDDEN, COUNT(*) AS N FROM {ORDERS} GROUP BY 1",
        f"WITH A AS (SELECT CUSTOMER_UNIQUE_ID AS H, COUNT(*) AS N FROM {ORDERS} GROUP BY 1) "
        "SELECT UPPER(H) AS X, N FROM A",
        f"SELECT COUNT(*) AS N FROM {ORDERS} WHERE CUSTOMER_UNIQUE_ID = 'abc'",
        f"SELECT COUNT(*) AS N FROM {ORDERS} WHERE CUSTOMER_UNIQUE_ID IN ('abc', 'def')",
        f"SELECT SELLER_ID FROM {SELLERS}",
        f"SELECT CUSTOMER_CITY FROM {CUSTOMERS}",
        f"SELECT CUSTOMER_ZIP_CODE_PREFIX, COUNT(*) AS N FROM {CUSTOMERS} GROUP BY 1",
        f"SELECT COUNT(REVIEW_ID) AS N FROM {ORDERS}",
        # Small groups hidden inside an aggregate, directly or with a flag made earlier.
        f"SELECT COUNT_IF(C.CUSTOMER_CITY = 'x') AS N FROM {ORDERS} O "
        f"JOIN {CUSTOMERS} C ON O.CUSTOMER_SK = C.CUSTOMER_SK",
        f"WITH D AS (SELECT O.ORDER_ID, IFF(C.CUSTOMER_CITY = 'x', 1, 0) AS F FROM {ORDERS} O "
        f"JOIN {CUSTOMERS} C ON O.CUSTOMER_SK = C.CUSTOMER_SK) SELECT SUM(F) AS N FROM D",
        f"SELECT ORDER_TOTAL_USD, SUM(1) OVER () AS X FROM {ORDERS}",
    ],
)
def test_single_people_orders_and_ids_are_refused(sql):
    with pytest.raises(Refused):
        guard(sql, SCHEMA)


def test_a_limit_is_added_lowered_or_kept():
    sql = f"SELECT ORDER_STATUS, COUNT(*) AS N FROM {ORDERS} GROUP BY 1"
    assert flat(sql).endswith("LIMIT 200")
    assert flat(sql + " LIMIT 100000").endswith("LIMIT 200")
    assert flat(sql + " LIMIT 5").endswith("LIMIT 5")


def test_every_group_needs_ten_orders():
    sql = flat(
        f"SELECT C.CUSTOMER_STATE, AVG(O.DAYS_TO_DELIVER) AS D FROM {ORDERS} O "
        f"JOIN {CUSTOMERS} C ON O.CUSTOMER_SK = C.CUSTOMER_SK GROUP BY 1"
    )
    assert "HAVING COUNT(DISTINCT O.ORDER_ID) >= 10" in sql


def test_the_minimum_is_added_to_a_having_that_is_there():
    sql = flat(
        f"SELECT ORDER_STATUS, COUNT(*) AS N FROM {ORDERS} GROUP BY 1 "
        "HAVING COUNT(*) > 3 OR COUNT(*) < 2"
    )
    assert "( COUNT(*) > 3 OR COUNT(*) < 2 ) AND COUNT(DISTINCT FCT_ORDERS.ORDER_ID) >= 10" in sql


def test_a_step_per_person_keeps_everyone_until_the_total():
    """Otherwise the repeat-customer rate would silently ignore people with few orders."""
    sql = flat(
        f"WITH P AS (SELECT CUSTOMER_UNIQUE_ID, COUNT(*) AS N FROM {ORDERS} GROUP BY 1), "
        "R AS (SELECT CUSTOMER_UNIQUE_ID, N FROM P WHERE N >= 2) SELECT COUNT(*) AS X FROM R"
    )
    assert sql.count(">= 10") == 1
    assert sql.endswith("HAVING SUM(R.N_ORDERS__) >= 10 LIMIT 200")


def test_top_sellers_show_only_sellers_with_enough_orders():
    sql = flat(
        f"WITH T AS (SELECT I.SELLER_ID, S.SELLER_CITY, SUM(I.PRICE_USD) AS R FROM {ITEMS} I "
        f"JOIN {SELLERS} S ON I.SELLER_ID = S.SELLER_ID GROUP BY 1, 2) "
        "SELECT ROW_NUMBER() OVER (ORDER BY R DESC) AS RANK_NO, SELLER_CITY, R FROM T LIMIT 10"
    )
    assert "WHERE T.N_ORDERS__ >= 10" in sql


def test_counts_per_seller_are_not_added_up():
    """One order can have two sellers. Adding would count it twice, so the largest is used."""
    sql = flat(
        f"WITH T AS (SELECT SELLER_ID, SUM(PRICE_USD) AS R FROM {ITEMS} GROUP BY 1) "
        "SELECT AVG(R) AS X FROM T"
    )
    assert "HAVING MAX(T.N_ORDERS__) >= 10" in sql


def test_the_last_check_refuses_sql_without_a_limit():
    with pytest.raises(Refused, match="LIMIT"):
        check_runnable(f"SELECT COUNT(*) AS N FROM {ORDERS}")
    with pytest.raises(Refused, match="LIMIT"):
        check_runnable(f"SELECT COUNT(*) AS N FROM {ORDERS} LIMIT 5000")


def test_the_warehouse_takes_only_guarded_queries():
    with pytest.raises(TypeError):
        Warehouse().run(f"SELECT COUNT(*) AS N FROM {ORDERS} LIMIT 1")
    forged = GuardedQuery("DELETE FROM X", (), (), False)
    with pytest.raises(Refused):
        Warehouse().run(forged)


def test_the_test_columns_exist_in_the_marts(manifest_path):
    """Keeps this file honest when a mart changes."""
    nodes = json.loads(manifest_path.read_text())["nodes"].values()
    real = {n["name"].upper(): {c.upper() for c in n["columns"]} for n in nodes}
    for table, names in COLUMNS.items():
        assert set(names.split()) <= real[table], table
    known = set().union(*real.values())
    named = guard_module.ID_COLUMNS | guard_module.BLOCKED_COLUMNS | guard_module.OUTCOME_COLUMNS
    assert named | guard_module.ORDER_COLUMNS <= known
