"""Load daily BRL->USD rates from the Frankfurter API into Snowflake RAW.FX with dlt.

dlt remembers the last rate_date it has loaded; each run asks the API only for later dates.
Timeouts and retries are in FrankfurterClient.

    uv run python -m ingestion.load_fx [--end 2018-06-30]
"""

import argparse
from datetime import date, timedelta
from decimal import Decimal

import dlt
import snowflake.connector

from ingestion import config
from ingestion.frankfurter import FrankfurterClient
from ingestion.run_log import print_rows, run_pipeline

# The first order is on Sunday 2016-09-04. Starting on the Friday before gives dbt a rate to
# carry forward. The last order is on 2018-10-17.
FIRST_DAY = date(2016, 9, 2)
LAST_DAY = date(2018, 10, 17)


@dlt.resource(
    name="daily_rates",
    primary_key=["rate_date", "base", "quote"],
    write_disposition="merge",
    columns={
        "rate_date": {"data_type": "date"},
        "rate": {"data_type": "decimal", "precision": 18, "scale": 8},
    },
)
def daily_rates(
    client: FrankfurterClient,
    end: date,
    # "Last date loaded": before the first run, that is the day before FIRST_DAY.
    loaded=dlt.sources.incremental("rate_date", initial_value=FIRST_DAY - timedelta(days=1)),  # noqa: B008
):
    start = loaded.last_value + timedelta(days=1)
    if start > end:
        return  # nothing new, so no API call
    for r in client.get_rates(start, end):
        yield {
            "rate_date": r.rate_date,
            "base": r.base,
            "quote": r.quote,
            "rate": Decimal(str(r.rate)),
        }


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawTextHelpFormatter
    )
    parser.add_argument("--end", type=date.fromisoformat, default=LAST_DAY, help="last date")
    args = parser.parse_args()

    pipeline = dlt.pipeline("fx", destination=config.dlt_snowflake(), dataset_name="fx")
    source = daily_rates(FrankfurterClient(), args.end)
    with snowflake.connector.connect(**config.snowflake_params()) as conn:
        print_rows(run_pipeline(conn, pipeline, source, ["daily_rates"]))


if __name__ == "__main__":
    main()
