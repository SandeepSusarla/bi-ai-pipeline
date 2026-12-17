"""Client for the Frankfurter exchange-rate API (ECB reference rates, free, no API key).

    uv run python -m ingestion.frankfurter --start 2018-01-01 --end 2018-01-31

Rates exist for ECB business days only: weekends and holidays are missing. Filling those
gaps (carry the last rate forward) is a modelling decision, made later in dbt.
Docs: https://frankfurter.dev/
"""

import argparse
import time
from dataclasses import dataclass
from datetime import date, timedelta

import requests

BASE_URL = "https://api.frankfurter.dev/v1"
# Retry these: rate limiting and temporary server-side failures.
RETRY_STATUS = {429, 500, 502, 503, 504}


@dataclass(frozen=True)
class Rate:
    rate_date: date
    base: str
    quote: str
    rate: float


class FrankfurterError(RuntimeError):
    pass


class FrankfurterClient:
    def __init__(
        self,
        base_url: str = BASE_URL,
        timeout: float = 10.0,
        max_attempts: int = 4,
        backoff_seconds: float = 1.0,
        session: requests.Session | None = None,
        sleep=time.sleep,
    ):
        self.base_url = base_url
        self.timeout = timeout  # seconds, for connect and for each read
        self.max_attempts = max_attempts
        self.backoff_seconds = backoff_seconds
        self.session = session or requests.Session()
        self.sleep = sleep  # injectable so tests don't actually wait

    def _get(self, path: str, params: dict) -> dict:
        """GET with a timeout and exponential backoff: wait 1 s, 2 s, 4 s ... between tries.
        Client errors such as 400/404 are not retried: they will not fix themselves."""
        url = f"{self.base_url}/{path}"
        for attempt in range(1, self.max_attempts + 1):
            try:
                response = self.session.get(url, params=params, timeout=self.timeout)
            except (requests.ConnectionError, requests.Timeout) as exc:
                problem = f"{type(exc).__name__}: {exc}"
            else:
                if response.status_code == 200:
                    return response.json()
                if response.status_code not in RETRY_STATUS:
                    raise FrankfurterError(
                        f"GET {url} returned {response.status_code}: {response.text[:200]}"
                    )
                problem = f"HTTP {response.status_code}"
            if attempt == self.max_attempts:
                raise FrankfurterError(f"GET {url} failed after {attempt} attempts ({problem})")
            self.sleep(self.backoff_seconds * 2 ** (attempt - 1))
        raise AssertionError("unreachable")

    def get_rates(
        self, start: date, end: date, base: str = "BRL", quote: str = "USD"
    ) -> list[Rate]:
        """Daily rates for start..end (inclusive), one request per calendar year at most."""
        if end < start:
            raise ValueError(f"end {end} is before start {start}")
        rates: list[Rate] = []
        for chunk_start, chunk_end in _year_chunks(start, end):
            payload = self._get(
                f"{chunk_start.isoformat()}..{chunk_end.isoformat()}",
                {"base": base, "symbols": quote},
            )
            rates.extend(_parse(payload, chunk_start, chunk_end, quote))
        return rates


def _year_chunks(start: date, end: date) -> list[tuple[date, date]]:
    """Split a range at year boundaries, keeping each response small."""
    chunks = []
    while start <= end:
        chunk_end = min(end, date(start.year, 12, 31))
        chunks.append((start, chunk_end))
        start = chunk_end + timedelta(days=1)
    return chunks


def _parse(payload: dict, start: date, end: date, quote: str) -> list[Rate]:
    """Turn the JSON into Rate rows. If the range starts on a non-business day the API
    also returns the previous business day; we drop dates outside the requested range."""
    base = payload["base"]
    result = []
    for day_text, quotes in sorted(payload["rates"].items()):
        day = date.fromisoformat(day_text)
        if start <= day <= end and quote in quotes:
            result.append(Rate(day, base, quote, float(quotes[quote])))
    return result


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawTextHelpFormatter
    )
    parser.add_argument("--start", type=date.fromisoformat, required=True)
    parser.add_argument("--end", type=date.fromisoformat, required=True)
    args = parser.parse_args()
    for r in FrankfurterClient().get_rates(args.start, args.end):
        print(f"{r.rate_date}  1 {r.base} = {r.rate} {r.quote}")


if __name__ == "__main__":
    main()
