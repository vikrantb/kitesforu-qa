"""The web address of a stored file is read as its ``gs://`` address; any other address is refused."""

import pytest

from kitesforu_qa.bucket_address import bucket_address


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        ("gs://bucket/a/b.mp4", "gs://bucket/a/b.mp4"),
        ("https://storage.googleapis.com/bucket/a/b.mp4", "gs://bucket/a/b.mp4"),
        ("https://storage.googleapis.com/bucket/a/b.mp4?X-Goog-Signature=abc", "gs://bucket/a/b.mp4"),
        ("https://storage.googleapis.com/bucket/a%20title/b.mp4", "gs://bucket/a title/b.mp4"),
        ("https://storage.googleapis.com/bucket", None),
        ("https://storage.googleapis.com/bucket/", None),
        ("https://example.com/bucket/a.mp4", None),
        ("https://storage.googleapis.com.example.com/bucket/a.mp4", None),
        ("/tmp/a.mp4", None),
        ("", None),
    ],
)
def test_bucket_address(url, expected):
    assert bucket_address(url) == expected
