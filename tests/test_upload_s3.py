"""Tests for the S3 upload, using an in-memory fake instead of AWS."""

import hashlib

import pytest

from ingestion.upload_s3 import STATIC_FILES, files_to_upload, upload_changed


class FakeS3:
    """Just enough of the boto3 client: stores objects in a dict."""

    def __init__(self):
        self.objects: dict[str, bytes] = {}

    def get_paginator(self, _operation):
        return self

    def paginate(self, Bucket, Prefix):
        # One object per page, so a caller that reads only the first page fails the tests.
        yield {}
        for key, body in self.objects.items():
            if key.startswith(Prefix):
                yield {"Contents": [{"Key": key, "ETag": f'"{hashlib.md5(body).hexdigest()}"'}]}

    def put_object(self, Bucket, Key, Body, ContentType):
        self.objects[Key] = Body


@pytest.fixture
def folders(tmp_path):
    olist, landing = tmp_path / "olist", tmp_path / "landing"
    olist.mkdir()
    (landing / "reviews").mkdir(parents=True)
    for name in [*STATIC_FILES.values(), "olist_orders_dataset.csv"]:
        (olist / name).write_text(f"header of {name}\n")
    for name in ["history_before_2018-01-01.csv", "2018-01-01.csv", "2018-01-02.csv.tmp"]:
        (landing / "reviews" / name).write_text(f"{name}\n")
    return olist, landing


def test_keys_are_grouped_by_table(folders):
    assert set(files_to_upload(*folders)) == {
        "raw/olist/products/olist_products_dataset.csv",
        "raw/olist/sellers/olist_sellers_dataset.csv",
        "raw/olist/geolocation/olist_geolocation_dataset.csv",
        "raw/olist/category_translation/product_category_name_translation.csv",
        "raw/olist/reviews/history_before_2018-01-01.csv",
        "raw/olist/reviews/2018-01-01.csv",
    }  # no orders (they come from Postgres) and no half-written .tmp file


def test_missing_static_file_is_an_error(folders):
    olist, landing = folders
    (olist / "olist_sellers_dataset.csv").unlink()
    with pytest.raises(FileNotFoundError, match="olist_sellers_dataset.csv"):
        files_to_upload(olist, landing)


def test_missing_review_history_is_an_error(folders):
    olist, landing = folders
    (landing / "reviews" / "history_before_2018-01-01.csv").unlink()
    with pytest.raises(FileNotFoundError, match="make review-history"):
        files_to_upload(olist, landing)


def test_second_upload_sends_only_changed_files(folders):
    s3, files = FakeS3(), files_to_upload(*folders)
    uploaded, skipped = upload_changed(s3, "bucket", files)
    assert (len(uploaded), len(skipped)) == (6, 0)

    uploaded, skipped = upload_changed(s3, "bucket", files)
    assert (len(uploaded), len(skipped)) == (0, 6)

    key = "raw/olist/reviews/2018-01-01.csv"
    files[key].write_text("new content\n")
    uploaded, skipped = upload_changed(s3, "bucket", files)
    assert uploaded == [key]
    assert s3.objects[key] == b"new content\n"
