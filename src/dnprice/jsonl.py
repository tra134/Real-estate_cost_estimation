"""Gzip JSON Lines helpers shared by Silver and Gold.

The laptop has no pandas or pyarrow (plan section 2), so tables are stored as `.jsonl.gz` and
written with the standard library. `mtime=0` keeps the bytes identical across re-runs, so a
rebuilt partition can be compared by hash. Writes go through a temp file and `os.replace`, so a
reader never sees a half-written file.
"""

import gzip
import json
import os
from collections.abc import Iterable, Iterator
from pathlib import Path
from typing import Any


def write_jsonl_gz(path: Path, rows: Iterable[dict[str, Any]]) -> int:
    """Write rows in the given order; return the row count."""
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = [json.dumps(r, ensure_ascii=False, sort_keys=True) for r in rows]
    body = ("\n".join(lines) + "\n") if lines else ""
    tmp = path.with_name(f".{path.name}.tmp")
    try:
        tmp.write_bytes(gzip.compress(body.encode("utf-8"), mtime=0))
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)
    return len(lines)


def read_jsonl_gz(path: Path) -> Iterator[dict[str, Any]]:
    with gzip.open(path, "rt", encoding="utf-8") as fh:
        for line in fh:
            if line.strip():
                row: dict[str, Any] = json.loads(line)
                yield row
