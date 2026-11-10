import gzip
import json
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from dnprice.ingest.bronze import (
    BronzeRecord,
    PiiError,
    content_hash,
    iter_records,
    write_record,
)


def make(
    key: str = "1",
    source: str = "mogi",
    fetched_at: str = "2026-11-10T08:00:00+00:00",
    payload: Any = None,
) -> BronzeRecord:
    payload = {"price": 1, "title": "Nha dep"} if payload is None else payload
    return {
        "source": source,
        "listing_key": key,
        "url": f"https://x/{key}",
        "fetched_at": fetched_at,
        "status_code": 200,
        "content_hash": content_hash(payload),
        "payload_type": "html" if isinstance(payload, str) else "json",
        "payload": payload,
    }


def keys(root: Path, source: str | None = None, dt: date | str | None = None) -> list[str]:
    return [r["listing_key"] for r in iter_records(root, source=source, dt=dt)]


def test_content_hash_is_canonical() -> None:
    assert content_hash({"a": 1, "b": 2}) == content_hash({"b": 2, "a": 1})
    assert content_hash("<p>x</p>") != content_hash("<p>y</p>")
    assert len(content_hash("x")) == 64


def test_layout_and_roundtrip(tmp_path: Path) -> None:
    rec = make()
    path = write_record(tmp_path, rec)
    assert path == tmp_path / "source=mogi" / "dt=2026-11-10" / "1.json.gz"
    with gzip.open(path, "rt", encoding="utf-8") as fh:
        assert json.load(fh) == rec


def test_dt_uses_utc_date(tmp_path: Path) -> None:
    path = write_record(tmp_path, make(fetched_at="2026-11-10T23:30:00-05:00"))
    assert path.parent.name == "dt=2026-11-11"


def test_rewrite_is_byte_identical_and_replaces(tmp_path: Path) -> None:
    path = write_record(tmp_path, make())
    first = path.read_bytes()
    assert write_record(tmp_path, make()) == path
    assert path.read_bytes() == first
    write_record(tmp_path, make(payload={"price": 2}))
    assert path.read_bytes() != first
    assert [p.name for p in path.parent.iterdir()] == ["1.json.gz"]


def test_pii_refused_and_nothing_written(tmp_path: Path) -> None:
    with pytest.raises(PiiError):
        write_record(tmp_path, make(payload={"desc": "call 0901 234 567"}))
    with pytest.raises(PiiError):
        write_record(tmp_path, make(payload="<p>mail a@b.com</p>"))
    assert list(tmp_path.rglob("*.gz")) == []


def test_unsafe_key_and_naive_time_rejected(tmp_path: Path) -> None:
    with pytest.raises(ValueError):
        write_record(tmp_path, make(key="../x"))
    with pytest.raises(ValueError):
        write_record(tmp_path, make(fetched_at="2026-11-10T08:00:00"))


def test_iter_filters(tmp_path: Path) -> None:
    write_record(tmp_path, make("1", "mogi", "2026-11-10T01:00:00+00:00"))
    write_record(tmp_path, make("2", "mogi", "2026-11-11T01:00:00+00:00"))
    write_record(tmp_path, make("3", "muaban", "2026-11-10T01:00:00+00:00"))
    assert keys(tmp_path) == ["1", "2", "3"]
    assert keys(tmp_path, source="mogi") == ["1", "2"]
    assert keys(tmp_path, dt="2026-11-10") == ["1", "3"]
    assert keys(tmp_path, source="mogi", dt=date(2026, 11, 11)) == ["2"]
    assert keys(tmp_path, source="nope") == []
    assert keys(tmp_path / "missing") == []
