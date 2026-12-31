"""The SQL guard: decides in code, not in a prompt, whether a query may run.

guard(sql) parses the SQL into a tree (sqlglot), refuses anything that isn't one plain SELECT on the
marts, and returns the SQL that will really run, with two additions:

* a LIMIT, always;
* a minimum of 10 orders for every group (HAVING COUNT(DISTINCT order_id) >= 10), so Snowflake
  itself leaves small groups out and no agent has to remember the rule.

How the minimum works. Each SELECT (a "scope") is one of three kinds:
* detail  - rows about single orders or people. Allowed inside a CTE, never as the final result.
* units   - one row per person, order, seller or product, with its order count (N_ORDERS__). For
            "customers with 2 or more orders". In a final result, small units are left out.
* safe    - totals of groups of 10 or more orders, or public reference data (products, dates).
Only a safe scope may be the final result.
"""

from dataclasses import dataclass

from sqlglot import exp, parse
from sqlglot.errors import SqlglotError
from sqlglot.optimizer.qualify import qualify
from sqlglot.optimizer.scope import Scope, traverse_scope

from apps.ask_data.settings import MAX_ROWS, MIN_ORDERS

CATALOG, SCHEMA = "ANALYTICS", "MARTS"
FACTS = {"FCT_ORDERS", "FCT_ORDER_ITEMS", "FCT_PAYMENTS"}
PEOPLE = {"DIM_CUSTOMERS"}
REFERENCE = {"DIM_PRODUCTS", "DIM_SELLERS", "DIM_DATE"}
ALLOWED_TABLES = FACTS | PEOPLE | REFERENCE

# Usable to join, group and count, but never shown, not even shortened or through MAX().
ID_COLUMNS = {
    "ORDER_ID",
    "CUSTOMER_ID",
    "CUSTOMER_UNIQUE_ID",
    "CUSTOMER_SK",
    "SELLER_ID",
    "PRODUCT_ID",
}
# Not usable at all: they narrow a person down to a street, or are free identifiers.
BLOCKED_COLUMNS = {
    "REVIEW_ID",
    "CUSTOMER_ZIP_CODE_PREFIX",
    "CUSTOMER_LATITUDE",
    "CUSTOMER_LONGITUDE",
}
# Columns of fct_order_items and fct_payments with one value per order. Order counts per value of
# these can be added up. A seller or category can share an order, so adding would count it twice.
ORDER_COLUMNS = {
    *("ORDER_ID", "CUSTOMER_ID", "CUSTOMER_UNIQUE_ID", "CUSTOMER_SK", "ORDER_STATUS"),
    *("PURCHASED_AT", "PURCHASE_DATE", "BRL_TO_USD_RATE"),
    *("IS_FX_RATE_CARRIED_FORWARD", "IS_CUSTOMER_ADDRESS_INFERRED"),
}

# A condition inside an aggregate, such as COUNT_IF(...), makes a group the minimum can't see. So it
# may test only how an order turned out, never where, when, who or what (use GROUP BY for those).
OUTCOME_COLUMNS = {
    "ORDER_STATUS",
    "IS_DELIVERED_LATE",
    "DAYS_TO_DELIVER",
    "DELIVERED_TO_CUSTOMER_AT",
    "REVIEW_SCORE",
    "IS_FX_RATE_CARRIED_FORWARD",
    "IS_CUSTOMER_ADDRESS_INFERRED",
    "PAYMENT_TYPE",
    "PAYMENT_INSTALLMENTS",
}

N_ORDERS = "N_ORDERS__"

# Everything not listed is refused: SYSTEM$ functions, GET_DDL, AI functions, LISTAGG, ANY_VALUE...
ALLOWED_FUNCTIONS = {
    *("SUM", "AVG", "COUNT", "COUNT_IF", "MIN", "MAX", "MEDIAN", "STDDEV", "STDDEV_SAMP"),
    *("PERCENTILE_CONT", "APPROX_DISTINCT", "CORR"),
    *("ROUND", "CEIL", "FLOOR", "ABS", "COALESCE", "NULLIF", "IF", "CASE", "CAST", "TRY_CAST"),
    *("AND", "OR", "XOR", "GREATEST", "LEAST", "DIV0", "DIV0NULL", "ZEROIFNULL", "SAFE_DIVIDE"),
    *("DATE_TRUNC", "TIMESTAMP_TRUNC", "DATEDIFF", "DATE_DIFF", "TIMESTAMP_DIFF", "DATEADD"),
    *("DATE_ADD", "DATE_SUB", "EXTRACT", "YEAR", "MONTH", "QUARTER", "WEEK", "DAY", "DAYOFWEEK"),
    *("DAYOFWEEKISO", "DAY_OF_WEEK", "DAY_OF_MONTH", "DAYOFWEEK_ISO", "LAST_DAY", "MONTHNAME"),
    *("DAYNAME", "TO_CHAR", "TO_DATE", "TS_OR_DS_TO_DATE", "DATE", "DATE_FROM_PARTS"),
    *("UPPER", "LOWER", "INITCAP", "TRIM", "CONCAT", "REPLACE"),
    *("ROW_NUMBER", "RANK", "DENSE_RANK", "LAG", "LEAD", "NTILE", "RATIO_TO_REPORT"),
    *("FIRST_VALUE", "LAST_VALUE"),
}

FORBIDDEN_NODES = (
    exp.DML,
    exp.DDL,
    exp.Command,
    exp.Into,
    exp.Lock,
    exp.SetOperation,
    exp.Lateral,
    exp.Unnest,
    exp.Values,
    exp.Placeholder,
    exp.Parameter,
    exp.SessionParameter,
    exp.TableSample,
    exp.Pivot,
    exp.Qualify,
    exp.MatchRecognize,
)


class Refused(Exception):
    """The query may not run. The message is written for the user and for the writer agent."""


@dataclass(frozen=True)
class GuardedQuery:
    """SQL that passed the guard. Only guard() should create one."""

    sql: str
    tables: tuple[str, ...]
    columns: tuple[str, ...]
    is_grouped: bool


def guard(sql: str, schema: dict[str, dict[str, str]]) -> GuardedQuery:
    """Check the SQL and return the version to run. schema = {table: {column: type}}."""
    tree = _one_select(sql)
    _check_nodes(tree)
    tables = _check_tables(tree)
    tree = _qualify(tree, schema)
    columns = _check_columns(tree)
    is_grouped = _enforce_minimum(tree, schema)
    _limit(tree)
    text = tree.sql(dialect="snowflake", pretty=True)
    check_runnable(text)
    return GuardedQuery(text, tuple(sorted(tables)), tuple(sorted(columns)), is_grouped)


def check_runnable(sql: str) -> None:
    """The last look before Snowflake, on the final text: one SELECT, marts only, with a LIMIT."""
    tree = _one_select(sql)
    _check_nodes(tree)
    _check_tables(tree)
    limit = tree.args.get("limit")
    if not limit or not _is_int(limit.expression) or int(limit.expression.name) > MAX_ROWS:
        raise Refused(f"The query has no LIMIT of {MAX_ROWS} or less.")


def _one_select(sql: str) -> exp.Select:
    try:
        statements = [s for s in parse(sql, dialect="snowflake") if s is not None]
    except SqlglotError as error:
        raise Refused(f"The SQL can't be parsed: {str(error).splitlines()[0]}") from error
    if len(statements) != 1:
        raise Refused(f"Exactly one statement is allowed, got {len(statements)}.")
    if not isinstance(statements[0], exp.Select):
        kind = type(statements[0]).__name__.upper()
        raise Refused(f"Only a single SELECT is allowed, not {kind}.")
    return statements[0]


def _check_nodes(tree: exp.Expression) -> None:
    for node in tree.walk():
        if isinstance(node, FORBIDDEN_NODES):
            raise Refused(f"{type(node).__name__.upper()} is not allowed.")
        if isinstance(node, exp.With) and node.recursive:
            raise Refused("Recursive CTEs are not allowed.")
        if isinstance(node, exp.Star) and not isinstance(node.parent, exp.Count):
            raise Refused("SELECT * is not allowed. Name the columns.")
        if isinstance(node, exp.Func):
            name = _function_name(node)
            if name not in ALLOWED_FUNCTIONS:
                raise Refused(f"The function {name} is not on the allowed list.")


def _function_name(node: exp.Func) -> str:
    if isinstance(node, exp.Anonymous):
        return str(node.this).upper()
    return node.sql_name().upper()


def _check_tables(tree: exp.Expression) -> set[str]:
    ctes = {cte.alias.upper() for cte in tree.find_all(exp.CTE)}
    found = set()
    for table in tree.find_all(exp.Table):
        if not isinstance(table.this, exp.Identifier):
            raise Refused("Table functions and stages are not allowed.")
        catalog, schema, name = table.catalog.upper(), table.db.upper(), table.name.upper()
        if not catalog and not schema and name in ctes:
            continue
        if (catalog, schema) != (CATALOG, SCHEMA) or name not in ALLOWED_TABLES:
            shown = ".".join(part for part in (catalog, schema, name) if part)
            raise Refused(f"{shown} is not allowed. Use only ANALYTICS.MARTS tables, full name.")
        if name in ctes:
            raise Refused(f"A CTE can't have the name of a mart ({name}).")
        found.add(name)
    if not found:
        raise Refused("The query reads no mart, so its result would not come from the data.")
    return found


def _qualify(tree: exp.Select, schema: dict[str, dict[str, str]]) -> exp.Select:
    """Give every column its table, so a renamed ID can be followed through CTEs."""
    try:
        return qualify(
            tree,
            schema={CATALOG: {SCHEMA: schema}},
            dialect="snowflake",
            quote_identifiers=False,
        )
    except SqlglotError as error:
        raise Refused(f"The SQL doesn't fit the tables: {str(error).splitlines()[0]}") from error


def _check_columns(tree: exp.Select) -> set[str]:
    names = {column.name.upper() for column in tree.find_all(exp.Column)}
    if blocked := names & BLOCKED_COLUMNS:
        raise Refused(f"{', '.join(sorted(blocked))} can identify a person and can't be used.")
    for column in tree.find_all(exp.Column):
        if column.name.upper() in ID_COLUMNS and _compared_with_text(column):
            raise Refused(
                f"{column.name} can't be compared with a value: that singles someone out."
            )
    return names


def _compared_with_text(column: exp.Column) -> bool:
    test = column.find_ancestor(exp.Predicate, exp.Select)
    if test is None or isinstance(test, exp.Select):
        return False
    return any(literal.is_string for literal in test.find_all(exp.Literal))


# --- The minimum group size ---


@dataclass
class _Info:
    """What a table or a SELECT gives to the SELECT that reads it. Column names are upper case."""

    kind: str  # detail, units or safe
    ids: dict[str, str]  # output column -> the ID it holds
    outcomes: set[str]  # columns a condition inside an aggregate may test
    order_level: set[str]  # columns with exactly one value per order
    flags: set[str]  # columns made with a condition on something else, e.g. CASE WHEN city = ...
    addable: bool = True  # units only: can their order counts be added up?


Sources = dict[str, _Info]


def _enforce_minimum(tree: exp.Select, schema: dict[str, dict[str, str]]) -> bool:
    """Classify every SELECT from the inside out, adding the minimum where groups are formed."""
    infos: dict[int, _Info] = {}
    grouped = False
    for scope in traverse_scope(tree):
        select = scope.expression
        used = _used_sources(scope, infos, schema)
        # A subquery in WHERE only filters. Its rows are never shown, so it stays as written.
        if not scope.is_subquery:
            infos[id(select)] = _handle_select(select, used, is_final=select is tree)
        grouped = grouped or bool(select.args.get("group"))
    final = infos[id(tree)]
    if final.kind != "safe":
        raise Refused(
            "The result would show single orders or people. "
            f"Aggregate to groups of {MIN_ORDERS} or more orders."
        )
    if final.ids:
        raise Refused(f"IDs can't be shown: {', '.join(sorted(set(final.ids.values())))}.")
    return grouped


def _used_sources(scope: Scope, infos: dict[int, _Info], schema) -> Sources:
    """The tables and CTEs in FROM and JOIN. (scope.sources also has CTEs that are only visible.)"""
    select = scope.expression
    from_ = select.args.get("from_") or select.args.get("from")
    items = [from_.this] if from_ else []
    items += [join.this for join in select.args.get("joins") or []]
    used = {}
    for name in (item.alias_or_name for item in items):
        source = scope.sources[name]
        if isinstance(source, Scope):
            used[name] = infos[id(source.expression)]
        else:
            used[name] = _table_info(source.name.upper(), schema)
    return used


def _table_info(table: str, schema: dict[str, dict[str, str]]) -> _Info:
    columns = {column.upper() for column in schema[table]}
    if table in ("FCT_ORDERS", "DIM_CUSTOMERS", "DIM_DATE"):
        order_level = columns
    elif table in FACTS:
        order_level = columns & ORDER_COLUMNS
    else:
        order_level = set()
    return _Info(
        kind="safe" if table in REFERENCE else "detail",
        ids={column: column for column in columns & ID_COLUMNS},
        outcomes=columns & OUTCOME_COLUMNS,
        order_level=order_level,
        flags=set(),
    )


def _handle_select(select: exp.Select, used: Sources, is_final: bool) -> _Info:
    if any(p.find(exp.Select) for p in select.expressions):
        raise Refused("A subquery in the SELECT list is not allowed. Use a CTE and join it.")
    info = _describe_output(select, used)
    kinds = {source.kind for source in used.values()}
    group = select.args.get("group")
    aggregates = bool(group) or _has_plain_aggregate(select)

    if kinds <= {"safe"}:
        return info
    if _has_window(select) and not group and ("detail" in kinds or not is_final):
        raise Refused("Window functions work only on grouped data. Aggregate in a CTE first.")
    if select.args.get("distinct"):
        raise Refused("SELECT DISTINCT on order data is not allowed. Use GROUP BY.")

    if not aggregates:
        return _pass_through(select, used, kinds, info, is_final)

    _check_conditions(select, used)
    count, addable = _order_count(used, has_joins=bool(select.args.get("joins")))
    group_columns = list(group.find_all(exp.Column)) if group else []
    if any(_id_of(column, used) for column in group_columns) and not is_final:
        select.append("expressions", exp.alias_(count, N_ORDERS))
        info.kind = "units"
        info.addable = addable and all(
            _has(column, used, "order_level") for column in group_columns
        )
        # Per person or order, a total is itself an outcome: COUNT_IF(order_count >= 2).
        info.outcomes |= {p.alias_or_name.upper() for p in select.expressions if _aggregate_in(p)}
        info.flags = set()
        return info
    select.having(_at_least_minimum(count), copy=False)
    info.kind = "safe"
    return info


def _pass_through(select, used: Sources, kinds: set[str], info: _Info, is_final: bool) -> _Info:
    """No aggregation: the rows stay what they were, so what identifies them must stay too."""
    if "detail" in kinds:
        if not {"ORDER_ID", "CUSTOMER_UNIQUE_ID"} & set(info.ids.values()):
            raise Refused(
                "The query lists single orders. Aggregate them, or keep ORDER_ID in the CTE."
            )
        info.kind = "detail"
        return info
    units = [name for name, source in used.items() if source.kind == "units"]
    if len(units) > 1:
        raise Refused("Join at most one CTE with a row per person, order, seller or product.")
    count = exp.column(N_ORDERS, units[0])
    if is_final:
        select.where(_at_least_minimum(count), copy=False)
        info.kind = "safe"
        return info
    select.append("expressions", exp.alias_(count, N_ORDERS))
    info.kind, info.addable = "units", used[units[0]].addable
    return info


def _at_least_minimum(count: exp.Expression) -> exp.GTE:
    return exp.GTE(this=count, expression=exp.Literal.number(MIN_ORDERS))


def _order_count(used: Sources, has_joins: bool) -> tuple[exp.Expression, bool]:
    """The number of orders behind a group, and whether such counts can be added up."""
    for wanted in ("ORDER_ID", "CUSTOMER_UNIQUE_ID"):
        for name, info in used.items():
            alias = next((a for a, held in info.ids.items() if held == wanted), None)
            if info.kind == "detail" and alias:
                key = exp.column(alias, name)
                return exp.Count(this=exp.Distinct(expressions=[key])), True
    for name, info in used.items():
        if info.kind == "units":
            # MAX is never more than the real number, so at worst it hides too much.
            addable = info.addable and not has_joins
            function = exp.Sum if addable else exp.Max
            return function(this=exp.column(N_ORDERS, name)), addable
    raise Refused("Can't tell how many orders are behind this result.")


def _describe_output(select: exp.Select, used: Sources) -> _Info:
    info = _Info("safe", {}, set(), set(), set())
    for projection in select.expressions:
        name = projection.alias_or_name.upper()
        columns = list(projection.find_all(exp.Column))
        for column in columns:
            if (held := _id_of(column, used)) and not column.find_ancestor(exp.Count):
                info.ids[name] = held
        if columns and all(_has(column, used, "order_level") for column in columns):
            info.order_level.add(name)
        if _bad_condition(projection, used):
            info.flags.add(name)
        elif columns and all(_has(column, used, "outcomes") for column in columns):
            info.outcomes.add(name)
    return info


def _id_of(column: exp.Column, used: Sources) -> str | None:
    info = used.get(column.table)
    return info.ids.get(column.name.upper()) if info else None


def _has(column: exp.Column, used: Sources, attribute: str) -> bool:
    info = used.get(column.table)
    return bool(info) and column.name.upper() in getattr(info, attribute)


def _aggregate_in(node: exp.Expression) -> bool:
    """An aggregate that forms groups, so not SUM(x) OVER (...)."""
    return any(not isinstance(a.parent, exp.Window) for a in node.find_all(exp.AggFunc))


def _has_plain_aggregate(select: exp.Select) -> bool:
    having = select.args.get("having")
    return any(_aggregate_in(p) for p in select.expressions) or bool(having)


def _has_window(select: exp.Select) -> bool:
    return any(p.find(exp.Window) for p in select.expressions)


def _check_conditions(select: exp.Select, used: Sources) -> None:
    clauses = [*select.expressions, select.args.get("having"), select.args.get("order")]
    for clause in (c for c in clauses if c is not None):
        for aggregate in clause.find_all(exp.AggFunc):
            if column := _bad_condition(aggregate, used):
                raise Refused(
                    f"{column} can't be a condition inside an aggregate. Use GROUP BY or WHERE."
                )


def _bad_condition(node: exp.Expression, used: Sources) -> str | None:
    """The first column that a condition in here tests although it is not an outcome."""
    for column in node.find_all(exp.Column):
        if _has(column, used, "flags"):
            return column.name
        inside = column.find_ancestor(exp.Predicate, exp.Nullif, exp.CountIf, exp.If, exp.Case)
        if inside and _is_tested(column, node) and not _has(column, used, "outcomes"):
            return column.name
    return None


def _is_tested(column: exp.Column, top: exp.Expression) -> bool:
    """Is the column in the test of a condition (not in its THEN or ELSE value)?"""
    child, parent = column, column.parent
    while parent is not None and child is not top:
        if isinstance(parent, (exp.Predicate, exp.Nullif, exp.CountIf)):
            return True
        if isinstance(parent, (exp.If, exp.Case)) and child.arg_key == "this":
            return True
        child, parent = parent, parent.parent
    return False


# --- LIMIT ---


def _is_int(node: exp.Expression | None) -> bool:
    return isinstance(node, exp.Literal) and not node.is_string and node.name.isdigit()


def _limit(tree: exp.Select) -> None:
    current = tree.args.get("limit")
    wanted = MAX_ROWS
    if current is not None and _is_int(current.expression):
        wanted = min(MAX_ROWS, int(current.expression.name))
    tree.limit(wanted, copy=False)
