"""Turns the web address of a file in a Google Cloud Storage bucket into its ``gs://`` address."""

from urllib.parse import unquote, urlparse


def bucket_address(url: str) -> str | None:
    """``gs://bucket/name`` for a ``gs://`` address or a ``https://storage.googleapis.com/bucket/name`` one, any
    signature dropped; None for anything else.

    A ``gs://`` name is kept as it is written. A web name is percent-decoded, because a bucket name is not encoded."""
    if url.startswith("gs://"):
        return url
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or parsed.netloc != "storage.googleapis.com":
        return None
    bucket, _, name = parsed.path.lstrip("/").partition("/")
    return f"gs://{bucket}/{unquote(name)}" if bucket and name else None


__all__ = ["bucket_address"]
