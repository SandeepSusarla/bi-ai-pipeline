"""Read the Olist CSV files and compute what the shop database looked like on a given day.

Everything here is pure (no database), so it is easy to unit test.
"""

import random
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from pathlib import Path

import pandas as pd

ORDER_EVENT_COLUMNS = [
    "order_purchase_timestamp",
    "order_approved_at",
    "order_delivered_carrier_date",
    "order_delivered_customer_date",
]

# The status an order reaches when each event timestamp becomes known, in lifecycle order.
LIFECYCLE = list(
    zip(ORDER_EVENT_COLUMNS, ["created", "approved", "shipped", "delivered"], strict=True)
)

# Final statuses that have no timestamp of their own in Olist. We apply them on the
# day of the order's last known event (e.g. canceled right after approval).
STATUS_WITHOUT_TIMESTAMP = {"canceled", "unavailable", "invoiced", "processing"}

ORDER_COLUMNS = [
    "order_id",
    "customer_id",
    "order_status",
    *ORDER_EVENT_COLUMNS,
    "order_estimated_delivery_date",
]
CUSTOMER_COLUMNS = [
    "customer_id",
    "customer_unique_id",
    "customer_zip_code_prefix",
    "customer_city",
    "customer_state",
]
ITEM_COLUMNS = [
    "order_id",
    "order_item_id",
    "product_id",
    "seller_id",
    "shipping_limit_date",
    "price",
    "freight_value",
]
PAYMENT_COLUMNS = [
    "order_id",
    "payment_sequential",
    "payment_type",
    "payment_installments",
    "payment_value",
]

FILES = {
    "orders": "olist_orders_dataset.csv",
    "customers": "olist_customers_dataset.csv",
    "items": "olist_order_items_dataset.csv",
    "payments": "olist_order_payments_dataset.csv",
    "reviews": "olist_order_reviews_dataset.csv",
}


@dataclass
class OlistData:
    """The five Olist tables the replay needs, as DataFrames."""

    orders: pd.DataFrame
    customers: pd.DataFrame
    items: pd.DataFrame
    payments: pd.DataFrame
    reviews: pd.DataFrame


def read_csv(path: Path) -> pd.DataFrame:
    """Read every column as text, so zip codes keep leading zeros and money is not turned
    into floats. Postgres casts the text to the column types on insert."""
    return pd.read_csv(path, dtype=str)


def load_olist(olist_dir: Path) -> OlistData:
    """Read the Olist CSVs and parse the date columns the replay filters on."""
    frames = {name: read_csv(olist_dir / file) for name, file in FILES.items()}
    orders = frames["orders"]
    for col in [*ORDER_EVENT_COLUMNS, "order_estimated_delivery_date"]:
        orders[col] = pd.to_datetime(orders[col])
    items = frames["items"]
    items["shipping_limit_date"] = pd.to_datetime(items["shipping_limit_date"])
    reviews = frames["reviews"]
    # Keep the original text columns for the landing file; add a parsed helper column.
    reviews["_creation_day"] = pd.to_datetime(reviews["review_creation_date"]).dt.date
    return OlistData(orders, frames["customers"], items, frames["payments"], reviews)


def day_bounds(day: date) -> tuple[datetime, datetime]:
    """[start, end) of a calendar day."""
    start = datetime.combine(day, time.min)
    return start, start + timedelta(days=1)


def _known(value, cutoff: datetime):
    """A timestamp is visible only if it happened before the cutoff."""
    if value is None or pd.isna(value) or value >= cutoff:
        return None
    return value.to_pydatetime() if isinstance(value, pd.Timestamp) else value


def order_state_as_of(order: dict, cutoff: datetime) -> dict | None:
    """Return the order row as the shop system would have stored it just before `cutoff`.

    Event timestamps after the cutoff are hidden (NULL) and the status is derived from the
    events that have happened. Returns None if the order was not yet placed.
    """
    purchased = _known(order["order_purchase_timestamp"], cutoff)
    if purchased is None:
        return None

    known = {col: _known(order[col], cutoff) for col in ORDER_EVENT_COLUMNS}
    status = "created"
    for col, stage in LIFECYCLE:
        if known[col] is not None:
            status = stage

    all_events = [order[c] for c in ORDER_EVENT_COLUMNS if not pd.isna(order[c])]
    last_event = max(all_events)
    if order["order_status"] in STATUS_WITHOUT_TIMESTAMP and last_event < cutoff:
        status = order["order_status"]

    estimated = order["order_estimated_delivery_date"]
    return {
        "order_id": order["order_id"],
        "customer_id": order["customer_id"],
        "order_status": status,
        **known,
        "order_estimated_delivery_date": None if pd.isna(estimated) else estimated.to_pydatetime(),
        "created_at": purchased,
        "updated_at": max(v for v in known.values() if v is not None),
    }


def orders_placed_on(orders: pd.DataFrame, day: date) -> pd.DataFrame:
    start, end = day_bounds(day)
    ts = orders["order_purchase_timestamp"]
    return orders[(ts >= start) & (ts < end)]


def orders_placed_before(orders: pd.DataFrame, cutoff: datetime) -> pd.DataFrame:
    return orders[orders["order_purchase_timestamp"] < cutoff]


def orders_changed_on(orders: pd.DataFrame, day: date) -> pd.DataFrame:
    """Orders placed before `day` that have at least one event (approval, shipping,
    delivery) during `day`."""
    start, end = day_bounds(day)
    placed_earlier = orders["order_purchase_timestamp"] < start
    has_event = pd.Series(False, index=orders.index)
    for col in ORDER_EVENT_COLUMNS[1:]:
        has_event |= (orders[col] >= start) & (orders[col] < end)
    return orders[placed_earlier & has_event]


def reviews_created_on(reviews: pd.DataFrame, day: date) -> pd.DataFrame:
    return reviews[reviews["_creation_day"] == day].drop(columns="_creation_day")


def reviews_created_before(reviews: pd.DataFrame, day: date) -> pd.DataFrame:
    return reviews[reviews["_creation_day"] < day].drop(columns="_creation_day")


def cities_by_state(customers: pd.DataFrame) -> dict[str, list[tuple[str, str]]]:
    """Every (city, zip prefix) seen in each state: the pool customers can move to.
    One zip per city (the smallest) keeps the choice simple and deterministic."""
    pool = (
        customers.groupby(["customer_state", "customer_city"])["customer_zip_code_prefix"]
        .min()
        .reset_index()
        .sort_values(["customer_state", "customer_city"])
    )
    result: dict[str, list[tuple[str, str]]] = {}
    for row in pool.itertuples(index=False):
        result.setdefault(row.customer_state, []).append(
            (row.customer_city, row.customer_zip_code_prefix)
        )
    return result


@dataclass(frozen=True)
class CityMove:
    customer_unique_id: str
    new_city: str
    new_zip_code_prefix: str
    new_state: str


def pick_city_moves(
    day: date,
    candidates: list[tuple[str, str]],
    city_pool: dict[str, list[tuple[str, str]]],
    max_moves: int = 3,
) -> list[CityMove]:
    """Choose 0..max_moves customers who move to another city in their state on `day`.

    `candidates` is a sorted list of (customer_unique_id, state). The random generator is
    seeded with the date, so re-running the same day picks the same moves (idempotent).
    """
    rng = random.Random(f"city-moves-{day.isoformat()}")
    count = min(rng.randint(0, max_moves), len(candidates))
    moves = []
    for unique_id, state in rng.sample(candidates, count):
        options = city_pool.get(state, [])
        if not options:
            continue
        city, zip_prefix = rng.choice(options)
        moves.append(CityMove(unique_id, city, zip_prefix, state))
    return moves
