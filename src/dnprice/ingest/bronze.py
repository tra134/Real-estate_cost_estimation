"""Bronze layer: one gzip JSON file per listing per crawl day (plan.md section 5.2).

Layout: `<root>/source=<source>/dt=<YYYY-MM-DD>/<listing_key>.json.gz`. The date is the UTC
date of `fetched_at`. Other stages read this layout, so changing it breaks them.

Scrubbing must happen before this module is called. `write_record` re-checks for contact
details and refuses to write, so a scrubber bug fails loudly instead of leaking quietly.
"""

import gzip
import hashlib
import json
import os
import re
from collections.abc import Iterator
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any, Literal, TypedDict

from dnprice.ingest.pii import contains_pii

DEFAULT_ROOT = Path("data/bronze")
_SAFE_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]*$")


class BronzeRecord(TypedDict):
    source: str
    listing_key: str
    url: str
    fetched_at: str  # ISO-8601, UTC
    status_code: int
    content_hash: str
    payload_type: Literal["json", "html"]
    payload: Any


class PiiError(ValueError):
    """The payload still holds contact details, so it must not be stored."""


def content_hash(payload: Any) -> str:
    """sha256 of the text (HTML) or of the canonical JSON (sorted keys, no whitespace)."""
    return hashlib.sha256(_as_text(payload).encode("utf-8")).hexdigest()


def record_path(root: Path, source: str, dt: str, listing_key: str) -> Path:
    for part in (source, listing_key):
        if not _SAFE_NAME.match(part):
            raise ValueError(f"unsafe path component: {part!r}")
    return root / f"source={source}" / f"dt={dt}" / f"{listing_key}.json.gz"


def write_record(root: Path, record: BronzeRecord) -> Path:
    """Write atomically; the same key and day replaces the file with identical bytes."""
    if contains_pii(_as_text(record["payload"])):
        raise PiiError(f"payload for {record['source']}/{record['listing_key']} contains PII")
    fetched = datetime.fromisoformat(record["fetched_at"])
    if fetched.tzinfo is None:
        raise ValueError("fetched_at must be timezone-aware")
    dt = fetched.astimezone(UTC).date().isoformat()
    path = record_path(root, record["source"], dt, record["listing_key"])
    path.parent.mkdir(parents=True, exist_ok=True)
    data = gzip.compress(
        json.dumps(record, ensure_ascii=False, sort_keys=True).encode("utf-8"), mtime=0
    )
    tmp = path.with_name(f".{path.name}.tmp")
    try:
        tmp.write_bytes(data)
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)
    return path


def iter_records(
    root: Path, source: str | None = None, dt: date | str | None = None
) -> Iterator[BronzeRecord]:
    """Yield records in path order, optionally only one source and/or one day."""
    if not root.is_dir():
        return
    dt_name = dt.isoformat() if isinstance(dt, date) else dt
    for source_dir in sorted(root.glob("source=*")):
        if source is not None and source_dir.name != f"source={source}":
            continue
        for dt_dir in sorted(source_dir.glob("dt=*")):
            if dt_name is not None and dt_dir.name != f"dt={dt_name}":
                continue
            for file in sorted(dt_dir.glob("*.json.gz")):
                with gzip.open(file, "rt", encoding="utf-8") as fh:
                    record: BronzeRecord = json.load(fh)
                yield record


def _as_text(payload: Any) -> str:
    if isinstance(payload, str):
        return payload
    return json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
