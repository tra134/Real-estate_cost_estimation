"""All numbers here are made up."""

import gzip
import json
from pathlib import Path

import pytest

from dnprice.audit.pii import audit_bronze
from dnprice.cli import main

PHONE = "0900000000"


def write(
    root: Path, payload: object, key: str = "a", source: str = "mogi", dt: str = "2026-01-01"
) -> Path:
    folder = root / f"source={source}" / f"dt={dt}"
    folder.mkdir(parents=True, exist_ok=True)
    record = {
        "source": source,
        "listing_key": key,
        "url": f"https://x.test/{key}",
        "payload": payload,
    }
    path = folder / f"{key}.json.gz"
    with gzip.open(path, "wt", encoding="utf-8") as handle:
        json.dump(record, handle)
    return path


def test_clean_dir_passes(tmp_path: Path) -> None:
    write(tmp_path, {"description": "Nha dep [PHONE] gan bien"})
    result = audit_bronze(tmp_path)
    assert result.ok and result.files_scanned == 1


def test_phone_in_nested_description_fails(tmp_path: Path) -> None:
    write(tmp_path, {"a": [{"description": f"Lien he {PHONE} ngay"}]})
    result = audit_bronze(tmp_path)
    assert not result.ok
    assert result.files_with_hits == 1
    assert result.hits[0].field_path == "$.payload.a[0].description"
    assert PHONE not in result.hits[0].excerpt


def test_email_fails(tmp_path: Path) -> None:
    write(tmp_path, "mail me at someone@example.com")
    assert not audit_bronze(tmp_path).ok


def test_contact_key_fails(tmp_path: Path) -> None:
    write(tmp_path, {"phone": "hidden"})
    assert not audit_bronze(tmp_path).ok


def test_corrupt_gzip_fails(tmp_path: Path) -> None:
    path = write(tmp_path, {})
    path.write_bytes(b"not gzip")
    result = audit_bronze(tmp_path)
    assert result.unreadable == [path]
    assert not result.ok


def test_dt_and_source_filters(tmp_path: Path) -> None:
    write(tmp_path, {"d": PHONE}, key="bad", source="mogi", dt="2026-01-01")
    write(tmp_path, {"d": "ok"}, key="g1", source="mogi", dt="2026-01-02")
    write(tmp_path, {"d": "ok"}, key="g2", source="other", dt="2026-01-01")
    assert not audit_bronze(tmp_path).ok
    assert audit_bronze(tmp_path, dt="2026-01-02").ok
    assert audit_bronze(tmp_path, source="other").ok
    assert audit_bronze(tmp_path, dt="2026-01-02", source="other").files_scanned == 0


def test_sample_is_deterministic(tmp_path: Path) -> None:
    for i in range(20):
        write(tmp_path, {"d": PHONE}, key=f"k{i}")
    first = audit_bronze(tmp_path, sample=5, seed=1)
    second = audit_bronze(tmp_path, sample=5, seed=1)
    assert first.files_scanned == 5
    assert [h.path for h in first.hits] == [h.path for h in second.hits]


def test_output_never_contains_phone(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    write(tmp_path, {"description": f"Lien he {PHONE}"})
    assert main(["audit-pii", "--root", str(tmp_path)]) == 1
    out = capsys.readouterr().out
    assert "HIT" in out and PHONE not in out and "[PHONE]" in out


def test_empty_dir_passes_with_warning(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert audit_bronze(tmp_path).files_scanned == 0
    assert main(["audit-pii", "--root", str(tmp_path)]) == 0
    assert "WARNING" in capsys.readouterr().out


def test_fault_injection_flips_exit_code(tmp_path: Path) -> None:
    write(tmp_path, {"description": "clean"}, key="good")
    assert main(["audit-pii", "--root", str(tmp_path)]) == 0
    write(tmp_path, {"description": f"call {PHONE}"}, key="leak")
    assert main(["audit-pii", "--root", str(tmp_path)]) == 1


def test_hash_digits_that_look_like_a_phone_are_not_a_hit(tmp_path: Path) -> None:
    """A sha256 can contain a run such as 0905123456; the crawler's own fields are skipped."""

    def save(body: str) -> None:
        folder = tmp_path / "source=s" / "dt=2026-11-10"
        folder.mkdir(parents=True, exist_ok=True)
        record = {
            "source": "s",
            "listing_key": "1",
            "url": "https://x.test/1",
            "fetched_at": "2026-11-10T00:00:00+00:00",
            "status_code": 200,
            "content_hash": "989ed8ea74f2fa151abc0905123456a85900b1ec6d9a6b7304",
            "payload_type": "json",
            "payload": {"body": body},
        }
        with gzip.open(folder / "1.json.gz", "wt", encoding="utf-8") as handle:
            json.dump(record, handle)

    save("Nhà đẹp")
    assert audit_bronze(tmp_path).ok
    save("Gọi 0905123456")
    assert not audit_bronze(tmp_path).ok
