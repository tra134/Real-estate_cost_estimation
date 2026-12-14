"""Load the champion model for /predict, if there is one and it can be loaded.

Standard library plus a lazy `joblib` import: where sklearn/joblib are missing (the default
install) or there is no champion, `load_champion` returns None and the API keeps using the
nearest-comparables estimator. The loaded bundle is cached until `registry.json` changes.
"""

import json
import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from dnprice.lifecycle import registry

log = logging.getLogger(__name__)
_cache: dict[str, Any] = {"key": None, "value": None}


@dataclass(frozen=True)
class Champion:
    version: str
    bundle: Any  # dnprice.ml.challenger.ModelBundle
    level: float

    def predict(self, req: dict[str, Any]) -> tuple[float, float, float]:
        price, low, high = self.bundle.predict_one(req)
        return price, low, high


def load_champion(root: Path | None = None) -> Champion | None:
    root = registry.models_dir(root)
    reg_path = root / registry.REGISTRY_FILE
    try:
        key = f"{root}:{reg_path.stat().st_mtime_ns}"
    except OSError:
        return None
    if _cache["key"] == key:
        value: Champion | None = _cache["value"]
        return value
    value = _load(root)
    _cache["key"], _cache["value"] = key, value
    return value


def _load(root: Path) -> Champion | None:
    version = registry.load(root)["champion"]
    return load_version(root, version) if version else None


def load_version(root: Path, version: str) -> Champion | None:
    """Load one registered version (champion or shadowing challenger); None, with a warning,
    when joblib/sklearn or the files are missing."""
    try:
        import joblib

        meta = registry.read_meta(root, version)
        bundle = joblib.load(root / version / registry.MODEL_FILE)
        return Champion(version, bundle, float(meta.get("conformal_level", 0.9)))
    except (ImportError, OSError, ValueError, json.JSONDecodeError, AttributeError) as exc:
        log.warning("champion %s could not be loaded (%s); using comparables", version, exc)
        return None
