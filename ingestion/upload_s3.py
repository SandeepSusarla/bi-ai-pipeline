"""Upload the Olist file sources to the S3 raw zone, skipping files that haven't changed.

    data/olist/olist_products_dataset.csv -> s3://<bucket>/raw/olist/products/olist_products_dataset.csv
    landing/reviews/2018-01-01.csv        -> s3://<bucket>/raw/olist/reviews/2018-01-01.csv

Orders, customers, items and payments are not uploaded: they reach Snowflake from Postgres.

    uv run python -m ingestion.upload_s3
"""

import hashlib
from pathlib import Path

import boto3

from ingestion import config

PREFIX = "raw/olist/"

# Raw table -> file in data/olist. Reviews come from landing/reviews instead.
STATIC_FILES = {
    "products": "olist_products_dataset.csv",
    "sellers": "olist_sellers_dataset.csv",
    "geolocation": "olist_geolocation_dataset.csv",
    "category_translation": "product_category_name_translation.csv",
}


def files_to_upload(olist_dir: Path, landing_dir: Path) -> dict[str, Path]:
    """Map each S3 key to its local file. The folder in the key is the raw table's name."""
    files = {f"{PREFIX}{table}/{name}": olist_dir / name for table, name in STATIC_FILES.items()}
    missing = [str(path) for path in files.values() if not path.is_file()]
    if missing:
        raise FileNotFoundError(f"Missing Olist files: {', '.join(missing)}")

    reviews = sorted((landing_dir / "reviews").glob("*.csv"))
    # Without the history file, every review from before the replay would be silently lost.
    if not any(path.name.startswith("history_before_") for path in reviews):
        raise FileNotFoundError("No review history file: run `make review-history` first.")
    files.update({f"{PREFIX}reviews/{path.name}": path for path in reviews})
    return files


def existing_etags(s3, bucket: str) -> dict[str, str]:
    """ETag of every object already under raw/olist/. S3 returns it wrapped in quotes."""
    pages = s3.get_paginator("list_objects_v2").paginate(Bucket=bucket, Prefix=PREFIX)
    return {
        obj["Key"]: obj["ETag"].strip('"') for page in pages for obj in page.get("Contents", [])
    }


def upload_changed(s3, bucket: str, files: dict[str, Path]) -> tuple[list[str], list[str]]:
    """Upload new and changed files. Returns (uploaded keys, skipped keys).

    put_object sends a file in one request, which makes its ETag the MD5 of the content.
    upload_file would split files over 8 MB into parts, and their ETag is not an MD5.
    """
    etags = existing_etags(s3, bucket)
    uploaded, skipped = [], []
    for key, path in files.items():
        body = path.read_bytes()
        if etags.get(key) == hashlib.md5(body, usedforsecurity=False).hexdigest():
            skipped.append(key)
            continue
        s3.put_object(Bucket=bucket, Key=key, Body=body, ContentType="text/csv")
        uploaded.append(key)
    return uploaded, skipped


def main() -> None:
    bucket = config.require_env("S3_RAW_BUCKET")
    s3 = boto3.client("s3", region_name=config.AWS_REGION)
    files = files_to_upload(config.OLIST_DIR, config.LANDING_DIR)
    uploaded, skipped = upload_changed(s3, bucket, files)
    for key in uploaded:
        print(f"  uploaded {key}")
    print(f"{len(uploaded)} uploaded, {len(skipped)} unchanged")


if __name__ == "__main__":
    main()
