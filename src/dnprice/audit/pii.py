"""Daily PII audit over Bronze (plan.md section 5.2 and 5.4: zero hits allowed).

The scrubber runs before the first write, so any hit here means the scrubber missed
something or a file was written another way. A file that cannot be read counts as a
failure, because it cannot be proven clean. Reports never contain the matched text:
excerpts are cut from the already-masked string.
"""

import gzip
import json
import random
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from dnprice.ingest.pii import EMAIL_MASK, PHONE_MASK, contains_pii, is_contact_key, scrub_text

EXCERPT_RADIUS = 20
# Top-level fields the crawler itself writes. A sha256 hex string or a timestamp can contain
# a digit run that looks like a phone number, and none of them can hold page content.
MACHINE_FIELDS = frozenset({"content_hash", "fetched_at", "status_code", "payload_type"})
CONTACT_KEY_NOTE = "[contact field present]"


@dataclass(frozen=True)
class PiiHit:
    path: Path
    field_path: str
    excerpt: str


@dataclass(frozen=True)
class PiiAuditResult:
    files_scanned: int
    files_with_hits: int
    hits: list[PiiHit] = field(default_factory=list)
    unreadable: list[Path] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.hits and not self.unreadable


def audit_bronze(
    root: Path,
    dt: str | None = None,
    source: str | None = None,
    sample: int | None = None,
    seed: int = 0,
) -> PiiAuditResult:
    """Scan Bronze files (all by default, or a seeded random sample) for contact details."""
    files = _list_files(root, dt, source)
    if sample is not None and sample < len(files):
        files = sorted(random.Random(seed).sample(files, sample))

    hits: list[PiiHit] = []
    unreadable: list[Path] = []
    files_with_hits = 0
    for path in files:
        try:
            with gzip.open(path, "rt", encoding="utf-8") as handle:
                record = json.load(handle)
        except (OSError, EOFError, ValueError):
            unreadable.append(path)
            continue
        if isinstance(record, dict):
            record = {k: v for k, v in record.items() if k not in MACHINE_FIELDS}
        found = [PiiHit(path, fp, ex) for fp, ex in _scan(record, "$")]
        if found:
            files_with_hits += 1
            hits.extend(found)
    return PiiAuditResult(len(files), files_with_hits, hits, unreadable)


def _list_files(root: Path, dt: str | None, source: str | None) -> list[Path]:
    src = f"source={source}" if source else "source=*"
    day = f"dt={dt}" if dt else "dt=*"
    return sorted(root.glob(f"{src}/{day}/*.json.gz"))


def _scan(value: Any, path: str) -> list[tuple[str, str]]:
    found: list[tuple[str, str]] = []
    if isinstance(value, dict):
        for key, child in value.items():
            child_path = f"{path}.{scrub_text(str(key))}"
            if is_contact_key(str(key)):
                found.append((child_path, CONTACT_KEY_NOTE))
            found.extend(_scan(child, child_path))
    elif isinstance(value, list):
        for i, child in enumerate(value):
            found.extend(_scan(child, f"{path}[{i}]"))
    elif isinstance(value, str) and contains_pii(value):
        found.append((path, _masked_excerpt(value)))
    return found


def _masked_excerpt(text: str) -> str:
    masked = scrub_text(text)
    positions = [p for p in (masked.find(PHONE_MASK), masked.find(EMAIL_MASK)) if p >= 0]
    start = max(min(positions, default=0) - EXCERPT_RADIUS, 0)
    return masked[start : start + 2 * EXCERPT_RADIUS + len(PHONE_MASK)]
